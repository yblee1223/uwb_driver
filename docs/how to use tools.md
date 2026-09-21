# tools/ 사용법

`tools/`에는 UWB 보드를 다루는 도구 4개가 있다.

| 파일 | 용도 |
|---|---|
| [`flash.sh`](../tools/flash.sh) | J-Link로 펌웨어 굽기, 포트 목록 확인 |
| [`firmware.conf`](../tools/firmware.conf) | 펌웨어 이름 ↔ hex 경로 목록 |
| [`uwb.sh`](../tools/uwb.sh) | `uwb_ctl.py`의 셸 단축 함수 |
| [`uwb_ctl.py`](../tools/uwb_ctl.py) | 앵커·태그 일괄 설정 및 세션 시작 |
| [`uwb_duty.py`](../tools/uwb_duty.py) | UART 점유율(duty) 측정 |

---

## 0. 준비

### 셸 함수 등록

`~/.bashrc`에 아래 두 줄이 들어 있으면 어느 디렉터리에서든 쓸 수 있다. 이미 등록되어 있다.

```bash
# --- uwb_driver fleet control (uwb-list / uwb-anchors / uwb-tag / uwb-up / uwb-log) ---
[ -f /home/incsl-yb/ros2_humble/src/fire_dept/uwb/uwb_driver/tools/uwb.sh ] && \
    source /home/incsl-yb/ros2_humble/src/fire_dept/uwb/uwb_driver/tools/uwb.sh

# --- J-Link flashing (uwb-ports / uwb-flash / uwb-flash-list) ---
[ -f /home/incsl-yb/ros2_humble/src/fire_dept/uwb/uwb_driver/tools/flash.sh ] && \
    source /home/incsl-yb/ros2_humble/src/fire_dept/uwb/uwb_driver/tools/flash.sh
```

수정 후에는 새 터미널을 열거나 `sb`(= `source ~/.bashrc`)를 실행한다.

> `uwb-*` 함수는 **이 저장소**의 `tools/uwb_ctl.py`를 실행한다(`uwb.sh`가 자기 저장소를 `UWB_ROOT` 기본값으로 잡음). 다른 저장소의 것을 쓰고 싶으면 `export UWB_ROOT=<경로>` 를 source 줄 **앞**에 둔다.

### 의존성

```bash
command -v JLinkExe                       # SEGGER J-Link 소프트웨어
python3 -c "import serial; print('ok')"   # pyserial (시스템 Python 3.10)
```

conda가 활성화되어 있으면 `conda deactivate` 후 사용한다.

---

## 1. 하드웨어 구조 — 보드 1대에 포트 2개

이걸 모르면 모든 게 헷갈린다. **DWM3001CDK 한 대는 시리얼 포트를 두 개 만든다.**

| 포트 | 정체 | 역할 | Baud |
|---|---|---|---|
| **Nordic** CDC | nRF52833의 자체 USB | CLI 콘솔. 앵커는 이것만 쓴다 | 115200 (CDC라 실제로는 무시됨) |
| **SEGGER** VCOM | J-Link OB가 물고 있는 UART | 펌웨어 굽기 + **태그 측정 데이터** | **460800** (실제 UART, 펌웨어와 일치해야 함) |

- **앵커**는 Nordic 포트로 제어한다. J-Link 케이블이 없어도 된다. **Nordic 포트가 하나도 없으면**(모든 보드가 J-Link 케이블만 꽂힌 구성) 앵커도 SEGGER 포트 460800으로 제어한다 — UART 펌웨어라 CLI가 UART에 떠 있기 때문이다. `uwb-list`가 `(UART)`로 표시한다.
- **태그**는 `UART 1` 명령으로 콘솔을 UART로 전환한 뒤, **SEGGER 포트로 측정 블록을 뱉는다.** 전환 후 Nordic 포트는 입력은 받지만 아무것도 출력하지 않는다.

### 포트 확인 — `uwb-ports`

두 종류를 한 번에 보여주고 개수도 센다.

```
$ uwb-ports
J-Link (펌웨어 / 태그 UART)
  /dev/ttyACM3  SN 760215995

Nordic (CDC 콘솔)
  /dev/ttyACM0  F5058E8BEB59
  /dev/ttyACM1  E3FCF91F95F1
  ...
  /dev/ttyACM9  D7C28F919114

J-Link 1개, Nordic 8개   (-p 를 붙이면 같은 보드끼리 짝지어 준다)
```

### 같은 보드인지 확인 — `uwb-ports -p`

**한 보드의 두 포트는 서로 다른 USB 장치라, 목록만 봐서는 어느 Nordic 포트가 어느 J-Link와 같은 보드인지 알 수 없다.** USB 허브 위치도 케이블을 어디 꽂았느냐일 뿐 근거가 안 된다.

`-p`를 붙이면 **SWD로 `FICR.DEVICEADDR`를 읽어** 확실하게 짝지어 준다. 펌웨어가 이 값으로 USB 일련번호를 만들기 때문에(`app_usbd_serial_num_generate()`), 읽은 값이 곧 그 보드의 Nordic 일련번호다.

```
$ uwb-ports -p
SWD로 확인 중... (J-Link 1개, 타깃이 잠깐 멈춘다)
J-Link (펌웨어 / 태그 UART)
  /dev/ttyACM3  SN 760215995  ==  /dev/ttyACM9 (D7C28F919114)

Nordic (CDC 콘솔)
  /dev/ttyACM0  F5058E8BEB59
  ...
  /dev/ttyACM9  D7C28F919114  ==  J-Link 760215995

J-Link 1개, Nordic 8개, 같은 보드로 확인된 짝 1쌍
```

> ⚠️ `-p`는 J-Link 하나당 몇 초가 걸리고, 읽는 동안 **타깃이 잠깐 멈췄다가 다시 실행된다.** 측정 중에는 쓰지 않는 편이 좋다. 짝지어진 Nordic 일련번호가 곧 `UWB_TAG_SERIAL` 값이다.

> ⚠️ **`/dev/ttyACM*` 번호는 뽑았다 꽂을 때마다 밀린다.** 어제 `ttyACM4`가 J-Link였는데 오늘은 Nordic일 수 있다. 고정이 필요하면 `/dev/serial/by-id/...` 경로를 쓴다.

---

## 2. `flash.sh` — 펌웨어 굽기

### 명령 목록

| 명령 | 하는 일 |
|---|---|
| `uwb-ports` | Nordic·J-Link 포트 목록 + 개수 ([1절](#1-하드웨어-구조--보드-1대에-포트-2개)) |
| `uwb-ports -p` | + SWD로 같은 보드끼리 짝지어 표시 |
| `jlink-serials` | J-Link SN만 한 줄씩 (스크립트용) |
| `uwb-flash-list` | 등록된 펌웨어 목록과 파일 존재 여부 |
| `uwb-flash <이름>` | 연결된 **전 보드**에 굽기 |
| `uwb-flash <이름> <SN>` | **특정 보드 한 대**에만 굽기 |

### 펌웨어는 이름으로 고른다

MTM과 OTM은 hex 경로만 다르므로 [`tools/firmware.conf`](../tools/firmware.conf)에 이름을 등록해두고 `uwb-flash <이름>` 하나로 쓴다.

```
# <이름>  <hex 경로>       ~ 와 $HOME 을 쓸 수 있다
mtm  $HOME/SynologyDrive/Repository/TWR_MTM/SDK/Firmware/DW3_QM33_SDK_1.1.1/BuildOutput/CLI/FreeRTOS/DWM3001CDK/Debug/DWM3001CDK-CLI-FreeRTOS.hex
otm  $HOME/SynologyDrive/Repository/UWB_FMW/BuildOutput/CLI/FreeRTOS/DWM3001CDK/Debug/DWM3001CDK-CLI-FreeRTOS.hex
```

**새 펌웨어를 추가하려면 이 파일에 한 줄만 더 적으면 된다.** 셸 함수는 건드릴 필요 없다.

```bash
uwb-flash-list                # 뭐가 등록됐는지 + 파일이 실제로 있는지
uwb-flash otm                 # OTM을 연결된 전 보드에
uwb-flash mtm 760215995       # MTM을 SN 760215995 한 대에만
uwb-flash ~/build/test.hex    # 등록 안 한 hex는 경로를 그대로
```

이름이 `firmware.conf`에 없으면 **인자를 경로로 간주**하므로, 일회성 테스트 hex는 등록 없이 바로 쓸 수 있다.

```
$ uwb-flash-list
config: .../tools/firmware.conf
  mtm  /home/incsl-yb/SynologyDrive/.../DWM3001CDK-CLI-FreeRTOS.hex
  otm  /home/incsl-yb/SynologyDrive/.../DWM3001CDK-CLI-FreeRTOS.hex
```

빌드하지 않은 펌웨어는 `[!] 파일 없음`으로 표시된다.

### 설정 변경

| 변수 | 기본값 | 용도 |
|---|---|---|
| `UWB_FIRMWARE_CONF` | `tools/firmware.conf` | 다른 목록 파일 쓰기 |
| `JLINK_DEVICE` | `nrf52833_xxaa` | 다른 칩 |
| `JLINK_SPEED` | `4000` | SWD 속도 (kHz) |

`~/.bashrc`의 source 줄 **앞**에 `export` 한다.

### 동작

`_flash_hex`가 임시 JLink 스크립트를 만들어 실행한다. 굽고 나서 리셋(`r`) 후 실행(`g`)까지 하므로 **굽자마자 보드가 돌기 시작한다.**

```
si 1              SWD 인터페이스
speed 4000        JLINK_SPEED
device nrf52833   JLINK_DEVICE
loadfile <hex>
r                 리셋
g                 실행
```

hex 파일이 없으면 JLinkExe를 부르지 않고 바로 실패한다.

```bash
$ uwb-flash /tmp/없는파일.hex
[!] hex 없음: /tmp/없는파일.hex
```

마지막에 `완료: 8/8` 처럼 성공한 보드 수를 알려주고, 하나라도 실패하면 종료 코드가 0이 아니다. 보드가 하나도 안 물려 있으면 `[!] 연결된 J-Link가 없다`.

---

## 3. `uwb.sh` / `uwb_ctl.py` — 앵커·태그 일괄 제어

`uwb_ctl.py`가 본체이고 `uwb.sh`는 짧은 이름을 붙인 것이다. 둘 중 아무거나 써도 된다.

| 셸 함수 | 원래 명령 | 하는 일 |
|---|---|---|
| `uwb-detect-tag` | `uwb_ctl.py detect-tag` | 태그의 Nordic 일련번호 알아내기 |
| `uwb-list` | `uwb_ctl.py list` | 보드 목록과 각 앵커에 배정될 주소 |
| `uwb-anchors [N]` | `uwb_ctl.py anchors N` | 앵커 N대를 `ADDR=1..N`으로 시작 |
| `uwb-tag [N]` | `uwb_ctl.py tag N` | 태그를 UART로 전환하고 `INITF` 시작 |
| `uwb-up [N]` | (둘을 순서대로) | **앵커 먼저, 태그 나중** |
| `uwb-status` | `uwb_ctl.py status` | 각 보드의 앱 상태와 `TXSTAT` |
| `uwb-stop` | `uwb_ctl.py stop` | 전부 정지 |
| `uwb-log <파일> [초]` | `uwb_ctl.py log ...` | 태그 UART 출력을 파일로 수집 |

### 태그를 먼저 지정해야 한다

버스에 꽂힌 보드 중 **어느 것이 태그인지** 알려줘야 나머지를 앵커로 취급한다. 태그는 **Nordic USB 일련번호**로 지정한다.

```bash
uwb-detect-tag        # J-Link가 물린 보드의 FICR을 SWD로 읽어 일련번호를 알려준다
```

```
/dev/ttyACM3 (J-Link 760215995)  ->  UWB_TAG_SERIAL=D8EC074E4BA0
```

이 값을 [`tools/uwb.sh`](../tools/uwb.sh)의 `UWB_TAG_SERIAL` 기본값으로 넣어두거나, 그때그때 환경변수로 준다.

```bash
export UWB_TAG_SERIAL=D8EC074E4BA0
```

J-Link 케이블만 꽂힌 구성에서는 Nordic 일련번호가 버스에 없으므로 **태그의 J-Link 일련번호**(`uwb-ports`의 SN, 앞의 0은 있어도 없어도 됨)를 대신 준다. 리스너(LISTENF) 보드가 함께 꽂혀 있으면 앵커로 세어지지 않도록 `UWB_LISTENER_SERIAL`에 그 J-Link 일련번호를 준다. 둘 다 [`tools/uwb.sh`](../tools/uwb.sh)에 기본값이 있다.

```bash
export UWB_TAG_SERIAL=760216345          # 태그 J-Link SN (태그가 현장에 있어 버스에 없으면 그대로 둬도 된다)
export UWB_LISTENER_SERIAL=000760215995  # 리스너 J-Link SN
```

**앵커 주소는 `/dev/ttyACM` 번호 오름차순으로 자동 배정된다.** (가장 낮은 ACM 번호 = `ADDR=1`, 그다음 `ADDR=2` …) `uwb-list`로 미리 확인할 수 있다.

> ⚠️ `/dev/ttyACM*` 번호는 뽑았다 꽂으면 밀리므로, 보드 구성이 바뀌면 주소도 바뀔 수 있다. 꽂힌 세트가 그대로인 동안에만 주소가 유지된다.

### 기동

```bash
uwb-list          # 배정 확인
uwb-up 8          # 앵커 8대 → 1초 대기 → 태그 INITF
uwb-status        # 잘 돌고 있는지
```

**순서가 중요하다.** 앵커가 먼저 듣고 있어야 태그가 세션을 연다. `uwb-up`이 이 순서를 지켜준다.

옵션:

```bash
uwb-anchors 8 --session 20     # 세션 ID (기본 20)
uwb-anchors 8 --peer 0         # 컨트롤러 주소 (기본 0)
uwb-anchors 8 --save           # 전원 인가 시 자동 시작하도록 저장
uwb-tag 8 --save
```

`--save`는 `SETAPP` + `SAVE`까지 해서 **다음 부팅에 자동으로 시작**하게 만든다. 앵커를 매번 세팅하기 번거로울 때 쓴다.

### 로그 수집

```bash
uwb-log out.log 30      # 30초
uwb-log out.log         # Ctrl-C 까지
```

태그의 **SEGGER 포트**에서 460800으로 읽어 원문 그대로 저장한다. 끝나면 바이트 수와 처리율을 알려준다. `uwb_driver` 노드를 돌리기 전에 펌웨어 출력 형식을 확인할 때 쓴다.

> 포트는 한 번에 하나만 열 수 있다. `uwb-log`와 `uwb_serial_node.py`를 **동시에 돌리면 안 된다.**

### 왜 명령을 천천히 보내나

`uwb_ctl.py`는 문자 하나마다 0.5 ms를 쉰다(`CHAR_DELAY`). 펌웨어 CLI 수신부가 **문자당 1바이트 DMA를 새로 거는 구조**라, 한 번에 몰아 쓰면 글자가 씹힌다. 실측으로 44글자 명령이 깨졌고 0.2 ms면 깨끗했다. 직접 시리얼로 명령을 보낼 때도 같은 주의가 필요하다.

---

## 4. `uwb_duty.py` — UART 점유율 측정

### 뭘 재는가

**baud를 올려도 처리량은 안 늘어난다.** 한 라운드에 몇 바이트를 뱉을지는 애플리케이션이 정하므로 115200이든 460800이든 바이트 수는 같다. 달라지는 건 **그 바이트를 실어 나르는 동안 선로가 점유되는 시간**, 즉 여유(slack)다. 이 도구는 그 여유를 두 가지로 잰다.

| 지표 | 계산 방식 | 신뢰도 |
|---|---|---|
| **Wire occupancy** | `바이트 × 10비트 ÷ baud` — 계산값 | **이걸 믿는다.** 호스트 사정에 영향받지 않음 |
| **Arrival gaps** | 호스트에서 관측한 도착 간격 | 참고용. J-Link OB가 USB 패킷으로 뭉쳐 보내 뭉개진다 |

`10비트`는 start + 8 data + stop 이다.

### 사용법

```bash
# 이미 돌고 있는 스트림을 20초간 측정
python3 tools/uwb_duty.py 460800 -s 20

# 앵커 8대 대상으로 INITF를 먼저 시작한 뒤 측정
python3 tools/uwb_duty.py 115200 -s 20 --start 8
python3 tools/uwb_duty.py 460800 -s 20 --start 8

# 포트를 직접 지정 (SEGGER 노드가 여러 개일 때)
python3 tools/uwb_duty.py 460800 --dev /dev/ttyACM3
```

| 인자 | 설명 |
|---|---|
| `baud` (필수) | **보드에 설정된 값과 반드시 일치해야 한다.** `UARTBAUD`로 확인 |
| `--dev` | SEGGER 포트. 하나뿐이면 자동 탐지 |
| `-s`, `--seconds` | 측정 시간 (기본 20) |
| `--start N` | 측정 전에 앵커 N대 대상으로 세션을 시작 |
| `--block-ms` | 한 라운드로 볼 시간 간격 (기본 200 ms) |

첫 인자의 baud가 보드와 다르면 글자가 깨져 측정이 무의미해진다. 확신이 없으면 `UARTBAUD` 명령으로 읽거나 SWD로 `0x40002524`를 본다.

---

## 5. 전형적인 작업 흐름

```bash
# 1) 펌웨어 굽기 — 전 보드에 같은 펌웨어
uwb-ports                   # 몇 대 물렸는지 확인
uwb-flash-list              # 어떤 펌웨어를 쓸 수 있는지
uwb-flash otm               # 전부 굽기 (굽고 바로 실행됨)

# 2) 태그 식별
uwb-detect-tag
export UWB_TAG_SERIAL=D8EC074E4BA0

# 3) 배정 확인 후 기동
uwb-list
uwb-up 8
uwb-status

# 4) 원문 확인 (선택)
uwb-log /tmp/raw.log 10
head -20 /tmp/raw.log

# 5) ROS 노드 실행 — 태그의 SEGGER 포트를 지정
ros2 run uwb_driver uwb_serial_node.py --ros-args \
  -p port:=/dev/ttyACM3 -p baud:=460800

# 6) 정리
uwb-stop
```

---

## 6. 문제 해결

| 증상 | 원인 / 대처 |
|---|---|
| `firmware 포트: 0개` | J-Link 케이블 미연결. 앵커는 없어도 되지만 **굽기와 태그 UART에는 필수** |
| `no board with serial ...` | `UWB_TAG_SERIAL`이 틀림(Nordic 일련번호, J-Link만 꽂힌 구성이면 태그의 J-Link SN). `uwb-detect-tag`/`uwb-ports`로 확인. 태그가 현장에 나가 있어 버스에 없으면 정상이다 |
| `no SEGGER node: plug the tag's J-Link cable` | 태그에 J-Link 케이블을 꽂아야 측정 데이터를 받는다 |
| `no clean response at 460800 baud after switching` | 보드의 UART baud가 460800이 아님. `UARTBAUD` 확인 |
| `asked for 8 anchors, found 3` | 꽂힌 보드가 부족하거나 태그·리스너가 앵커로 잘못 세어짐(`UWB_TAG_SERIAL`/`UWB_LISTENER_SERIAL` 확인). `found 0`이면 대개 Nordic 포트도 J-Link 포트도 안 잡힌 것 |
| 글자가 깨져 보임 | baud 불일치가 대부분. 케이블/허브 품질도 확인 |
| 아무것도 안 나옴 | 포트가 틀렸거나(번호가 밀렸을 수 있음), 태그가 `INITF`를 안 받았거나, 다른 프로그램이 포트를 점유 중 |
| 포트를 못 염 (`Permission denied`) | `sudo usermod -aG dialout $USER` 후 재로그인 |
| `ModuleNotFoundError: rclpy._rclpy_pybind11` | conda 활성 상태. `conda deactivate` 후 `which python3`가 `/usr/bin/python3`인지 확인 |

baud 관련 배경은 [`docs/issues/baudrate_issue.md`](issues/baudrate_issue.md) 참고.
