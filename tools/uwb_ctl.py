#!/usr/bin/env python3
"""Drive a DWM3001CDK fleet over its USB consoles.

Every board exposes a Nordic CDC node (the nRF52833's own USB) and, when its
second cable is plugged, a SEGGER node (the J-Link OB VCOM, which carries the
UART). Anchors only ever need the Nordic node; the tag is driven over the UART
once it has been switched, so its SEGGER node is the one that carries the
measurement output.

The tag is named by its Nordic USB serial, either with --tag or through
UWB_TAG_SERIAL. Everything else on the bus is treated as an anchor and given a
short address from its position in the serial-sorted list, so addresses stay
stable as long as the same boards are plugged in.
"""

import argparse
import glob
import os
import re
import subprocess
import sys
import time

import serial

# The Nordic node is CDC-ACM straight off the nRF52833, so its rate is ignored.
NORDIC_BAUD = 115200
# The SEGGER node has a real UART behind it. Must match deca_uart_init().
SEGGER_BAUD = 460800

# The CLI receiver arms a one byte DMA transfer per character, so a command
# written in one burst loses characters. Measured on a DWM3001CDK: no delay
# mangles a 44 character command, 0.2 ms was already clean. 0.5 ms for margin.
CHAR_DELAY = 0.0005

BYID = "/dev/serial/by-id"


class Board:
    def __init__(self, dev, kind, serial_no):
        self.dev = dev
        self.kind = kind
        self.serial = serial_no
        self.addr = None

    @property
    def baud(self):
        return SEGGER_BAUD if self.kind == "SEGGER" else NORDIC_BAUD

    def __repr__(self):
        return f"{self.dev} {self.kind} {self.serial}"


def discover():
    """All serial nodes, sorted by USB serial so ordering is reproducible."""
    boards = []
    for link in glob.glob(os.path.join(BYID, "*")):
        m = re.search(r"(?:Product_|J-Link_)([0-9A-Za-z]+)-if00", link)
        if not m:
            continue
        kind = "SEGGER" if "SEGGER" in link else "Nordic"
        boards.append(Board(os.path.realpath(link), kind, m.group(1)))
    return sorted(boards, key=lambda b: (b.kind, b.serial))


def split(boards, tag_serial):
    """Separate the fleet into the tag's two nodes and the anchor list."""
    nordic = [b for b in boards if b.kind == "Nordic"]
    segger = [b for b in boards if b.kind == "SEGGER"]

    tag_usb = next((b for b in nordic if b.serial == tag_serial), None)
    tag_uart = segger[0] if len(segger) == 1 else None
    anchors = [b for b in nordic if b.serial != tag_serial]

    for i, a in enumerate(anchors, start=1):
        a.addr = i
    return tag_usb, tag_uart, anchors


def write_paced(s, text):
    """Feed the CLI one character at a time; see CHAR_DELAY."""
    for ch in (text + "\r").encode():
        s.write(bytes([ch]))
        s.flush()
        time.sleep(CHAR_DELAY)


def read_bounded(s, wait, quiet_after, cap):
    """Read until it goes quiet, but never longer than cap.

    The cap matters: once an app is running the board streams measurements
    forever, and a plain quiet-timeout loop would never return.
    """
    hard = time.time() + cap
    deadline = time.time() + wait
    buf = b""
    while time.time() < deadline and time.time() < hard:
        n = s.in_waiting
        if n:
            buf += s.read(n)
            deadline = time.time() + quiet_after
        else:
            time.sleep(0.01)
    return buf


def kick_line_coding(dev, target):
    """Force the J-Link OB to re-apply the line rate.

    Once the VCOM has been opened at some other rate, reopening it at the one
    we want is not always enough: the OB keeps running at the old rate and the
    port reads as silent. Cycling through a different rate first makes the
    change stick. Harmless on the Nordic node, which ignores the rate anyway.
    """
    for rate in (9600, target):
        try:
            s = serial.Serial(dev, rate, timeout=0.1)
        except Exception:
            return
        time.sleep(0.4)
        s.close()
        time.sleep(0.2)


def converse(board, cmds, wait=1.0, quiet_after=0.2, cap=4.0):
    """Send commands one at a time, returning everything that came back."""
    try:
        s = serial.Serial(board.dev, board.baud, timeout=0.1)
    except Exception as e:
        return None, str(e)

    time.sleep(0.25)
    s.reset_input_buffer()
    out = ""
    for c in cmds:
        s.reset_input_buffer()
        write_paced(s, c)
        out += read_bounded(s, wait, quiet_after, cap).decode("utf-8", errors="replace")
    s.close()
    return out, None


def detect_tag(_args):
    """Work out which Nordic serial belongs to the J-Link attached board.

    app_usbd_serial_num_generate() builds the USB serial from FICR.DEVICEADDR,
    so reading that over SWD names the Nordic node without touching any board's
    configuration.
    """
    boards = discover()
    segger = [b for b in boards if b.kind == "SEGGER"]
    if not segger:
        print("no SEGGER node present: plug the tag's J-Link cable", file=sys.stderr)
        return 1

    for sb in segger:
        script = "/tmp/uwb_ficr.jlink"
        with open(script, "w") as f:
            f.write("si 1\nspeed 4000\ndevice nRF52833_xxaa\nmem32 0x100000A4 2\ng\nexit\n")
        try:
            r = subprocess.run(
                ["JLinkExe", "-ExitOnError", "1", "-NoGui", "1",
                 "-SelectEmuBySN", sb.serial, "-CommanderScript", script],
                capture_output=True, text=True, timeout=60)
        except Exception as e:
            print(f"JLinkExe failed: {e}", file=sys.stderr)
            return 1
        m = re.search(r"100000A4 = ([0-9A-F]{8}) ([0-9A-F]{8})", r.stdout)
        if not m:
            print(f"{sb.dev}: could not read FICR.DEVICEADDR", file=sys.stderr)
            continue
        lo = int(m.group(1), 16)
        hi = (int(m.group(2), 16) & 0xFFFF) | 0xC000
        print(f"{sb.dev} (J-Link {sb.serial})  ->  UWB_TAG_SERIAL={hi:04X}{lo:08X}")
    return 0


def cmd_list(args):
    boards = discover()
    tag_usb, tag_uart, anchors = split(boards, args.tag)
    print(f"{'device':<16} {'kind':<7} {'serial':<14} role")
    print("-" * 52)
    if tag_usb:
        print(f"{tag_usb.dev:<16} {tag_usb.kind:<7} {tag_usb.serial:<14} TAG (console)")
    if tag_uart:
        print(f"{tag_uart.dev:<16} {tag_uart.kind:<7} {tag_uart.serial:<14} TAG (UART data)")
    for a in anchors:
        print(f"{a.dev:<16} {a.kind:<7} {a.serial:<14} anchor ADDR={a.addr}")
    if not tag_usb:
        print(f"\nno Nordic node with serial {args.tag}: pass --tag or set UWB_TAG_SERIAL",
              file=sys.stderr)
        print("run 'uwb_ctl.py detect-tag' to find it", file=sys.stderr)
        return 1
    return 0


def cmd_anchors(args):
    boards = discover()
    _, _, anchors = split(boards, args.tag)
    anchors = anchors[: args.count]
    if len(anchors) < args.count:
        print(f"asked for {args.count} anchors, found {len(anchors)}", file=sys.stderr)
        return 1

    failed = 0
    for a in anchors:
        cmds = ["STOP", f"RESPF -MULTI -ADDR={a.addr} -PADDR={args.peer} -ID={args.session}"]
        if args.save:
            cmds += ["STOP", "SETAPP RESPF", "SAVE"]
        out, err = converse(a, cmds)
        if err:
            print(f"ADDR={a.addr:<3} {a.dev:<16} {a.serial:<14} OPEN FAILED: {err}")
            failed += 1
            continue
        bad = re.search(r"(Incorrect|INVALID|not a valid|unknown argument|failed)", out, re.I)
        status = "FAILED: " + bad.group(0) if bad else "ok"
        print(f"ADDR={a.addr:<3} {a.dev:<16} {a.serial:<14} {status}")
        if bad:
            failed += 1
    print(f"\n{len(anchors) - failed}/{len(anchors)} anchors started"
          + (" and saved" if args.save else ""))
    return 1 if failed else 0


def cmd_tag(args):
    boards = discover()
    tag_usb, tag_uart, anchors = split(boards, args.tag)
    if not tag_usb:
        print(f"tag {args.tag} not found on the bus", file=sys.stderr)
        return 1
    if not tag_uart:
        print("no SEGGER node: plug the tag's J-Link cable", file=sys.stderr)
        return 1

    peers = ",".join(str(i) for i in range(1, args.count + 1))

    # Switch the console to the UART first, then drive the session from there:
    # once UART is on, the USB node still accepts input but prints nothing.
    out, err = converse(tag_usb, ["STOP", "UART"])
    if err:
        print(f"tag console {tag_usb.dev}: {err}", file=sys.stderr)
        return 1
    if "UART: 0" in out:
        converse(tag_usb, ["UART 1"])
        print(f"{tag_usb.dev}: switched to UART")
    else:
        print(f"{tag_usb.dev}: already on UART")

    # deca_uart_init() has just run and the OB has to pick up the new line
    # coding, so the first probe can land on a half configured link.
    probe = ""
    for _ in range(4):
        time.sleep(1.0)
        kick_line_coding(tag_uart.dev, SEGGER_BAUD)
        probe, err = converse(tag_uart, ["STAT"])
        if not err and "Device" in (probe or ""):
            break
    else:
        print(f"{tag_uart.dev}: no clean response at {SEGGER_BAUD} baud after switching",
              file=sys.stderr)
        print(f"  last read: {(probe or '')[:120]!r}", file=sys.stderr)
        return 1
    print(f"{tag_uart.dev}: UART link up at {SEGGER_BAUD}")

    cmds = ["STOP", "TXSTAT 0",
            f"INITF -MULTI -PADDR=[{peers}] -ID={args.session}"]
    if args.save:
        cmds = ["STOP", "TXSTAT 0",
                f"INITF -MULTI -PADDR=[{peers}] -ID={args.session}",
                "STOP", "SETAPP INITF", "SAVE",
                f"INITF -MULTI -PADDR=[{peers}] -ID={args.session}"]
    out, err = converse(tag_uart, cmds, wait=1.5)
    bad = re.search(r"(Incorrect|INVALID|not a valid|unknown argument|failed)", out or "", re.I)
    if bad:
        print(f"tag session failed: {bad.group(0)}", file=sys.stderr)
        return 1
    print(f"{tag_uart.dev}: INITF started against anchors 1..{args.count}")
    return 0


def cmd_stop(args):
    boards = discover()
    tag_usb, tag_uart, anchors = split(boards, args.tag)
    for b in ([tag_uart] if tag_uart else []) + ([tag_usb] if tag_usb else []) + anchors:
        out, err = converse(b, ["STOP"], wait=0.6)
        print(f"{b.dev:<16} {b.kind:<7} {b.serial:<14} {'ERR ' + err if err else 'stopped'}")
    return 0


def cmd_status(args):
    boards = discover()
    tag_usb, tag_uart, anchors = split(boards, args.tag)
    targets = ([("TAG ", tag_uart)] if tag_uart else []) + [("anch", a) for a in anchors]
    for label, b in targets:
        out, err = converse(b, ["STAT", "TXSTAT"], wait=1.0)
        if err:
            print(f"{label} {b.dev:<16} {b.serial:<14} ERR {err}")
            continue
        app = re.search(r'"Current App":"([^"]+)"', out or "")
        tx = re.search(r"TXSTAT: retries (\d+) drops (\d+)", out or "")
        app_s = app.group(1) if app else "?"
        tx_s = f"retries={tx.group(1)} drops={tx.group(2)}" if tx else "txstat=?"
        print(f"{label} {b.dev:<16} {b.serial:<14} app={app_s:<9} {tx_s}")
    return 0


def cmd_log(args):
    boards = discover()
    _, tag_uart, _ = split(boards, args.tag)
    if not tag_uart:
        print("no SEGGER node to log from", file=sys.stderr)
        return 1
    kick_line_coding(tag_uart.dev, SEGGER_BAUD)
    s = serial.Serial(tag_uart.dev, SEGGER_BAUD, timeout=0.1)
    time.sleep(0.2)
    s.reset_input_buffer()
    total = 0
    start = time.time()
    print(f"logging {tag_uart.dev} -> {args.out} (Ctrl-C to stop)", file=sys.stderr)
    try:
        with open(args.out, "wb") as f:
            while args.seconds == 0 or time.time() - start < args.seconds:
                n = s.in_waiting
                if n:
                    d = s.read(n)
                    f.write(d)
                    total += len(d)
                else:
                    time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        s.close()
    el = time.time() - start
    print(f"{total} bytes in {el:.1f} s ({total / el / 1024:.1f} KB/s)", file=sys.stderr)
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tag", default=os.environ.get("UWB_TAG_SERIAL", ""),
                   help="Nordic USB serial of the tag (env UWB_TAG_SERIAL)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("detect-tag", help="read FICR over SWD to name the tag's Nordic serial").set_defaults(fn=detect_tag)
    sub.add_parser("list", help="show the fleet and the address each anchor will get").set_defaults(fn=cmd_list)

    a = sub.add_parser("anchors", help="configure and start N anchors")
    a.add_argument("count", type=int, nargs="?", default=8)
    a.add_argument("--peer", default="0", help="controller short address (default 0)")
    a.add_argument("--session", default="20", help="session id (default 20)")
    a.add_argument("--save", action="store_true", help="also persist so they start on power up")
    a.set_defaults(fn=cmd_anchors)

    t = sub.add_parser("tag", help="switch the tag to UART and start INITF")
    t.add_argument("count", type=int, nargs="?", default=8)
    t.add_argument("--session", default="20", help="session id (default 20)")
    t.add_argument("--save", action="store_true", help="also persist")
    t.set_defaults(fn=cmd_tag)

    sub.add_parser("stop", help="stop every board").set_defaults(fn=cmd_stop)
    sub.add_parser("status", help="show app and TXSTAT for the fleet").set_defaults(fn=cmd_status)

    l = sub.add_parser("log", help="capture the tag's UART output to a file")
    l.add_argument("out")
    l.add_argument("-s", "--seconds", type=int, default=0, help="0 = until Ctrl-C")
    l.set_defaults(fn=cmd_log)

    args = p.parse_args()
    if args.cmd != "detect-tag" and not args.tag:
        print("no tag serial: pass --tag or set UWB_TAG_SERIAL "
              "(find it with 'detect-tag')", file=sys.stderr)
        return 1
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
