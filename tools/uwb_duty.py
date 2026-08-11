#!/usr/bin/env python3
"""Measure how much of each ranging block the UART link is busy.

Raising the baud rate does not raise throughput: the application decides how
many bytes a round is, so the byte rate is the same at 115200 and at 460800.
What changes is how long the wire is occupied carrying them, and therefore how
much slack is left before a hiccup starts backing data up. This tool measures
that slack two ways.

**Wire occupancy** is computed, not observed: bytes x 10 bits / baud is exactly
how long the UART must have been transmitting, and it is not affected by
anything the host does. This is the number to trust.

**Arrival gaps** are observed at the host. They are smeared by the J-Link OB,
which batches UART bytes into USB packets on its own schedule, so treat them as
corroboration rather than as the wire's real idle time.

Usage:
    uwb_duty.py 460800                  # measure a stream that is already running
    uwb_duty.py 460800 -s 30            # for 30 seconds
    uwb_duty.py 115200 --start 8        # start INITF against 8 anchors first
    uwb_duty.py 460800 --dev /dev/ttyACM3
"""

import argparse
import glob
import os
import re
import sys
import time

import serial

# 10 bits on the wire per byte: start + 8 data + stop.
BITS_PER_BYTE = 10
CHAR_DELAY = 0.0005
# An arrival gap longer than this is counted as the link having gone quiet.
IDLE_THRESHOLD_S = 0.010


def find_segger(explicit):
    if explicit:
        return explicit
    hits = [os.path.realpath(l) for l in glob.glob('/dev/serial/by-id/*') if 'SEGGER' in l]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        sys.exit("no SEGGER node found: plug the tag's J-Link cable, or pass --dev")
    sys.exit(f"several SEGGER nodes ({', '.join(hits)}): pick one with --dev")


def kick_line_coding(dev, target):
    """The OB keeps the previously negotiated rate until the host cycles it."""
    for rate in (9600, target):
        try:
            s = serial.Serial(dev, rate, timeout=0.1)
        except Exception:
            return
        time.sleep(0.4)
        s.close()
        time.sleep(0.2)


def write_paced(s, text):
    for ch in (text + "\r").encode():
        s.write(bytes([ch]))
        s.flush()
        time.sleep(CHAR_DELAY)


def drain(s, wait=1.2, quiet=0.25, cap=4.0):
    hard = time.time() + cap
    end = time.time() + wait
    buf = b""
    while time.time() < end and time.time() < hard:
        n = s.in_waiting
        if n:
            buf += s.read(n)
            end = time.time() + quiet
        else:
            time.sleep(0.01)
    return buf.decode('utf-8', errors='replace')


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("baud", type=int, help="must match the board; see UARTBAUD")
    p.add_argument("--dev", help="SEGGER node (auto-detected when there is only one)")
    p.add_argument("-s", "--seconds", type=float, default=20.0)
    p.add_argument("--start", type=int, metavar="N",
                   help="start INITF against N anchors before measuring")
    p.add_argument("--block-ms", type=float, default=200.0,
                   help="ranging block period, for the per-round view (default 200)")
    args = p.parse_args()

    dev = find_segger(args.dev)
    kick_line_coding(dev, args.baud)

    try:
        s = serial.Serial(dev, args.baud, timeout=0.05)
    except Exception as e:
        sys.exit(f"cannot open {dev}: {e}\n"
                 "another process may hold it — check with: fuser -v " + dev)
    time.sleep(0.6)
    s.reset_input_buffer()

    if args.start:
        peers = ",".join(str(i) for i in range(1, args.start + 1))
        write_paced(s, "STOP"); drain(s)
        write_paced(s, "TXSTAT 0"); drain(s)
        write_paced(s, f"INITF -MULTI -PADDR=[{peers}] -ID=20")
        echo = drain(s, wait=1.5, cap=2.5)
        # The board echoes each character it receives, so the first line back is
        # the command as it actually arrived. A missing PADDR means the CLI
        # receiver dropped characters and the session is not what was asked for.
        lines = echo.splitlines()
        if not lines or "PADDR" not in lines[0]:
            print(f"warning: INITF arrived mangled: {lines[0] if lines else '(no echo)'!r}",
                  file=sys.stderr)

    # Timestamp every read so bursts can be told from silence.
    s.reset_input_buffer()
    arrivals = []
    blob = bytearray()
    t0 = time.time()
    while time.time() - t0 < args.seconds:
        n = s.in_waiting
        if n:
            d = s.read(n)
            arrivals.append(time.time())
            blob += d
        else:
            time.sleep(0.0005)
    elapsed = time.time() - t0

    txstat = ""
    if args.start:
        write_paced(s, "STOP"); drain(s, wait=1.5)
        write_paced(s, "TXSTAT"); txstat = drain(s)
    s.close()

    if not blob:
        sys.exit("no data: is a session running? use --start N, and check the baud "
                 "matches (UARTBAUD, or read 0x40002524 over SWD)")

    text = blob.decode('utf-8', errors='replace')
    seqs = [int(m) for m in re.findall(r"^seq:(\d+)", text, re.M)]
    gaps = sum(1 for a, b in zip(seqs, seqs[1:]) if b != a + 1)

    wire_bps = args.baud / BITS_PER_BYTE
    busy_s = len(blob) / wire_bps
    rounds = len(seqs)

    idles = [b - a for a, b in zip(arrivals, arrivals[1:]) if b - a > IDLE_THRESHOLD_S]
    idles.sort()

    print(f"device            {dev} @ {args.baud}")
    print(f"duration          {elapsed:.1f} s")
    print(f"bytes             {len(blob)}  ({len(blob)/elapsed/1024:.2f} KB/s)")
    print(f"rounds            {rounds}" + (f"  ({rounds/elapsed:.2f} Hz)" if rounds else ""))
    print(f"seq gaps          {gaps}")
    print()
    print("--- wire occupancy (computed, exact) ---")
    print(f"capacity          {wire_bps/1024:.1f} KB/s")
    print(f"link busy         {busy_s:.2f} s of {elapsed:.1f} s = {busy_s/elapsed*100:.1f}%")
    if rounds:
        per_round_ms = len(blob) / rounds / wire_bps * 1000
        slack_ms = args.block_ms - per_round_ms
        print(f"per round         {per_round_ms:.1f} ms of the {args.block_ms:.0f} ms block")
        print(f"slack             {slack_ms:.1f} ms  "
              f"({'OVER BUDGET' if slack_ms < 0 else f'{slack_ms/args.block_ms*100:.0f}% idle'})")
    print()
    print("--- arrival gaps (observed, smeared by USB batching) ---")
    print(f"quiet stretches   {len(idles)} longer than {IDLE_THRESHOLD_S*1000:.0f} ms")
    if idles:
        print(f"median            {idles[len(idles)//2]*1000:.0f} ms")
        print(f"longest           {idles[-1]*1000:.0f} ms")
    m = re.search(r"TXSTAT: retries (\d+) drops (\d+)", txstat)
    if m:
        print()
        print(f"--- TXSTAT ---")
        print(f"retries           {m.group(1)}   (FIFO refused a chunk; harmless)")
        print(f"drops             {m.group(2)}   (message lost; must be 0)")


if __name__ == "__main__":
    main()
