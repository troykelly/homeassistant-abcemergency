#!/usr/bin/env bash
# Development Home Assistant for the abcemergency custom integration.
#
#   .devcontainer/ha-dev.sh start   # fixture server + HA on :8123 (background)
#   .devcontainer/ha-dev.sh stop    # stop both (only PIDs this script started)
#   .devcontainer/ha-dev.sh status
#   .devcontainer/ha-dev.sh run     # HA in the foreground (debugging)
#   .devcontainer/ha-dev.sh link    # (re)point config/custom_components only
#   .devcontainer/ha-dev.sh deps    # install default_config requirements + go2rtc
#
# Environment:
#   ABC_DEV_DATA=synthetic|live   data source (default synthetic; live = real ABC API)
#   ABC_DEV_SOURCE=<checkout>     integration source tree (default: the checkout
#                                 containing this script). Pin a release with
#                                 `git worktree add ../abc-v0.4.6 v0.4.6` and
#                                 ABC_DEV_SOURCE=../abc-v0.4.6
#   ABC_DEV_CONFIG_DIR=<dir>      HA config dir (default /workspaces/homeassistant-abcemergency/config)
#   ABC_DEV_FIXTURE_PORT=8131     local synthetic API port
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HA_VENV="${HA_VENV:-/home/vscode/.local/ha-venv}"
PY="$HA_VENV/bin/python"
export ABC_DEV_DATA="${ABC_DEV_DATA:-synthetic}"
SOURCE="$(cd "${ABC_DEV_SOURCE:-$HERE/..}" && pwd)"
export ABC_DEV_CONFIG_DIR="${ABC_DEV_CONFIG_DIR:-/workspaces/homeassistant-abcemergency/config}"
export ABC_DEV_FIXTURE_PORT="${ABC_DEV_FIXTURE_PORT:-8131}"
export ABC_DEV_FIXTURE_URL="http://127.0.0.1:${ABC_DEV_FIXTURE_PORT}/emergency-web/api"
RUN_DIR="$ABC_DEV_CONFIG_DIR/.ha-dev"
GO2RTC_VERSION="1.9.14" # homeassistant.components.go2rtc.const.RECOMMENDED_VERSION

link() {
    mkdir -p "$ABC_DEV_CONFIG_DIR/custom_components"
    local target="$SOURCE/custom_components/abcemergency"
    [ -f "$target/manifest.json" ] || { echo "no integration at $target" >&2; exit 1; }
    ln -sfn "$target" "$ABC_DEV_CONFIG_DIR/custom_components/abcemergency"
    # Stale symlink from older setups (namespace package; not needed).
    if [ -L "$ABC_DEV_CONFIG_DIR/custom_components/__init__.py" ]; then
        rm -f "$ABC_DEV_CONFIG_DIR/custom_components/__init__.py"
    fi
    echo "integration: $target ($(git -C "$SOURCE" describe --tags --always --dirty 2>/dev/null || echo unknown))"
}

deps() {
    # Requirements of default_config and its dependency closure, constrained
    # to the installed Home Assistant's package_constraints.txt.
    local reqs
    reqs="$("$PY" - <<'EOF'
import json, pathlib, homeassistant
base = pathlib.Path(homeassistant.__file__).parent / "components"
seen, reqs, stack = set(), set(), ["default_config", "frontend", "recorder", "http"]
while stack:
    d = stack.pop()
    if d in seen or not (base / d / "manifest.json").exists():
        continue
    seen.add(d)
    m = json.loads((base / d / "manifest.json").read_text())
    reqs.update(m.get("requirements", []))
    stack += m.get("dependencies", []) + m.get("after_dependencies", [])
print("\n".join(sorted(reqs)))
EOF
)"
    local constraints
    constraints="$("$PY" -c 'import homeassistant,pathlib;print(pathlib.Path(homeassistant.__file__).parent/"package_constraints.txt")')"
    # shellcheck disable=SC2086
    uv pip install --python "$PY" -c "$constraints" $reqs
    if ! command -v go2rtc >/dev/null 2>&1; then
        local arch
        case "$(uname -m)" in x86_64) arch=amd64 ;; aarch64) arch=arm64 ;; *) arch="" ;; esac
        if [ -n "$arch" ]; then
            mkdir -p "$HOME/.local/bin"
            curl -fsSL -o "$HOME/.local/bin/go2rtc" \
                "https://github.com/AlexxIT/go2rtc/releases/download/v${GO2RTC_VERSION}/go2rtc_linux_${arch}"
            chmod 755 "$HOME/.local/bin/go2rtc"
        fi
    fi
}

pid_alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }

start_fixture() {
    [ "$ABC_DEV_DATA" = "synthetic" ] || return 0
    if pid_alive "$RUN_DIR/fixture.pid"; then return 0; fi
    nohup "$PY" "$HERE/fixture_server.py" >"$RUN_DIR/fixture.log" 2>&1 &
    echo $! >"$RUN_DIR/fixture.pid"
    for _ in $(seq 20); do
        curl -fsS -o /dev/null "$ABC_DEV_FIXTURE_URL/emergencySearch?state=nsw" && return 0
        sleep 0.25
    done
    echo "fixture server did not start; see $RUN_DIR/fixture.log" >&2; exit 1
}

case "${1:-start}" in
link) link ;;
deps) deps ;;
run)
    mkdir -p "$RUN_DIR"; link; start_fixture
    PATH="$HOME/.local/bin:$PATH" exec "$PY" "$HERE/ha_dev_launcher.py"
    ;;
start)
    mkdir -p "$RUN_DIR"; link
    if pid_alive "$RUN_DIR/ha.pid"; then echo "already running (pid $(cat "$RUN_DIR/ha.pid"))"; exit 0; fi
    start_fixture
    PATH="$HOME/.local/bin:$PATH" nohup "$PY" "$HERE/ha_dev_launcher.py" >"$RUN_DIR/ha.out" 2>&1 &
    echo $! >"$RUN_DIR/ha.pid"
    echo "HA pid $(cat "$RUN_DIR/ha.pid") data=$ABC_DEV_DATA; log: $ABC_DEV_CONFIG_DIR/home-assistant.log"
    ;;
stop)
    for p in ha fixture; do
        if pid_alive "$RUN_DIR/$p.pid"; then kill "$(cat "$RUN_DIR/$p.pid")"; fi
        rm -f "$RUN_DIR/$p.pid"
    done
    ;;
status)
    for p in ha fixture; do
        if pid_alive "$RUN_DIR/$p.pid"; then echo "$p: running pid $(cat "$RUN_DIR/$p.pid")"; else echo "$p: stopped"; fi
    done
    ;;
*) sed -n '2,20p' "$0"; exit 2 ;;
esac
