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
# (기존 uwb_parser.py 로직 그대로 인라인)

def _int_list(s):
    return [int(x) for x in re.findall(r'-?\d+', s)]


def _float_list(s):
    return [float(x) for x in re.findall(r'-?\d+\.?\d*', s)]


def is_block_start(line):
    return line.strip().startswith('seq:')


def parse_block(lines):
    data = {'cir': {}}

    for raw in lines:
        line = raw.strip()
        if not line:
            continue

        m = re.match(r'CIR\[(\d+)\]:\[(.+)\]', line)
        if m:
            anchor_idx = int(m.group(1))
            values_str = m.group(2).replace('...', '')
            data['cir'][anchor_idx] = _float_list(values_str)
            continue

        m = re.match(r'(\w+):(.*)', line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()

        if key == 'seq':
            data['seq_num'] = int(val)
        elif key == 'tag':
            data['tag_id'] = val
        elif key == 'anchor':
            data['anchor_ids'] = _int_list(val)
        elif key == 'dist':
            data['dist'] = _float_list(val)
        elif key == 'rsl':
            data['rsl'] = _float_list(val)
        elif key == 'fpidx':
            data['fpidx'] = _int_list(val)
        elif key == 'fprsl':
            data['fprsl'] = _float_list(val)
        elif key == 'fpns':
            data['fpns'] = _float_list(val)
        elif key == 'ppidx':
            data['ppidx'] = _int_list(val)
        elif key == 'pprsl':
            data['pprsl'] = _float_list(val)
        elif key == 'ppns':
            data['ppns'] = _float_list(val)

    required = ('seq_num', 'tag_id', 'anchor_ids', 'dist')
    if not all(k in data for k in required):
        return None

    return data


# ----------------------------- node -----------------------------

class UwbSerialNode(Node):

    def __init__(self):
        super().__init__('uwb_serial_node')

        # YAML을 노드가 직접 읽어 파라미터 기본값으로 사용한다. (launch 불필요)
        # 우선순위: 코드 기본값 < YAML < 명령행 -p 오버라이드
        y = self._load_config()

        self.declare_parameter('port',         y.get('port',         '/dev/ttyHS2'))
        self.declare_parameter('baud',         y.get('baud',         460800))
        self.declare_parameter('topic',        y.get('topic',        '/sensor/uwb/range'))
        self.declare_parameter('frame_id',     y.get('frame_id',     'uwb_link'))
        # 어느 보드에 붙는지. tag: 태그에 init_cmds(INITF), listener: LISTENF 보드에
        # listener_init_cmds. 두 보드의 출력은 바이트 단위로 같아 파싱은 공통이다.
        self.declare_parameter('mode',         y.get('mode',         'tag'))
        self.declare_parameter('init_cmds',    y.get('init_cmds',    ['']))
        self.declare_parameter('listener_init_cmds',
                               y.get('listener_init_cmds',
                                     ['STOP', 'LINK 1', 'LINKSTAT 0', 'LISTENF']))
        self.declare_parameter('read_timeout', y.get('read_timeout', 1.0))
        self.declare_parameter('log_csv',      y.get('log_csv',      False))
        # 고보율에서 보드 UART RX 유실 방지용 문자 간 전송 지연(초). 기본 0.5ms.
        self.declare_parameter('char_delay',   y.get('char_delay',   0.0005))

        self._port         = self.get_parameter('port').value
        self._baud         = self.get_parameter('baud').value
        self._topic        = self.get_parameter('topic').value
        self._frame_id     = self.get_parameter('frame_id').value
        self._mode         = self.get_parameter('mode').value
        if self._mode not in ('tag', 'listener'):
            raise ValueError(f"mode must be 'tag' or 'listener', got {self._mode!r}")
        cmds_key = 'init_cmds' if self._mode == 'tag' else 'listener_init_cmds'
        self._init_cmds    = [c for c in self.get_parameter(cmds_key).value if c]
        self._read_timeout = self.get_parameter('read_timeout').value
        self._log_csv      = self.get_parameter('log_csv').value
        self._char_delay   = self.get_parameter('char_delay').value

        self._pub = self.create_publisher(UwbRange, self._topic, 10)
        self.get_logger().info(f'Publishing on {self._topic}')
        self.get_logger().info(f'Mode: {self._mode}')

        # CSV 로거 (log_csv=true일 때만 동작, 기본 false = 저장 안 함)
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
        # logs 폴더 경로
        log_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            '..', 'logs'
        )
        os.makedirs(log_dir, exist_ok=True)

        # 파일명 — 실행 시각 기준
        timestamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        log_path = os.path.join(log_dir, f'uwb_{timestamp}.csv')

        # CSV 헤더
        cir_cols = [f'cir_{i}' for i in range(40)]
        self._fieldnames = [
            'wall_time', 'ros_time', 'seq', 'tag', 'anchor_id',
            'dist', 'rsl', 'fpidx', 'fprsl', 'fpns',
            'ppidx', 'pprsl', 'ppns'
        ] + cir_cols

        self._file = open(log_path, 'w', newline='')
        self._writer = csv.DictWriter(self._file, fieldnames=self._fieldnames)
        self._writer.writeheader()
        self.get_logger().info(f'Logging to {log_path}')

    def _write_csv(self, msg):
        wall_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
        ros_time = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec

        # CIR 분리 — 앵커별로 40개씩
        cir_by_anchor = {}
        offset = 0
        for i, length in enumerate(msg.cir_len):
            anchor_id = msg.anchor_ids[i]
            cir_by_anchor[anchor_id] = list(msg.cir_data[offset:offset + length])
            offset += length

        # 앵커당 1행
        for i, anchor_id in enumerate(msg.anchor_ids):
            cir_samples = cir_by_anchor.get(anchor_id, [])
            # 40개 고정
            cir_samples = (cir_samples + [0.0] * 40)[:40]

            row = {
                'wall_time': wall_time,
                'ros_time':  ros_time,
                'seq':       msg.seq_num,
                'tag':       msg.tag_id,
                'anchor_id': anchor_id,
                'dist':      int(msg.dist[i]),
                'rsl':       round(msg.rsl[i], 2),
                'fpidx':     msg.fpidx[i],
                'fprsl':     round(msg.fprsl[i], 2),
                'fpns':      round(msg.fpns[i], 2),
                'ppidx':     msg.ppidx[i],
                'pprsl':     round(msg.pprsl[i], 2),
                'ppns':      round(msg.ppns[i], 2),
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
        # 고보율(예: 460800)에서 보드 UART가 한꺼번에 쏟아진 바이트를 놓쳐
        # 명령이 깨진다(예: "-PADDR" 유실). 문자 사이에 char_delay 만큼 쉬며
        # 1바이트씩 flush하여 전송해 유실을 막는다. (손으로 천천히 치는 것과 동일)
        data = (cmd.strip() + '\r\n').encode()
        with self._serial_lock:
            if self._char_delay and self._char_delay > 0:
                for b in data:
                    self._ser.write(bytes([b]))
                    self._ser.flush()
                    time.sleep(self._char_delay)
            else:
                self._ser.write(data)
                self._ser.flush()
            self.get_logger().info(f'Sent: {cmd.strip()}')

    def _read_loop(self):
        block_lines = []

        while self._running:
            if self._ser is None or not self._ser.is_open:
                time.sleep(1.0)
                self._open_serial()
                continue

            try:
                with self._serial_lock:
                    raw = self._ser.readline()
            except serial.SerialException as e:
                self.get_logger().error(f'Read error: {e}')
                self._ser = None
                continue

            if not raw:
                continue

            line = raw.decode('utf-8', errors='replace').strip()
            if not line:
                continue

            if is_block_start(line):
                if block_lines:
                    self._process_block(block_lines)
                block_lines = [line]
            else:
                block_lines.append(line)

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
        msg.rsl             = [float(x) for x in parsed.get('rsl',   [])]
        msg.fpidx           = [int(x)   for x in parsed.get('fpidx', [])]
        msg.fprsl           = [float(x) for x in parsed.get('fprsl', [])]
        msg.fpns            = [float(x) for x in parsed.get('fpns',  [])]
        msg.ppidx           = [int(x)   for x in parsed.get('ppidx', [])]
        msg.pprsl           = [float(x) for x in parsed.get('pprsl', [])]
        msg.ppns            = [float(x) for x in parsed.get('ppns',  [])]

        cir_dict = parsed.get('cir', {})

        self.get_logger().debug(f'Parsed block: anchor_ids={msg.anchor_ids}, dist={msg.dist}')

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
        if getattr(self, '_file', None) is not None:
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
