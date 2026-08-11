# J-Link firmware flashing helpers. Source this from ~/.bashrc:
#
#   source /home/incsl-yb/ros2_humble/src/fire_dept/uwb/uwb_driver/tools/flash.sh
#
# Then:
#   uwb-ports                   Nordic / J-Link 포트를 한 번에 (개수 포함)
#   uwb-ports -p                + SWD로 같은 보드끼리 짝지어 표시
#   jlink-serials               J-Link SN만 출력 (스크립트용)
#   uwb-flash-list              firmware.conf 에 등록된 펌웨어 목록
#   uwb-flash <이름|hex>        연결된 모든 보드에 굽기
#   uwb-flash <이름|hex> <SN>   특정 보드 한 대에만 굽기
#
# 펌웨어 경로는 tools/firmware.conf 에 <이름> <hex 경로> 로 등록한다.
# 등록하지 않은 hex는 이름 대신 경로를 그대로 넘기면 된다.

UWB_FIRMWARE_CONF="${UWB_FIRMWARE_CONF:-$(dirname "${BASH_SOURCE[0]}")/firmware.conf}"

JLINK_DEVICE="${JLINK_DEVICE:-nrf52833_xxaa}"
JLINK_SPEED="${JLINK_SPEED:-4000}"

# ---------- 포트 확인 ----------

# 업로드 루프용 — SN만 한 줄씩. 보드가 없으면 아무것도 출력하지 않는다.
jlink-serials() {
    for l in /dev/serial/by-id/*SEGGER*; do
        [ -e "$l" ] || continue
        basename "$l" | sed -E 's/.*J-Link_0*([0-9]+)-if00/\1/'
    done
}

# J-Link SN -> 같은 보드의 Nordic USB 일련번호.
#
# app_usbd_serial_num_generate() 가 FICR.DEVICEADDR 로 USB 일련번호를 만든다.
# 그래서 SWD 로 그 값을 읽으면 어느 Nordic 포트가 이 J-Link 와 같은 보드인지
# 알 수 있다. 읽는 동안 타깃이 잠깐 멈췄다가 다시 실행된다.
_jlink_nordic_serial() {  # 내부: <SN>
    local sn="$1" script out w1 w2 lo hi
    script="$(mktemp /tmp/uwb_ficr.XXXXXX.jlink)"
    printf 'si 1\nspeed %s\ndevice %s\nmem32 0x100000A4 2\ng\nexit\n' \
        "$JLINK_SPEED" "$JLINK_DEVICE" > "$script"
    out=$(JLinkExe -ExitOnError 1 -NoGui 1 -SelectEmuBySN "$sn" \
              -CommanderScript "$script" 2>/dev/null)
    rm -f "$script"
    read -r w1 w2 <<< "$(printf '%s' "$out" \
        | sed -nE 's/.*100000A4 = ([0-9A-F]{8}) ([0-9A-F]{8}).*/\1 \2/p' | head -1)"
    [ -n "$w2" ] || return 1
    lo=$((16#$w1))
    hi=$(((16#$w2 & 0xFFFF) | 0xC000))
    printf '%04X%08X\n' "$hi" "$lo"
}

uwb-ports() {  # 사용법: uwb-ports [-p]
    local pair=0
    case "${1:-}" in
        -p|--pair) pair=1 ;;
        '') ;;
        *) echo "usage: uwb-ports [-p]    (-p: SWD로 같은 보드인지 확인)"; return 1 ;;
    esac

    local l d s nser
    local -A nd_dev=() jl_dev=()    # Nordic 일련번호 -> 포트 / J-Link SN -> 포트
    local -A mate=() mate_sn=()     # Nordic 일련번호 -> SN / SN -> Nordic 일련번호

    for l in /dev/serial/by-id/*Nordic*; do
        [ -e "$l" ] || continue
        d=$(readlink -f "$l")
        s=$(basename "$l" | grep -oE 'Product_[A-F0-9]+' | cut -d_ -f2)
        nd_dev["$s"]="$d"
    done
    for l in /dev/serial/by-id/*SEGGER*; do
        [ -e "$l" ] || continue
        s=$(basename "$l" | sed -E 's/.*J-Link_0*([0-9]+)-if00/\1/')
        jl_dev["$s"]=$(readlink -f "$l")
    done

    if [ "$pair" = 1 ] && [ "${#jl_dev[@]}" -gt 0 ]; then
        echo "SWD로 확인 중... (J-Link ${#jl_dev[@]}개, 타깃이 잠깐 멈춘다)" >&2
        for s in "${!jl_dev[@]}"; do
            nser=$(_jlink_nordic_serial "$s") || continue
            [ -n "${nd_dev[$nser]}" ] || continue
            mate["$nser"]="$s"
            mate_sn["$s"]="$nser"
        done
    fi

    local paired=0
    echo "J-Link (펌웨어 / 태그 UART)"
    if [ "${#jl_dev[@]}" -eq 0 ]; then
        echo "  (없음)"
    else
        for s in $(printf '%s\n' "${!jl_dev[@]}" | sort); do
            nser="${mate_sn[$s]}"
            if [ -n "$nser" ]; then
                echo "  ${jl_dev[$s]}  SN $s  ==  ${nd_dev[$nser]} ($nser)"
                paired=$((paired + 1))
            else
                echo "  ${jl_dev[$s]}  SN $s"
            fi
        done
    fi

    echo
    echo "Nordic (CDC 콘솔)"
    if [ "${#nd_dev[@]}" -eq 0 ]; then
        echo "  (없음)"
    else
        for s in "${!nd_dev[@]}"; do
            if [ -n "${mate[$s]}" ]; then
                echo "  ${nd_dev[$s]}  $s  ==  J-Link ${mate[$s]}"
            else
                echo "  ${nd_dev[$s]}  $s"
            fi
        done | sort -V
    fi

    echo
    if [ "$pair" = 1 ]; then
        echo "J-Link ${#jl_dev[@]}개, Nordic ${#nd_dev[@]}개, 같은 보드로 확인된 짝 ${paired}쌍"
    else
        echo "J-Link ${#jl_dev[@]}개, Nordic ${#nd_dev[@]}개   (-p 를 붙이면 같은 보드끼리 짝지어 준다)"
    fi
}

# ---------- 펌웨어 목록 ----------

# 이름 -> hex 경로. 이름이 없으면 인자를 경로로 그대로 쓴다.
_fw_path() {
    local want="$1" name path
    if [ -f "$UWB_FIRMWARE_CONF" ]; then
        while read -r name path; do
            case "$name" in ''|\#*) continue ;; esac
            [ "$name" = "$want" ] || continue
            path="${path/#\~/$HOME}"
            echo "${path//\$HOME/$HOME}"
            return 0
        done < "$UWB_FIRMWARE_CONF"
    fi
    echo "$want"     # 등록되지 않은 이름 -> 경로로 취급
}

uwb-flash-list() {
    local name path
    [ -f "$UWB_FIRMWARE_CONF" ] || { echo "[!] config 없음: $UWB_FIRMWARE_CONF"; return 1; }
    echo "config: $UWB_FIRMWARE_CONF"
    while read -r name path; do
        case "$name" in ''|\#*) continue ;; esac
        path="${path/#\~/$HOME}"
        path="${path//\$HOME/$HOME}"
        [ -f "$path" ] && echo "  $name  $path" || echo "  $name  $path   [!] 파일 없음"
    done < "$UWB_FIRMWARE_CONF"
}

# ---------- 굽기 ----------

_flash_one() {  # 내부: <SN> <hexpath>
    local sn="$1" hex="$2" tmp rc
    tmp="$(mktemp /tmp/jlink.XXXXXX.jlink)"
    printf 'si 1\nspeed %s\ndevice %s\nloadfile %s\nr\ng\nexit\n' \
        "$JLINK_SPEED" "$JLINK_DEVICE" "$hex" > "$tmp"
    JLinkExe -SelectEmuBySN "$sn" -Device "$JLINK_DEVICE" -If SWD \
        -Speed "$JLINK_SPEED" -AutoConnect 1 -ExitOnError 1 -CommandFile "$tmp"
    rc=$?
    rm -f "$tmp"
    return $rc
}

uwb-flash() {  # 사용법: uwb-flash <이름|hex> [JLINK_SN]
    local want="$1" sn="$2" hex sns c=0 n=0

    if [ -z "$want" ]; then
        echo "usage: uwb-flash <이름|hex경로> [JLINK_SN]"
        uwb-flash-list
        return 1
    fi

    hex="$(_fw_path "$want")"
    [ -f "$hex" ] || { echo "[!] hex 없음: $hex"; return 1; }
    echo "hex: $hex"

    if [ -n "$sn" ]; then
        sns="$sn"
    else
        sns=$(jlink-serials)
        [ -n "$sns" ] || { echo "[!] 연결된 J-Link가 없다"; return 1; }
    fi

    for sn in $sns; do
        n=$((n + 1))
        echo "== flash $sn =="
        _flash_one "$sn" "$hex" && c=$((c + 1))
    done
    echo "완료: ${c}/${n}"
    [ "$c" -eq "$n" ]
}
