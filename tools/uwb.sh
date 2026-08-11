# Shell front end for tools/uwb_ctl.py. Source this from ~/.bashrc:
#
#   source /home/incsl-yb/SynologyDrive/Repository/UWB_FMW/tools/uwb.sh
#
# Then:
#   uwb-list            보드 목록과 각 앵커에 배정될 주소
#   uwb-anchors 8       앵커 8대를 ADDR=1..8로 초기화하고 시작
#   uwb-tag 8           태그를 UART로 전환하고 앵커 8대 대상으로 INITF 시작
#   uwb-up 8            위 둘을 순서대로 (앵커 먼저, 태그 나중)
#   uwb-status          앱 상태와 TXSTAT
#   uwb-stop            전부 정지
#   uwb-log out.log 30  태그 UART에서 30초 수집 (0 이면 Ctrl-C 까지)

UWB_ROOT="${UWB_ROOT:-/home/incsl-yb/SynologyDrive/Repository/UWB_FMW}"

# Nordic USB serial of the tag. Find it with: uwb-detect-tag
export UWB_TAG_SERIAL="${UWB_TAG_SERIAL:-D8EC074E4BA0}"

_uwb() { python3 "$UWB_ROOT/tools/uwb_ctl.py" "$@"; }

uwb-detect-tag() { _uwb detect-tag; }
uwb-list()       { _uwb list; }
uwb-anchors()    { _uwb anchors "${1:-8}" "${@:2}"; }
uwb-tag()        { _uwb tag "${1:-8}" "${@:2}"; }
uwb-status()     { _uwb status; }
uwb-stop()       { _uwb stop; }
uwb-log()        { _uwb log "${1:?usage: uwb-log <file> [seconds]}" -s "${2:-0}"; }

# Anchors have to be listening before the controller opens the session.
uwb-up() {
    local n="${1:-8}"
    _uwb anchors "$n" "${@:2}" || return 1
    sleep 1
    _uwb tag "$n" "${@:2}"
}
