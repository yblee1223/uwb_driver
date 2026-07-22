#!/usr/bin/env python3

import os
import re
import csv
import time
import threading
from datetime import datetime

import yaml
import rclpy
from rclpy.node import Node
from ament_index_python.packages import get_package_share_directory

from uwb_driver.msg import UwbRange
import serial


# ----------------------------- parsing -----------------------------

def _int_list(s):
    return [int(x) for x in re.findall(r'-?\d+', s)]


def _float_list(s):
    return [float(x) for x in re.findall(r'-?\d+\.?\d*', s)]


def is_block_start(line):
    return line.strip().startswith('seq:')


def parse_block(lines):
    """Parse one firmware output block into a dict.

    Tag firmware format — every scalar line is a fixed 8-slot array
    (unused slots zero-padded), and CIR is emitted per slot:

      seq:<n>
      tag:0x........
      anchor:[a0,..,a7]
      dist:[..]  noise:[..]  rsl:[..]
      fpid:[..]  fprsl:[..]  fpns:[..]
      ppid:[..]  pprsl:[..]
      CIR[1]:[..40..] ... CIR[8]:[..]

    A slot is a *real* anchor only when its CIR carries data; an empty
    slot is emitted as ``CIR[k]:[0]``. Anchor IDs themselves may be 0,
    so validity is decided by CIR content, not by the anchor ID.
    Only the valid slots are kept in the returned dict.
    """
    raw = {}
    cir = {}

    for line in lines:
        line = line.strip()
        if not line:
            continue

        m = re.match(r'CIR\[(\d+)\]\s*:\s*\[(.*)\]', line)
        if m:
            cir[int(m.group(1))] = _float_list(m.group(2).replace('...', ''))
            continue

        m = re.match(r'(\w+)\s*:\s*(.*)', line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()

        if key == 'seq':
            ints = _int_list(val)
            raw['seq_num'] = ints[0] if ints else 0
        elif key == 'tag':
            raw['tag_id'] = val
        elif key == 'anchor':
            raw['anchor'] = _int_list(val)
        elif key == 'dist':
            raw['dist'] = _float_list(val)
        elif key == 'noise':
            raw['noise'] = _float_list(val)
        elif key == 'rsl':
            raw['rsl'] = _float_list(val)
        elif key in ('fpidx', 'fpid'):
            raw['fpidx'] = _int_list(val)
        elif key == 'fprsl':
            raw['fprsl'] = _float_list(val)
        elif key == 'fpns':
            raw['fpns'] = _float_list(val)
        elif key in ('ppidx', 'ppid'):
            raw['ppidx'] = _int_list(val)
        elif key == 'pprsl':
            raw['pprsl'] = _float_list(val)

    if 'seq_num' not in raw or 'tag_id' not in raw or 'anchor' not in raw:
        return None

    # Valid slots: CIR[k] with real samples. Slot k (1-based) maps to
    # array position k-1.
    valid_pos = sorted(k - 1 for k, c in cir.items() if len(c) > 1)

    def sel(name):
        arr = raw.get(name, [])
        return [arr[p] for p in valid_pos if p < len(arr)]

    return {
        'seq_num':    raw['seq_num'],
        'tag_id':     raw['tag_id'],
        'anchor_ids': sel('anchor'),
        'dist':       sel('dist'),
        'noise':      sel('noise'),
        'rsl':        sel('rsl'),
        'fpidx':      sel('fpidx'),
        'fprsl':      sel('fprsl'),
        'fpns':       sel('fpns'),
        'ppidx':      sel('ppidx'),
        'pprsl':      sel('pprsl'),
        'cir':        {p: cir[p + 1] for p in valid_pos},
    }


def _at(arr, i, default=0.0):
    """Safe indexed access — firmware blocks can have mismatched lengths."""
    return arr[i] if i < len(arr) else default


# ----------------------------- node -----------------------------

class UwbSerialNode(Node):

    def __init__(self):
        super().__init__('uwb_serial_node')

        # YAML을 노드가 직접 읽어 기본값으로 사용한다. (launch 불필요)
        # 우선순위: 코드 기본값 < YAML < 명령행 -p 오버라이드
        y = self._load_config()

        self.declare_parameter('port',         y.get('port',         '/dev/ttyHS2'))
        self.declare_parameter('baud',         y.get('baud',         115200))
        self.declare_parameter('topic',        y.get('topic',        'sensor/uwb/range'))
        self.declare_parameter('frame_id',     y.get('frame_id',     'uwb_link'))
        self.declare_parameter('init_cmds',    y.get('init_cmds',    ['']))
        self.declare_parameter('read_timeout', y.get('read_timeout', 1.0))
        self.declare_parameter('log_csv',      y.get('log_csv',      False))
        self.declare_parameter('log_dir',      y.get('log_dir',      ''))

        self._port         = self.get_parameter('port').value
        self._baud         = self.get_parameter('baud').value
        self._topic        = self.get_parameter('topic').value
        self._frame_id     = self.get_parameter('frame_id').value
        self._init_cmds    = [c for c in self.get_parameter('init_cmds').value if c]
        self._read_timeout = self.get_parameter('read_timeout').value
        self._log_csv      = self.get_parameter('log_csv').value

        self._pub = self.create_publisher(UwbRange, self._topic, 10)
        self.get_logger().info(f'Publishing on {self._topic}')

        self._writer = None
        self._file = None
        if self._log_csv:
            self._open_csv()

        self._ser = None
        self._serial_lock = threading.Lock()
        self._open_serial()

        self._running = True
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    # ---------- config ----------

    def _load_config(self):
        """launch 없이 노드가 직접 YAML을 읽어 파라미터 기본값을 구성한다.

        `config` 파라미터로 경로를 지정할 수 있고(`-p config:=/path`),
        비어 있으면 설치된 share/uwb_driver/config/uwb_driver.yaml 을 쓴다.
        여기서 읽은 값은 declare_parameter의 기본값이 되며, 명령행
        `-p key:=value` 오버라이드가 항상 우선한다.
        """
        self.declare_parameter('config', '')
        path = self.get_parameter('config').value
        if not path:
            try:
                path = os.path.join(
                    get_package_share_directory('uwb_driver'),
                    'config', 'uwb_driver.yaml')
            except Exception:
                path = ''

        if path and os.path.isfile(path):
            with open(path) as f:
                data = yaml.safe_load(f) or {}
            params = (data.get('uwb_serial_node', {}) or {}).get('ros__parameters', {}) or {}
            self.get_logger().info(f'Loaded config: {path}')
            return params

        self.get_logger().info('No config file found; using built-in defaults')
        return {}

    # ---------- csv ----------

    def _open_csv(self):
        log_dir = self.get_parameter('log_dir').value or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), '..', 'logs')
        os.makedirs(log_dir, exist_ok=True)

        timestamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        log_path = os.path.join(log_dir, f'uwb_{timestamp}.csv')

        cir_cols = [f'cir_{i}' for i in range(40)]
        self._fieldnames = [
            'wall_time', 'ros_time', 'seq', 'tag', 'anchor_id',
            'dist', 'noise', 'rsl', 'fpidx', 'fprsl', 'fpns',
            'ppidx', 'pprsl'
        ] + cir_cols

        self._file = open(log_path, 'w', newline='')
        self._writer = csv.DictWriter(self._file, fieldnames=self._fieldnames)
        self._writer.writeheader()
        self.get_logger().info(f'Logging to {log_path}')

    def _write_csv(self, msg):
        wall_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
        ros_time = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec

        # CIR split — one segment per cir_len entry, keyed by anchor id
        cir_by_anchor = {}
        offset = 0
        for k, length in enumerate(msg.cir_len):
            if k < len(msg.anchor_ids):
                anchor_id = msg.anchor_ids[k]
                cir_by_anchor[anchor_id] = list(msg.cir_data[offset:offset + length])
            offset += length

        for i, anchor_id in enumerate(msg.anchor_ids):
            cir_samples = (cir_by_anchor.get(anchor_id, []) + [0.0] * 40)[:40]

            row = {
                'wall_time': wall_time,
                'ros_time':  ros_time,
                'seq':       msg.seq_num,
                'tag':       msg.tag_id,
                'anchor_id': anchor_id,
                'dist':      int(_at(msg.dist, i)),
                'noise':     round(_at(msg.noise, i), 2),
                'rsl':       round(_at(msg.rsl, i), 2),
                'fpidx':     int(_at(msg.fpidx, i, 0)),
                'fprsl':     round(_at(msg.fprsl, i), 2),
                'fpns':      round(_at(msg.fpns, i), 2),
                'ppidx':     int(_at(msg.ppidx, i, 0)),
                'pprsl':     round(_at(msg.pprsl, i), 2),
            }
            for j, val in enumerate(cir_samples):
                row[f'cir_{j}'] = round(val, 2)

            self._writer.writerow(row)

        self._file.flush()

    # ---------- serial ----------

    def _open_serial(self):
        try:
            self._ser = serial.Serial(
                port=self._port,
                baudrate=self._baud,
                timeout=self._read_timeout,
            )
            self.get_logger().info(f'Opened {self._port} at {self._baud} baud')
            time.sleep(0.5)
            for cmd in self._init_cmds:
                self._send_command(cmd)
        except serial.SerialException as e:
            self.get_logger().error(f'Failed to open {self._port}: {e}')
            self._ser = None

    def _send_command(self, cmd):
        if self._ser is None or not self._ser.is_open:
            self.get_logger().warning(f'Cannot send "{cmd}": port not open')
            return
        with self._serial_lock:
            self._ser.write((cmd.strip() + '\r\n').encode())
            self.get_logger().info(f'Sent: {cmd.strip()}')

    def _read_loop(self):
        """시리얼을 한 줄씩 읽어 'seq:'~다음 'seq:' 사이를 한 블록으로 모아
        파싱·발행하는 백그라운드 스레드 루프."""
        block_lines = []                       # 지금 조립 중인 블록의 줄 목록

        while self._running:                   # 노드가 살아있는 동안(_running) 계속 반복
            # (1) 포트가 닫혀 있으면 1초 쉬고 재연결 시도 — 케이블 분리/재부팅 대응
            if self._ser is None or not self._ser.is_open:
                time.sleep(1.0)
                self._open_serial()
                continue

            # (2) 한 줄 읽기(개행까지). 명령 전송 스레드와 겹치지 않게 lock으로 보호
            try:
                with self._serial_lock:
                    raw = self._ser.readline()
            except serial.SerialException as e:
                # 포트 오류 → 포트를 닫아 두면 위 (1)에서 재연결한다
                self.get_logger().error(f'Read error: {e}')
                self._ser = None
                continue

            if not raw:                        # (3) 읽기 타임아웃(빈 결과) → 다음 반복
                continue

            # (4) 바이트→문자열(깨진 바이트는 �로 치환), 앞뒤 공백 제거
            line = raw.decode('utf-8', errors='replace').strip()
            if not line:                       # 빈 줄은 버림
                continue

            # (5) 'seq:'로 시작하면 새 블록의 시작 신호
            if is_block_start(line):
                # 직전까지 모은 블록을 파싱·발행. 한 블록이 깨져 예외가 나도
                # 그 블록만 버리고 스레드는 계속 살아있게 try/except로 감쌈
                if block_lines:
                    try:
                        self._process_block(block_lines)
                    except Exception as e:
                        self.get_logger().warning(f'Dropped malformed block: {e}')
                block_lines = [line]           # 이 'seq:' 줄로 새 블록 시작
            else:
                # (6) 블록 중간 줄(tag/anchor/dist/CIR 등)은 계속 누적
                block_lines.append(line)
                # 'seq:'가 안 오고 잡음(재시작 로그 등)만 쌓이면 메모리 무한 증가 방지
                if len(block_lines) > 200:
                    block_lines = []

    def _process_block(self, lines):
        parsed = parse_block(lines)
        if parsed is None:
            self.get_logger().warning('Failed to parse block')
            return

        msg = UwbRange()
        msg.header.stamp    = self.get_clock().now().to_msg()
        msg.header.frame_id = self._frame_id
        msg.seq_num         = int(parsed.get('seq_num', 0))
        msg.tag_id          = str(parsed.get('tag_id', ''))
        msg.anchor_ids      = [int(x)   for x in parsed.get('anchor_ids', [])]
        msg.dist            = [float(x) for x in parsed.get('dist',  [])]
        msg.noise           = [float(x) for x in parsed.get('noise', [])]
        msg.rsl             = [float(x) for x in parsed.get('rsl',   [])]
        msg.fpidx           = [int(x)   for x in parsed.get('fpidx', [])]
        msg.fprsl           = [float(x) for x in parsed.get('fprsl', [])]
        msg.fpns            = [float(x) for x in parsed.get('fpns',  [])]
        msg.ppidx           = [int(x)   for x in parsed.get('ppidx', [])]
        msg.pprsl           = [float(x) for x in parsed.get('pprsl', [])]

        cir_dict = parsed.get('cir', {})
        flat, lengths = [], []
        for idx in sorted(cir_dict.keys()):
            samples = [float(x) for x in cir_dict[idx]]
            flat.extend(samples)
            lengths.append(len(samples))
        msg.cir_data = flat
        msg.cir_len  = lengths

        self._pub.publish(msg)

        if self._writer is not None:
            self._write_csv(msg)

    def destroy_node(self):
        self._running = False
        self._thread.join(timeout=2.0)
        if self._ser and self._ser.is_open:
            self._send_command('STOP')
            self._ser.close()
        if self._file is not None:
            self._file.close()
            self.get_logger().info('CSV file closed')
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = UwbSerialNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
