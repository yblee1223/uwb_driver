# uwb_driver

ROS 2 Humble 패키지. Qorvo **DWM3001 CDK** 보드(펌웨어: `DW3_QM33_SDK`, FiRa DS-TWR)의 시리얼 출력을 수신·파싱하여 ROS 2 토픽으로 퍼블리시한다.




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



## 2. 클론과 빌드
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

## 3. 하드웨어 연결 및 포트 확인

DWM3001 CDK 보드 1개는 보통 **2개의 CDC 시리얼 포트**로 열거된다(온보드 J-Link VCOM + 애플리케이션 CDC). 따라서 태그·앵커 2대를 연결하면 `/dev/ttyACM0` ~ `/dev/ttyACM3`처럼 여러 개가 나타난다.

| 환경 | 포트 예시 | 비고 |
|---|---|---|
| 일반 Linux (USB CDC) | `/dev/ttyACM*` | 애플리케이션 CDC 포트를 사용 |
| VOXL2 (Modal AI) | `/dev/ttyHS2` | USB 포트 |
| VOXL2 (Modal AI) | `/dev/ttyHS2` | UART 포트 |

포트 연결 확인:

```bash
ls -l /dev/ttyACM* /dev/ttyHS*
```

nordic & Jlink port 확인:
```bash
# uwb_driver 디렉토리에서 
source tools/flash.sh
uwb-ports
```


## 4. 펌웨어(FiRa CLI) 설정 — 앵커/태그 명령

펌웨어는 Qorvo `DW3_QM33_SDK`의 **FiRa CLI**다. 명령 형식은 `CMD -OPT=VALUE`, 개행은 `\r\n`.

tag firmware: `firmware/UWB_Tag_UART.hex`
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



## 5. 펌웨어 출력 형식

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



## 6. 설정 (config/uwb_driver.yaml)

```yaml
uwb_serial_node:
  ros__parameters:
    port: "/dev/ttyACM0"        # 시리얼 포트 경로 (태그)
    baud: 115200               # 보드레이트 (DWM3001 CDK 기본값)
    topic: "sensor/uwb/range"  # 퍼블리시할 토픽 이름
    frame_id: "uwb_link"       # 메시지 header.frame_id
    mode: "tag"                # tag | listener (태그에 붙는지, 리스너에 붙는지)
    init_cmds: ["STOP", "DIAG 1", "INITF -MULTI -ADDR=0 -PADDR=[1,2,3,4,5,6,7,8]"]  # mode=tag: 포트 오픈 후 태그에 전송
    listener_init_cmds: ["STOP", "LINK 1", "LINKSTAT 0", "LISTENF"]  # mode=listener: 리스너에 전송. LINK는 태그와 같은 id
    read_timeout: 1.0          # 시리얼 readline 타임아웃 (초)
    log_csv: false             # CSV 로깅 on/off (기본: 안 함)
    log_dir: ""                # CSV 저장 폴더 (빈 값이면 <패키지>/logs)
```

- `init_cmds`: 포트 오픈 직후 순서대로 전송된다. 태그를 진단 모드로 **1:N(최대 8앵커) 레인징** 시작시키는 `STOP → DIAG 1 → INITF -MULTI ...` 시퀀스를 넣어 둔다. 명령이 불필요하면 `[""]`로 둔다.
- `mode`: 기본 `tag`. `listener`로 두면 `init_cmds` 대신 `listener_init_cmds`를 보낸다. 리스너의 출력은 태그와 바이트 단위로 같으므로 파싱·토픽은 동일하다 ([7.4절](#74-리스너-모드--지상국에서-태그-출력-받기)).
- `listener_init_cmds`: `mode=listener`일 때 리스너 보드에 보내는 시퀀스. `LINK <n>`은 태그에 넣은 짝 id와 같아야 하고 IDLE에서만 받으므로 `STOP` 뒤에 둔다. `LINKSTAT 0`은 손실 카운터 초기화. 리스너에 `LINK`가 `SAVE`돼 있으면 `LINK` 줄은 생략해도 된다.
- `log_csv`: 기본 `false` — 퍼블리시만 한다. `true`로 하면 CSV도 남긴다.


## 7. 실행

노드가 `config/uwb_driver.yaml`을 **직접 읽어** 파라미터 기본값을 구성한다. 그래서 **`ros2 run`과 `ros2 launch` 둘 다 동작하고, 결과도 같다.**

| | `ros2 run` | `ros2 launch` |
|---|---|---|
| 옵션 문법 | `--ros-args -p key:=value` | `key:=value` |
| 로그 파일 | 남지 않음 (터미널만) | `~/.ros/log/` 에 저장 |
| 여러 노드 동시 실행 | 불가 (터미널 1개당 1노드) | 가능 |
| 쓰기 좋은 때 | 빠른 디버깅, 재시작 반복 | 실험 기록, 나중에 노드 추가 |

### 7.1 `ros2 run`

```bash
ros2 run uwb_driver uwb_serial_node.py
```

옵션을 줄 때는 **`--ros-args`를 반드시 앞에** 붙인다. 빠뜨리면 조용히 무시된다.

```bash
ros2 run uwb_driver uwb_serial_node.py --ros-args -p port:=/dev/ttyACM3
```

| 하고 싶은 것 | 옵션 |
|---|---|
| 포트 변경 | `-p port:=/dev/ttyACM3` |
| 보드레이트 변경 | `-p baud:=460800` |
| 토픽 이름 변경 | `-p topic:=/uwb/range` |
| CSV 로깅 켜기 | `-p log_csv:=true` |
| 리스너 모드 | `-p mode:=listener` ([7.4절](#74-리스너-모드--지상국에서-태그-출력-받기)) |
| 다른 config 파일 | `-p config:=/path/to/custom.yaml` |
| 로그 레벨 | `--log-level debug` |

`--log-level`은 파라미터가 아니라 **ROS 인자**라서 `-p` 없이 쓴다.

```bash
# 커스텀 config + CSV on + debug 로그
ros2 run uwb_driver uwb_serial_node.py --ros-args \
  -p config:=$HOME/ros2_humble/src/fire_dept/uwb/uwb_driver/config/uwb_driver.yaml \
  -p port:=/dev/ttyACM3 -p log_csv:=true \
  --log-level debug
```

### 7.2 `ros2 launch`

```bash
ros2 launch uwb_driver uwb_driver.launch.py
```

launch 인자는 `--ros-args`도 `-p`도 필요 없다.

```bash
ros2 launch uwb_driver uwb_driver.launch.py port:=/dev/ttyACM3 log_level:=debug
```

| 인자 | 기본값 | 설명 |
|---|---|---|
| `config` | 설치된 `share/uwb_driver/config/uwb_driver.yaml` | 파라미터 YAML 경로 |
| `port` | (빈 값 → YAML) | 시리얼 포트 |
| `baud` | (빈 값 → YAML) | 보드레이트 |
| `topic` | (빈 값 → YAML) | 퍼블리시 토픽 |
| `log_csv` | (빈 값 → YAML) | CSV 로깅 on/off |
| `mode` | (빈 값 → YAML) | `tag` \| `listener` |
| `log_level` | (빈 값 → `info`) | `debug`\|`info`\|`warn`\|`error`\|`fatal` |

**빈 값은 "지정 안 함"을 뜻한다.** 인자를 주지 않으면 YAML 값이 그대로 살아 있고, 준 것만 덮어쓴다.

```bash
# 전체 인자 목록 보기
ros2 launch uwb_driver uwb_driver.launch.py --show-args
```

`frame_id`, `read_timeout`, `init_cmds`는 launch 인자로 노출되어 있지 않다. 바꾸려면 YAML을 수정하거나 `config:=`로 다른 파일을 지정한다.

> ⚠️ `ros2 launch --debug`는 **launch 시스템 자체**의 디버그 모드다. 노드 로그 레벨과 무관하니 `log_level:=debug`를 쓴다.

### 7.3 우선순위

두 방식 모두 동일하다.

```
코드 하드코딩  <  YAML  <  명령행 오버라이드
```

YAML 값이 `declare_parameter`의 기본값 자리로 들어가고, `-p`(run) 또는 launch 인자가 그 위를 덮는다. 예를 들어 YAML에 `baud: 115200`이 있어도 `-p baud:=460800`을 주면 460800이 쓰인다.

### 7.4 리스너 모드 — 지상국에서 태그 출력 받기

현장에서는 태그(INITF)에 PC를 붙일 수 없다. 태그는 측정 행을 nRF52 2.4 GHz 라디오(ESB)로 미러링하고, 지상국의 두 번째 보드(**LISTENF**)가 같은 행을 UART로 그대로 출력한다. 리스너 출력은 태그 출력과 **바이트 단위로 같다**(패킷 손실 시 그 라운드의 일부 행만 빠지고 행 단위 정렬은 유지). 그래서 드라이버는 파싱·토픽을 그대로 두고, **어느 보드에 붙는지와 초기화 명령만** `mode`로 바꾼다.

| | `mode: tag` (기본) | `mode: listener` |
|---|---|---|
| 붙는 포트 | 태그의 SEGGER(UART) 포트 | 리스너의 SEGGER(UART) 포트 |
| 오픈 후 전송 | `init_cmds` (`STOP → DIAG 1 → INITF …`) | `listener_init_cmds` (`STOP → LINK <n> → LINKSTAT 0 → LISTENF`) |
| 종료 시 | `STOP` | `STOP` |

```bash
ros2 run uwb_driver uwb_serial_node.py --ros-args -p mode:=listener -p port:=/dev/ttyACM3
ros2 launch uwb_driver uwb_driver.launch.py mode:=listener port:=/dev/ttyACM3
```

- 태그는 미리 `LINK <n>` → `SETAPP INITF` → `SAVE`로 설정해 현장에서 자동 시작하게 둔다. 리스너의 `LINK <n>`은 그 값과 같아야 한다(1~255, 85·170 제외).
- 확인: 리스너 포트에서 `LINKSTAT` → `RX link <n> pkts N lost 0 skipped 0 bad 0 …`. `lost`가 늘면 거리·차폐 문제.
- 리스너 포트를 `screen` 등 다른 프로그램으로 열어 둔 채 노드를 띄우면 `Device or resource busy`로 열리지 않는다. 포트는 한 번에 하나만 연다.
- 태그·리스너 펌웨어와 `LINK`/`LISTENF`/`LINKSTAT` 명령의 상세는 펌웨어 저장소의 Listener 문서를 본다.

### 실행 순서

1. **앵커** 기동: 앵커마다 고유 주소로 `RESPF -MULTI -ADDR=<n> -PADDR=0` (n=1..8) ([3절](#3-펌웨어fira-cli-설정--앵커태그-명령))
2. **태그(드라이버)** 실행: 노드가 YAML의 `init_cmds`(`STOP → DIAG 1 → INITF -MULTI ...`)를 자동 전송 → 8슬롯 블록 출력 → 응답 앵커만 퍼블리시·기록
   - 지상국 구성이면 태그 대신 **리스너** 포트에 `mode:=listener`로 붙는다 ([7.4절](#74-리스너-모드--지상국에서-태그-출력-받기)). 태그는 현장에서 자동 시작.

앵커가 먼저 듣고 있어야 태그가 세션을 연다. 앵커 설정은 [`tools/`의 `uwb-up`](docs/how%20to%20use%20tools.md)으로 한 번에 할 수도 있다.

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
