#!/usr/bin/env bash
# One Terminator pane. Usage: pane.sh main|board|stream|status|shell
DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
cd "$DIR" || exit 1
export PATH="$DIR/bin:$PATH"
case "$1" in
  main)
    # give Claude access to every repo listed in intake/resources.md
    mapfile -t ADD < <(python3 -c 'import sys; sys.path.insert(0, "scripts"); import tool_setup as t
for p in t.repo_paths(): print("--add-dir"); print(p)')
    echo "MAIN CLAUDE: type /run-goal here. You approve, log in and answer gates here."
    echo "To steer an agent, type in this window:  [to developer] use int8 calibration"
    claude "${ADD[@]}" ;;
  board)  python3 scripts/watch.py board ;;
  stream) python3 scripts/watch.py stream ;;
  status) python3 scripts/watch.py status ;;
  shell)
    echo 'Steer an agent: type in the MAIN Claude pane:   [to developer] use int8 calibration'
    echo 'Watch one agent here:   watch agent developer'
    echo 'Watchdog:               python3 scripts/watchdog.py status | resume'
    echo 'Agent map + editor:     http://localhost:8765' ;;
esac
exec bash
