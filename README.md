# uwb_driver

ROS 2 Humble 패키지. Qorvo **DWM3001 CDK** 보드(펌웨어: `DW3_QM33_SDK`, FiRa DS-TWR)의 시리얼 출력을 수신·파싱하여 ROS 2 토픽으로 퍼블리시한다.

---

## 목차

- [uwb\_driver](#uwb_driver)
  - [목차](#목차)
  - [1. 사전 준비](#1-사전-준비)
    - [ROS 2 환경](#ros-2-환경)
    - [⚠️ Python 인터프리터 주의 (Anaconda 충돌)](#️-python-인터프리터-주의-anaconda-충돌)
  - [2. 하드웨어 연결 및 포트 확인](#2-하드웨어-연결-및-포트-확인)
  - [3. 펌웨어(FiRa CLI) 설정 — 앵커/태그 명령](#3-펌웨어fira-cli-설정--앵커태그-명령)
    - [역할](#역할)
    - [주소/세션 매칭 규칙](#주소세션-매칭-규칙)
    - [예시 명령](#예시-명령)
    - [⚠️ DIAG는 IDLE 상태에서만 설정 가능](#️-diag는-idle-상태에서만-설정-가능)
  - [4. 펌웨어 출력 형식](#4-펌웨어-출력-형식)
  - [5. 클론과 빌드](#5-클론과-빌드)
  - [6. 설정 (config/uwb\_driver.yaml)](#6-설정-configuwb_driveryaml)
  - [7. 실행](#7-실행)
    - [실행 순서](#실행-순서)
    - [토픽 확인](#토픽-확인)
  - [8. 메시지 정의](#8-메시지-정의)
    - [`uwb_driver/UwbRange`](#uwb_driveruwbrange)

---

## 1. 사전 준비

### ROS 2 환경

- ROS 2 Humble (**시스템 Python 3.10** 기반)
- 의존 패키지: `rclpy`, `std_msgs`, `rosidl_default_generators`

### ⚠️ Python 인터프리터 주의 (Anaconda 충돌)

ROS 2 Humble의 `rclpy`는 **시스템 Python 3.10**용으로 빌드되어 있다. Anaconda(예: Python 3.13)가 활성화된 상태로 실행하면 다음 오류가 난다.

```
ModuleNotFoundError: No module named 'rclpy._rclpy_pybind11'
```

빌드·실행 전 반드시 시스템 Python이 잡히도록 conda를 비활성화한다.

```bash
conda deactivate            # base까지 빠질 때까지 (필요 시 여러 번)
which python3               # /usr/bin/python3 여야 함
python3 --version           # 3.10.x
```

`pyserial`도 **시스템 Python 3.10** 쪽에 설치되어 있어야 한다(anaconda 쪽에 설치한 것은 인식되지 않음).

```bash
sudo apt install python3-serial     # 또는: /usr/bin/python3 -m pip install pyserial
python3 -c "import serial; print('pyserial', serial.__version__)"
```

---

## 2. 하드웨어 연결 및 포트 확인

DWM3001 CDK 보드 1개는 보통 **2개의 CDC 시리얼 포트**로 열거된다(온보드 J-Link VCOM + 애플리케이션 CDC). 따라서 태그·앵커 2대를 연결하면 `/dev/ttyACM0` ~ `/dev/ttyACM3`처럼 여러 개가 나타난다.

| 환경 | 포트 예시 | 비고 |
|---|---|---|
| 일반 Linux (USB CDC) | `/dev/ttyACM*` | 애플리케이션 CDC 포트를 사용 |
| VOXL2 (Modal AI) | `/dev/ttyHS2` | USB 포트 |
| VOXL2 (Modal AI) | `/dev/ttyHS2` | UART 포트 |

포트 확인:

```bash
ls -l /dev/ttyACM* /dev/ttyHS*
```

JLink 포트확인:
```bash
c=0; for l in /dev/serial/by-id/*SEGGER*; do [ -e "$l" ] || continue; echo "SN $(basename "$l"|sed -E 's/.*J-Link_0*([0-9]+)-if00/\1/') -> $(readlink -f "$l")"; c=$((c+1)); done; echo "firmware 포트: ${c}개"
```

Nordic 포트확인:
```bash
for l in /dev/serial/by-id/*Nordic*; do
  [ -e "$l" ] || continue
  prod=$(echo "$l" | grep -oE "Product_[A-F0-9]+" | cut -d_ -f2)
  port=$(readlink -f "$l")
  echo "$port  (Nordic $prod)"
done | sort
```


어느 포트가 명령을 받는 애플리케이션 CDC인지 헷갈리면, 해당 포트에 `HELP\r\n`을 보내 응답하는 포트를 찾는다. 응답 배너에 `DWM3001CDK - DW3_QM33_SDK - FreeRTOS`가 보이면 맞는 포트다.

---

## 3. 펌웨어(FiRa CLI) 설정 — 앵커/태그 명령

펌웨어는 Qorvo `DW3_QM33_SDK`의 **FiRa CLI**다. 명령 형식은 `CMD -OPT=VALUE`, 개행은 `\r\n`.

tag firmware: `firmware/UWB_Tag_firmware.hex`
anchor firmware: `firmware/UWB_Anchor_firmware.hex`

### 역할

| 역할 | 명령 | 비고 |
|---|---|---|
| 태그 | `INITF` | INITIATOR (거리·CIR 측정 블록을 출력하는 쪽) |
| 앵커 | `RESPF` | RESPONDER |
| 진단 모드 | `DIAG 1` | **CIR/noise/rsl 등 상세 진단 블록 출력을 켠다** |
| 정지 | `STOP` | 실행 중인 세션 정지 |

### 주소/세션 매칭 규칙

- **세션 ID 동일**: 양쪽 `-ID` 값이 같아야 한다.
- 태그 `-ADDR`(자기 주소) ↔ 앵커 `-PADDR`(상대 주소)
- 앵커 `-ADDR`(자기 주소) ↔ 태그 `-PADDR`(상대 주소)
- 앵커 여러 대(1:N): 태그 `-PADDR=[1,2,3]`, 앵커마다 `-ADDR`를 다르게

### 예시 명령
앵커(RESPONDER):
```text
RESPF -MULTI -ADDR=1 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=2 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=3 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=4 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=5 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=6 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=7 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=8 -PADDR=0 -ID=20
```

태그(INITIATOR):  
```text
INITF -MULTI -ADDR=0 -PADDR=[1,2,3,4,5,6,7,8] -ID=20
```

### ⚠️ DIAG는 IDLE 상태에서만 설정 가능

세션이 돌고 있는 중에 `DIAG 1`을 보내면 `error incompatible mode`가 뜬다. 반드시 **`STOP` → `DIAG 1` → `INITF`** 순서로 보낸다. 태그의 이 시퀀스는 드라이버의 `init_cmds`가 자동으로 전송한다([6절](#6-설정-configuwb_driveryaml) 참고).

**앵커는 드라이버가 제어하지 않으므로 별도로 띄워야 한다.** (앵커 포트에 직접 접속하거나, 앵커에서 `SAVE`로 기본앱을 저장해 부팅 시 자동 시작)

---

## 4. 펌웨어 출력 형식

| 필드 | 설명 |
|---|---|
| `seq` | 측정 시퀀스 번호 |
| `tag` | 태그 ID (hex 문자열) |
| `anchor` | 앵커 ID 슬롯 (8칸 고정) |
| `dist` | 앵커별 거리 (정수, cm) |
| `noise` | 노이즈 레벨 |
| `rsl` | Received Signal Level (dBm) |
| `fpidx` | First Path 샘플 인덱스 (CIR 배열 내 위치) |
| `fprsl` | First Path RSL (dBm) |
| `fpns` | First Path 시간 (ns) |
| `ppidx` | Peak Path 샘플 인덱스 |
| `pprsl` | Peak Path RSL (dBm) |
| `CIR[k]` | k번째 슬롯의 Channel Impulse Response. |


---

## 5. 클론과 빌드
```bash
git clone -b version/1.0 --single-branch https://github.com/yblee1223/uwb_driver.git 
# 꼭 version/1.0 브랜치를 사용해야함
chmod +x uwb_driver/scripts/uwb_serial_node.py 
# node 파일의 실행 권환 부여, voxl에서 사용시 필수!
```

```bash
conda deactivate                       
# 시스템 Python 3.10 사용, 
# import 에러가 나면 꼭 확인, which python으로 python 실행경로를 볼 수 있음
cd ~/ros2_humble
colcon build --packages-select uwb_driver --symlink-install
source install/setup.bash
```

만약 이전 캐시가 남아 문제가 생기면:

```bash
rm -rf build/uwb_driver install/uwb_driver
colcon build --packages-select uwb_driver --symlink-install
source install/setup.bash
```

---

## 6. 설정 (config/uwb_driver.yaml)

```yaml
uwb_serial_node:
  ros__parameters:
    port: "/dev/ttyACM0"        # 시리얼 포트 경로 (태그)
    baud: 115200               # 보드레이트 (DWM3001 CDK 기본값)
    topic: "sensor/uwb/range"  # 퍼블리시할 토픽 이름
    frame_id: "uwb_link"       # 메시지 header.frame_id
    init_cmds: ["STOP", "DIAG 1", "INITF -MULTI -ADDR=0 -PADDR=[1,2,3,4,5,6,7,8]"]  # 포트 오픈 후 태그에 전송
    read_timeout: 1.0          # 시리얼 readline 타임아웃 (초)
    log_csv: false             # CSV 로깅 on/off (기본: 안 함)
    log_dir: ""                # CSV 저장 폴더 (빈 값이면 <패키지>/logs)
```

- `init_cmds`: 포트 오픈 직후 순서대로 전송된다. 태그를 진단 모드로 **1:N(최대 8앵커) 레인징** 시작시키는 `STOP → DIAG 1 → INITF -MULTI ...` 시퀀스를 넣어 둔다. 명령이 불필요하면 `[""]`로 둔다.
- `log_csv`: 기본 `false` — 퍼블리시만 한다. `true`로 하면 CSV도 남긴다.

---

## 7. 실행

노드가 `config/uwb_driver.yaml`을 **직접 읽어** 파라미터 기본값을 구성하므로 **launch 파일이 필요 없다.** `ros2 run`으로 바로 실행한다.

태그의 포트 변경시에 옵션:
```bash
ros2 run uwb_driver uwb_serial_node.py --ros-args -p port:=/dev/ttyACM0
```

- 우선순위: **코드 기본값 < YAML < `-p` 오버라이드**. YAML 값이 기본으로 적용되고, `-p key:=value`가 항상 우선한다.
- 다른 config 파일 사용: `-p config:=/path/to/custom.yaml` (지정하면 그 파일을, 비우면 설치된 `share/uwb_driver/config/uwb_driver.yaml`을 읽는다)
- CSV 켜기: `-p log_csv:=true`

```bash
# 커스텀 config + CSV on 예시
ros2 run uwb_driver uwb_serial_node.py --ros-args \
  -p config:=$HOME/ros2_humble/src/fire_dept/uwb/uwb_driver/config/uwb_driver.yaml \
  -p port:=/dev/ttyACM0 -p log_csv:=true
```

### 실행 순서

1. **앵커** 기동: 앵커마다 고유 주소로 `RESPF -MULTI -ADDR=<n> -PADDR=0` (n=1..8) ([3절](#3-펌웨어fira-cli-설정--앵커태그-명령))
2. **태그(드라이버)** 실행: 노드가 YAML의 `init_cmds`(`STOP → DIAG 1 → INITF -MULTI ...`)를 자동 전송 → 8슬롯 블록 출력 → 응답 앵커만 퍼블리시·기록

### 토픽 확인

```bash
ros2 topic list                        # /sensor/uwb/range 하나만 보이면 정상
ros2 topic echo --once sensor/uwb/range
ros2 topic hz sensor/uwb/range
```

> 값이 모두 0으로 나오면 태그↔앵커 레인징이 성공하지 못한 것이다(`RX_TIMEOUT`). 세션 ID와 주소(`-ID`/`-ADDR`/`-PADDR`)가 양쪽에서 올바르게 매칭됐는지 확인한다.

---

## 8. 메시지 정의

### `uwb_driver/UwbRange`

`sensor/uwb/range` 토픽으로 퍼블리시되는 원시 측정값.

```
std_msgs/Header header     # stamp, frame_id
uint32   seq_num           # 시퀀스 번호
string   tag_id            # 태그 ID

int32[]   anchor_ids       # 앵커 ID 목록
float32[] dist             # 거리 (cm)
float32[] noise            # 노이즈 레벨
float32[] rsl              # Received Signal Level (dBm)

int32[]   fpidx            # First Path 인덱스
float32[] fprsl            # First Path RSL (dBm)
float32[] fpns             # First Path 시간 (ns)

int32[]   ppidx            # Peak Path 인덱스
float32[] pprsl            # Peak Path RSL (dBm)
float32[] ppns             # Peak Path 시간 (ns)

float32[] cir_data         # 전체 CIR 샘플 (앵커별 연속 배열)
uint32[]  cir_len          # 앵커별 CIR 샘플 수
```

`cir_data`는 앵커 순서대로 이어 붙인 1차원 배열이며, `cir_len[i]`가 i번째 앵커의 샘플 수를 나타낸다.


```
INITF -MULTI -ADDR=0 -PADDR=[1,2,3,4,5,6,7,8] -ID=20
RESPF -MULTI -ADDR=1 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=2 -PADDR=0 -ID=20
RESPF -MULTI -ADDR=3 -PADDR=0 -ID=20
RESPF

```