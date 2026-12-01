#!/usr/bin/env bash
set -uo pipefail

# --keep-port: 백엔드 8000 포트가 이미 사용 중이면 강제 종료하는 대신
# 비어있는 다음 포트로 대신 구동 (다른 세션이 의도적으로 띄워둔 백엔드를 보존)
KEEP_PORT=0
for _arg in "$@"; do
  case "$_arg" in
    --keep-port) KEEP_PORT=1 ;;
  esac
done
unset _arg

# 로그인 셸이 아닌 Git의 usr/bin/bash.exe로 직접 실행되면 /usr/bin이 PATH에 없어
# tr/sleep/seq와 npm 래퍼 스크립트(dirname/sed/uname)가 실패한다 — npm은 즉시 죽고
# 백엔드만 살아남아 "서버는 도는데 5173 연결 불가" 상태가 됨. Git Bash 기본 경로 보장.
for _BIN in /usr/bin /mingw64/bin; do
  case ":$PATH:" in
    *":$_BIN:"*) ;;
    *) [ -d "$_BIN" ] && PATH="$_BIN:$PATH" ;;
  esac
done
export PATH
unset _BIN

# Windows Git Bash: Node.js PATH 보장
for _NODE_DIR in \
  "/c/Program Files/nodejs" \
  "$APPDATA/nvm" \
  "$HOME/AppData/Roaming/nvm" \
  "$HOME/.volta/bin" \
  "$HOME/.fnm"; do
  if command -v npm &>/dev/null; then
    break
  elif [ -d "$_NODE_DIR" ]; then
    export PATH="$_NODE_DIR:$PATH"
  fi
done
unset _NODE_DIR

for _CMD in npm tr curl powershell.exe; do
  if ! command -v "$_CMD" &>/dev/null; then
    echo "오류: '$_CMD' 명령을 찾을 수 없습니다. Git Bash 터미널에서 실행하세요 (PATH: $PATH)."
    exit 1
  fi
done
unset _CMD

# 이전 세션이 비정상 종료(터미널 강제 종료 등)되면 uvicorn --reload / vite 프로세스가 orphan으로
# 남아 포트(및 DB 커넥션)를 계속 점유할 수 있음 — 재기동 전 포트 선점 프로세스 정리
port_owner_pids() {
  local port="$1"
  powershell.exe -NoProfile -Command \
    "(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue).OwningProcess" \
    2>/dev/null | tr -d '\r'
}

is_port_busy() {
  [ -n "$(port_owner_pids "$1")" ]
}

find_free_port() {
  local port="$1"
  while is_port_busy "$port"; do
    port=$((port + 1))
  done
  echo "$port"
}

stop_port_owners() {
  local pid
  for pid in $(port_owner_pids "$1"); do
    powershell.exe -NoProfile -Command "Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue" 2>/dev/null
  done
}

kill_port() {
  local port="$1"
  local label="$2"
  local pids
  pids=$(port_owner_pids "$port")
  if [ -n "$pids" ]; then
    echo "${port} 포트(${label})를 점유 중인 이전 프로세스 발견, 종료합니다: $pids"
    stop_port_owners "$port"
    sleep 1
  fi
}

BACKEND_PORT=8000
if [ "$KEEP_PORT" -eq 1 ]; then
  if is_port_busy "$BACKEND_PORT"; then
    BACKEND_PORT=$(find_free_port $((BACKEND_PORT + 1)))
    echo "8000 포트가 이미 사용 중 — 기존 프로세스를 유지하고 백엔드를 ${BACKEND_PORT} 포트로 대신 구동합니다."
  fi
else
  kill_port 8000 "백엔드"
fi
kill_port 5173 "프론트엔드"

# 의존성 동기화 — Dependabot 머지를 pull만 하고 재설치를 안 하면 설치본이 lock과 어긋난 채
# 서버가 돈다(실제로 vite·플러그인 19개가 어긋난 상태에서 프론트가 죽은 적 있음).
if command -v uv &>/dev/null; then
  if ! (cd backend && uv sync --extra dev --locked -q); then
    echo "오류: backend 의존성 동기화(uv sync) 실패. 위 메시지를 확인하세요."
    exit 1
  fi
else
  echo "경고: uv가 PATH에 없어 backend 의존성 동기화를 건너뜁니다."
fi
if ! (cd frontend && npm ls --depth=0 >/dev/null 2>&1); then
  echo "frontend/node_modules가 package-lock.json과 다릅니다 — npm ci로 다시 설치합니다."
  if ! (cd frontend && npm ci --no-audit --no-fund); then
    echo "오류: npm ci 실패. 위 메시지를 확인하세요."
    exit 1
  fi
fi

if [ ! -f "backend/.venv/Scripts/uvicorn" ]; then
  echo "오류: backend/.venv가 없습니다. 먼저 'make install-backend'를 실행하세요."
  exit 1
fi

# 서버 출력은 화면과 함께 .dev-logs/*.log에도 남긴다 — 서버가 죽은 뒤에도 원인을 볼 수 있게.
LOG_DIR=".dev-logs"
mkdir -p "$LOG_DIR"
STOP_FILE="$LOG_DIR/.stopping"
rm -f "$STOP_FILE"

RESTART_WINDOW=60   # 이 시간(초) 안에 죽는 것이 연속되면 "빠른 실패"로 센다
RESTART_LIMIT=5     # 빠른 실패가 이만큼 연속되면 재시작을 포기한다

# run_supervised <label> <logfile> <workdir> <cmd...>
# 서버가 죽으면 다시 띄운다. 설치 깨짐·문법 오류처럼 재시작해도 곧바로 죽는 경우만 포기하고 종료.
run_supervised() {
  local label="$1" log="$2" dir="$3"
  shift 3
  local fails=0 started code

  # vite는 stdin이 끝나면(end) 스스로 종료한다. 백그라운드 작업의 stdin은 /dev/null이라
  # 무언가가 stdin을 읽는 순간 바로 끝나므로, 끝나지 않는 stdin을 물려 둔다.
  exec 3< <(exec tail -f /dev/null)
  local keep_stdin_pid=$!

  while :; do
    started=$(date +%s)
    echo "=== $(date '+%F %T') ${label} 시작 ===" >>"$log"
    (cd "$dir" && "$@" <&3) 2>&1 | tee -a "$log"
    code=${PIPESTATUS[0]}
    [ -e "$STOP_FILE" ] && break
    echo "=== $(date '+%F %T') ${label} 종료 (code=${code}) ===" >>"$log"

    if [ $(($(date +%s) - started)) -lt "$RESTART_WINDOW" ]; then
      fails=$((fails + 1))
    else
      fails=1
    fi
    if [ "$fails" -ge "$RESTART_LIMIT" ]; then
      echo "오류: ${label}가 ${RESTART_WINDOW}초 안에 ${fails}번 연속 종료돼 재시작을 포기합니다. 로그: ${log}"
      kill "$keep_stdin_pid" 2>/dev/null
      exit 1
    fi
    echo "${label}가 종료됐습니다(code=${code}) — 2초 후 다시 시작합니다. 로그: ${log}"
    sleep 2
    [ -e "$STOP_FILE" ] && break
  done
  kill "$keep_stdin_pid" 2>/dev/null
}

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
  touch "$STOP_FILE"
  echo ""
  echo "서버 종료 중..."
  local pid winpid
  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    [ -n "$pid" ] || continue
    # supervisor를 강제 종료하면 stdin 유지용 tail이 고아로 남으므로 먼저 정리
    kill $(ps -ef | awk -v p="$pid" '$3 == p && /tail -f \/dev\/null/ {print $2}') 2>/dev/null || true
    # $!는 MSYS PID라 Windows 프로세스 트리(npm → cmd → node 등)까지 정리하려면 winpid로 taskkill
    winpid=$(cat "/proc/$pid/winpid" 2>/dev/null || true)
    if [ -n "$winpid" ]; then
      taskkill //PID "$winpid" //F //T >/dev/null 2>&1 || true
    fi
    kill "$pid" 2>/dev/null || true
  done
  # MSYS exec로 Windows 부모-자식 관계가 끊긴 프로세스가 남을 수 있어 포트 기준으로 한 번 더 정리
  stop_port_owners "$BACKEND_PORT"
  stop_port_owners 5173
  rm -f "$STOP_FILE"
}

trap cleanup EXIT
trap 'exit 130' INT TERM

run_supervised "백엔드" "$LOG_DIR/backend.log" backend \
  .venv/Scripts/uvicorn app.main:app --reload --port "$BACKEND_PORT" &
BACKEND_PID=$!

echo "백엔드 시작 대기 중... (포트 ${BACKEND_PORT})"
for i in $(seq 1 20); do
  if curl -s "http://127.0.0.1:${BACKEND_PORT}/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

export VITE_DEV_BACKEND_PORT="$BACKEND_PORT"
run_supervised "프론트엔드" "$LOG_DIR/frontend.log" frontend npm run dev &
FRONTEND_PID=$!

echo "프론트엔드 시작 대기 중... (포트 5173)"
FRONTEND_UP=0
for i in $(seq 1 40); do
  if ! kill -0 "$FRONTEND_PID" 2>/dev/null; then
    echo "오류: 프론트엔드(npm run dev)가 시작 직후 반복 종료됐습니다. 로그: $LOG_DIR/frontend.log"
    exit 1
  fi
  if curl -s -o /dev/null "http://localhost:5173/" 2>/dev/null; then
    FRONTEND_UP=1
    break
  fi
  sleep 0.5
done
if [ "$FRONTEND_UP" -eq 0 ]; then
  echo "경고: 20초 내에 프론트엔드(5173) 응답이 없습니다. 계속 대기합니다."
fi

echo "백엔드:    http://localhost:${BACKEND_PORT}"
echo "프론트엔드: http://localhost:5173"
echo "서버가 죽으면 자동으로 다시 띄웁니다(출력은 $LOG_DIR/*.log). Ctrl+C로 두 서버 모두 종료됩니다."

# 각 서버는 죽어도 run_supervised가 다시 띄운다. 여기까지 오는 건 한쪽이 재시작을 포기했을 때뿐 —
# 반쪽만 살아 있는 상태로 두지 않고 나머지도 정리하고 끝냄.
wait -n "$BACKEND_PID" "$FRONTEND_PID"
if ! kill -0 "$FRONTEND_PID" 2>/dev/null; then
  echo "프론트엔드가 재시작을 포기해 백엔드도 함께 종료합니다. 로그: $LOG_DIR/frontend.log"
else
  echo "백엔드가 재시작을 포기해 프론트엔드도 함께 종료합니다. 로그: $LOG_DIR/backend.log"
fi
exit 1
