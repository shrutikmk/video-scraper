#!/usr/bin/env bash
# Start or stop the Video Segmenter local stack from one shell.
#
# Usage:
#   ./scripts/video-scraper-local-stack.sh start    # background; wait for health
#   ./scripts/video-scraper-local-stack.sh stop
#   ./scripts/video-scraper-local-stack.sh restart  # stop then start
#   ./scripts/video-scraper-local-stack.sh status
#   ./scripts/video-scraper-local-stack.sh logs     # tail -f (Ctrl+C stops tail only)
#   ./scripts/video-scraper-local-stack.sh run      # start + foreground log tail; Ctrl+C stops stack
#
# Env:
#   VIDEO_SCRAPER_PORT / PORT     — default 8765
#   VIDEO_SCRAPER_VENV / LOCAL_STACK_VENV — venv to activate (default: $ROOT/.venv)
#   VIDEO_SCRAPER_WAIT_SEC        — health wait timeout (default 30)
#   YOUTUBE_COOKIES_FILE          — optional Netscape cookies path
#   WHISPER_MODEL                 — Whisper model name (default small)
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATEDIR="$ROOT/scripts/.video-scraper-stack"
PIDFILE="$STATEDIR/pids"
LOGDIR="$STATEDIR/logs"
NAME="web"
PORT="${VIDEO_SCRAPER_PORT:-${PORT:-8765}}"
WAIT_SEC="${VIDEO_SCRAPER_WAIT_SEC:-30}"

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export HF_HOME="${HF_HOME:-$HOME/models/.hf-cache}"

ensure_stack_venv() {
  local venv="${VIDEO_SCRAPER_VENV:-${LOCAL_STACK_VENV:-$ROOT/.venv}}"
  local want activate have
  want="$(cd "$venv" 2>/dev/null && pwd)" || {
    echo "error: venv not found: $venv" >&2
    echo "Create it with: python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt" >&2
    exit 1
  }
  activate="$want/bin/activate"
  [[ -f "$activate" ]] || {
    echo "error: missing $activate" >&2
    exit 1
  }
  if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    have="$(cd "$VIRTUAL_ENV" 2>/dev/null && pwd)" || have=""
    [[ "$have" == "$want" ]] && return 0
  fi
  echo "Activating venv: $want"
  # shellcheck disable=SC1090
  source "$activate"
}

ensure_dirs() {
  mkdir -p "$LOGDIR"
}

write_pid() {
  local name="$1" pid="$2"
  echo "$name $pid" >>"$PIDFILE"
}

clear_pidfile() {
  rm -f "$PIDFILE"
}

is_pid_running() {
  local pid="$1"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

port_pids() {
  local port="$1"
  lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null || true
}

free_port() {
  local port="$1" pid
  for pid in $(port_pids "$port"); do
    echo "Freeing port $port (pid $pid)"
    kill "$pid" 2>/dev/null || true
  done
  sleep 0.3
  for pid in $(port_pids "$port"); do
    kill -9 "$pid" 2>/dev/null || true
  done
}

stop_named() {
  local name="$1" pid="$2"
  if is_pid_running "$pid"; then
    echo "Stopping $name (pid $pid)"
    kill "$pid" 2>/dev/null || true
    for _ in 1 2 3 4 5; do
      is_pid_running "$pid" || break
      sleep 0.2
    done
    if is_pid_running "$pid"; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  else
    echo "$name not running (pid $pid)"
  fi
}

cmd_stop() {
  if [[ -f "$PIDFILE" ]]; then
    # Stop in reverse order (macOS-friendly: no mapfile/tac required).
    local lines=()
    while IFS= read -r line; do
      lines+=("$line")
    done <"$PIDFILE"
    local i
    for ((i = ${#lines[@]} - 1; i >= 0; i--)); do
      line="${lines[$i]}"
      [[ -z "${line// /}" ]] && continue
      # shellcheck disable=SC2086
      set -- $line
      stop_named "$1" "$2"
    done
  else
    echo "No pidfile at $PIDFILE"
  fi
  free_port "$PORT"
  clear_pidfile
  echo "Stopped."
}

wait_health() {
  local url="$1" label="$2" i
  echo -n "Waiting for $label"
  for ((i = 0; i < WAIT_SEC * 2; i++)); do
    if curl -sf "$url" >/dev/null 2>&1; then
      echo " ok"
      return 0
    fi
    echo -n "."
    sleep 0.5
  done
  echo
  echo "error: $label did not become healthy at $url" >&2
  echo "---- last 40 log lines ($LOGDIR/$NAME.log) ----" >&2
  tail -n 40 "$LOGDIR/$NAME.log" 2>/dev/null || true
  cmd_stop
  exit 1
}

prepare_env() {
  cd "$ROOT"
  ensure_stack_venv
  pip install -q -r requirements.txt

  if [[ -f "$ROOT/www.youtube.com_cookies.txt" && -z "${YOUTUBE_COOKIES_FILE:-}" ]]; then
    export YOUTUBE_COOKIES_FILE="$ROOT/www.youtube.com_cookies.txt"
  fi

  if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "warning: ffmpeg not found (brew install ffmpeg)" >&2
  fi
}

start_web() {
  local log="$LOGDIR/$NAME.log"
  : >"$log"
  nohup uvicorn app.main:app \
    --host 127.0.0.1 \
    --port "$PORT" \
    --timeout-graceful-shutdown 2 \
    >>"$log" 2>&1 &
  write_pid "$NAME" "$!"
  echo "Started $NAME (pid $!) → http://127.0.0.1:$PORT"
}

print_banner() {
  cat <<EOF

Video Segmenter is up.
  App:     http://127.0.0.1:$PORT
  Logs:    $LOGDIR
  Stop:    ./scripts/video-scraper-local-stack.sh stop
  Restart: ./scripts/video-scraper-local-stack.sh restart
  Logs:    ./scripts/video-scraper-local-stack.sh logs

EOF
}

cmd_start() {
  ensure_dirs
  prepare_env
  if [[ -f "$PIDFILE" ]]; then
    echo "Pidfile exists; running stop first…"
    cmd_stop
  fi
  free_port "$PORT"
  clear_pidfile
  ensure_dirs
  start_web
  wait_health "http://127.0.0.1:$PORT/" "web"
  print_banner
}

cmd_restart() {
  echo "Restart: full stop → start cycle"
  cmd_stop || true
  cmd_start
}

cmd_status() {
  if [[ ! -f "$PIDFILE" ]]; then
    echo "No pidfile (stack not started via this script)."
    local pids
    pids="$(port_pids "$PORT")"
    if [[ -n "$pids" ]]; then
      echo "Port $PORT is in use by pid(s): $pids"
    else
      echo "Port $PORT is free."
    fi
    return 0
  fi
  while read -r name pid; do
    [[ -z "${name:-}" ]] && continue
    if is_pid_running "$pid"; then
      echo "$name: running (pid $pid)"
    else
      echo "$name: not running (stale pid $pid)"
    fi
  done <"$PIDFILE"
}

cmd_logs() {
  ensure_dirs
  if ! ls "$LOGDIR"/*.log >/dev/null 2>&1; then
    echo "No logs yet under $LOGDIR"
    exit 1
  fi
  # shellcheck disable=SC2086
  tail -f "$LOGDIR"/*.log
}

cmd_run() {
  cmd_start
  echo "Tailing logs (Ctrl+C stops the stack)…"
  trap 'echo; cmd_stop' INT TERM
  cmd_logs
}

usage() {
  cat <<EOF
Usage: $0 {start|stop|restart|status|logs|run}
EOF
}

cmd="${1:-}"
case "$cmd" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  restart) cmd_restart ;;
  status) cmd_status ;;
  logs) cmd_logs ;;
  run) cmd_run ;;
  *) usage; exit 1 ;;
esac
