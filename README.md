# uwb_driver

ROS 2 Humble 패키지. Qorvo **DWM3001 CDK** 보드의 시리얼 출력을 수신하여 ROS 2 토픽으로 퍼블리시하고, CSV로 로깅한다.

---

## 목차

1. [사전 준비](#1-사전-준비)
2. [DWM3001 CDK 연결 및 펌웨어 설정](#2-dwm3001-cdk-연결-및-펌웨어-설정)
3. [빌드](#3-빌드)
4. [설정 (config/uwb_driver.yaml)](#4-설정-configuwb_driveryaml)
5. [실행](#5-실행)
6. [메시지 정의](#6-메시지-정의)
7. [CSV 로그](#7-csv-로그)
8. [rosbag → CSV 추출](#8-rosbag--csv-추출)
9. [패키지 구성](#9-패키지-구성)

---

## 1. 사전 준비

### ROS 2 환경

- ROS 2 Humble
- 의존 패키지: `rclpy`, `std_msgs`, `rosidl_default_generators`

```bash
sudo apt install ros-humble-rclpy ros-humble-std-msgs
```

### Python 의존성

```bash
pip install pyserial
```

### 시리얼 포트 권한

USB CDC 장치(`/dev/ttyACM*`) 또는 하드웨어 시리얼(`/dev/ttyHS*`)에 접근하려면 사용자를 `dialout` 그룹에 추가한다.

```bash
sudo usermod -aG dialout $USER
# 이후 재로그인 또는 newgrp dialout
```

---

## 2. DWM3001 CDK 연결 및 펌웨어 설정

### 하드웨어 연결

| 환경 | 포트 | 비고 |
|---|---|---|
| 일반 Linux (USB CDC) | `/dev/ttyACM0` | USB 케이블로 PC에 직접 연결 |
| VOXL2 (Modal AI) | `/dev/ttyHS2` | 보드 하드웨어 시리얼 |

포트 확인:

```bash
ls -l /dev/ttyACM* /dev/ttyHS*
# 또는
dmesg | grep tty | tail -20
```

### DWM3001 CDK 펌웨어 출력 형식

이 드라이버는 DWM3001 CDK의 **TWR (Two-Way Ranging) 예제 펌웨어**가 내보내는 텍스트 스트림을 파싱한다. 각 측정 블록은 `seq:` 라인으로 시작하며 다음 형식을 따른다.

```
seq:123
tag:A1B2
anchor:[1, 2, 3]
dist:[1024, 2048, 3072]
rsl:[-68.5, -72.1, -75.3]
fpidx:[740, 741, 739]
fprsl:[-69.0, -73.0, -76.0]
fpns:[10.2, 11.5, 9.8]
ppidx:[742, 743, 741]
pprsl:[-68.0, -71.5, -74.8]
ppns:[10.0, 11.0, 9.5]
CIR[0]:[0.1, 0.2, ..., 0.0]
CIR[1]:[0.0, 0.3, ..., 0.1]
CIR[2]:[0.2, 0.1, ..., 0.0]
```

| 필드 | 설명 |
|---|---|
| `seq` | 측정 시퀀스 번호 |
| `tag` | 태그 ID (hex 문자열) |
| `anchor` | 측정에 참여한 앵커 ID 목록 |
| `dist` | 앵커별 거리 (mm 단위 정수) |
| `rsl` | Received Signal Level (dBm) |
| `fpidx` | First Path 샘플 인덱스 (CIR 배열 내 위치) |
| `fprsl` | First Path RSL (dBm) |
| `fpns` | First Path Noise Sigma |
| `ppidx` | Peak Path 샘플 인덱스 |
| `pprsl` | Peak Path RSL (dBm) |
| `ppns` | Peak Path Noise Sigma |
| `CIR[n]` | 앵커 n의 Channel Impulse Response 샘플 배열 |

### 초기화 명령 (init_cmds)

펌웨어에 따라 스트리밍 시작 명령이 필요할 수 있다. `config/uwb_driver.yaml`의 `init_cmds`에 전송할 명령어를 추가한다.

```yaml
init_cmds: ["les", "aurs 1 1"]  # 예시: 스트리밍 시작 명령
```

명령이 불필요하면 기본값(`[""]`)을 유지한다.

---

## 3. 빌드

```bash
cd ~/ros2_humble
colcon build --packages-select uwb_driver
source install/setup.bash
```

---

## 4. 설정 (config/uwb_driver.yaml)

```yaml
uwb_serial_node:
  ros__parameters:
    port: "/dev/ttyHS2"       # 시리얼 포트 경로
    baud: 115200               # 보드레이트 (DWM3001 CDK 기본값)
    topic: "sensor/uwb/range" # 퍼블리시할 토픽 이름
    frame_id: "uwb_link"      # 메시지 header.frame_id
    init_cmds: [""]            # 포트 오픈 후 전송할 명령어 목록
    read_timeout: 1.0          # 시리얼 readline 타임아웃 (초)
```

`uwb_logger_node`는 `topic` 파라미터만 사용하며, 동일한 YAML에서 읽는다.

런치 시 YAML 경로를 오버라이드할 수 있다:

```bash
ros2 launch uwb_driver uwb_driver.launch.py config:=/path/to/custom.yaml
```

---

## 5. 실행

### launch 파일로 실행 (권장)

```bash
ros2 launch uwb_driver uwb_driver.launch.py
```

`uwb_serial_node`와 `uwb_logger_node`가 함께 실행된다.

### 개별 실행

```bash
# 시리얼 → 토픽
ros2 run uwb_driver uwb_serial_node.py

# CSV 로거 (별도 터미널)
ros2 run uwb_driver uwb_logger_node.py
```

### 파라미터 오버라이드 (개별 실행 시)

```bash
ros2 run uwb_driver uwb_serial_node.py \
  --ros-args -p port:=/dev/ttyACM0 -p baud:=115200
```

### 토픽 확인

```bash
ros2 topic echo sensor/uwb/range
ros2 topic hz sensor/uwb/range
```

---

## 6. 메시지 정의

### `uwb_driver/UwbRange`

`sensor/uwb/range` 토픽으로 퍼블리시되는 원시 측정값.

```
std_msgs/Header header     # stamp, frame_id
uint32   seq_num           # 시퀀스 번호
string   tag_id            # 태그 ID

int32[]   anchor_ids       # 앵커 ID 목록
float32[] dist             # 거리 (mm)
float32[] rsl              # Received Signal Level (dBm)

int32[]   fpidx            # First Path 인덱스
float32[] fprsl            # First Path RSL (dBm)
float32[] fpns             # First Path Noise Sigma

int32[]   ppidx            # Peak Path 인덱스
float32[] pprsl            # Peak Path RSL (dBm)
float32[] ppns             # Peak Path Noise Sigma

float32[] cir_data         # 전체 CIR 샘플 (앵커별 연속 배열)
uint32[]  cir_len          # 앵커별 CIR 샘플 수
```

`cir_data`는 앵커 순서대로 이어 붙인 1차원 배열이며, `cir_len[i]`가 i번째 앵커의 샘플 수를 나타낸다.

### `uwb_driver/UwbNlosResult`

NLOS 보정 처리 결과용 메시지 (별도 노드에서 사용).

```
std_msgs/Header header
uint32 seq_num
string tag_id

int32[]   anchor_ids       # 앵커 ID
float32[] dist             # 원시 거리 (mm)
float32[] corrected_dist   # 보정된 거리 (mm)
bool[]    is_nlos          # NLOS 여부
float32[] nlos_conf        # NLOS 확신도 (0.0 = LOS, 1.0 = NLOS)
```

---

## 7. CSV 로그

`uwb_logger_node`는 실행 시각 기준 타임스탬프 파일명으로 CSV를 생성한다.

저장 경로: `<패키지 설치 경로>/logs/uwb_YYYY-MM-DD_HH-MM-SS.csv`

각 앵커당 1행으로 기록되며 컬럼 구성:

| 컬럼 | 설명 |
|---|---|
| `wall_time` | 시스템 시각 (`YYYY-MM-DD HH:MM:SS.mmm`) |
| `ros_time` | ROS stamp (nanoseconds) |
| `seq` | 시퀀스 번호 |
| `tag` | 태그 ID |
| `anchor_id` | 앵커 ID |
| `dist` | 거리 (mm, 정수) |
| `rsl` | RSL (dBm) |
| `fpidx` | First Path 인덱스 |
| `fprsl` | First Path RSL |
| `fpns` | First Path Noise |
| `ppidx` | Peak Path 인덱스 |
| `pprsl` | Peak Path RSL |
| `ppns` | Peak Path Noise |
| `cir_0` ~ `cir_39` | CIR 샘플 (40개 고정, 부족하면 0 패딩) |

---

## 8. rosbag → CSV 추출

rosbag2로 녹화한 bag 파일에서 UwbRange 토픽을 직접 CSV로 추출한다.

ROS 2 환경이 소싱된 Python(`rospython` alias 사용)으로 실행해야 한다.

```bash
# 기본 (CSV는 bag 폴더 안에 uwb_range.csv로 저장)
rospython test/extract_uwb_csv_from_bag.py <bag_폴더_경로>

# 출력 경로 지정
rospython test/extract_uwb_csv_from_bag.py <bag_폴더_경로> -o /path/to/output.csv

# 다른 토픽 추출
rospython test/extract_uwb_csv_from_bag.py <bag_폴더_경로> --topic sensor/uwb/range
```

- `<bag_폴더_경로>`는 `metadata.yaml`이 있는 **폴더**를 지정 (`.db3` 파일 경로가 아님)
- 일반 `python3`이나 venv Python으로는 `rosbag2_py`, `rclpy`를 찾지 못할 수 있음

---

## 9. 패키지 구성

```
uwb_driver/
├── config/
│   └── uwb_driver.yaml          # 노드 파라미터
├── launch/
│   └── uwb_driver.launch.py     # uwb_serial_node + uwb_logger_node 동시 실행
├── msg/
│   ├── UwbRange.msg             # 원시 측정값 메시지
│   └── UwbNlosResult.msg        # NLOS 보정 결과 메시지
├── scripts/
│   ├── uwb_serial_node.py       # 시리얼 수신 → ROS 토픽 퍼블리셔
│   ├── uwb_logger_node.py       # ROS 토픽 → CSV 로거
│   └── uwb_parser.py            # 시리얼 텍스트 블록 파서
└── test/
    └── extract_uwb_csv_from_bag.py  # rosbag2 → CSV 추출 유틸리티
```

# 10. Voxl2 

```bash
앵커(RESPONDER):  RESPF -MULTI -ADDR=1 -PADDR=0 -ID=20
태그(INITIATOR):  INITF -MULTI -ADDR=0 -PADDR=[1,2,3,4,5,6,7,8] -ID=20
```

```bash
git clone https://github.com/yblee1223/uwb_driver.git
colcon build --packages-select uwb_driver --symlink-install # to ros2_ws/
chmod +x scripts/uwb_serial_node.py
```