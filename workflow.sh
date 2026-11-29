#!/usr/bin/env bash
# Start everything: dashboard (background) + a split Terminator window with all live views.
#   ./workflow.sh            open the split terminal
#   ./workflow.sh --no-term  only start the dashboard
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$DIR"; mkdir -p state
chmod +x bin/* terminal/pane.sh 2>/dev/null || true

if ! python3 -c 'import socket,sys; s=socket.socket(); sys.exit(s.connect_ex(("127.0.0.1",8765)))' 2>/dev/null; then
  nohup python3 dashboard/server.py > state/dashboard.log 2>&1 &
  echo "dashboard started → http://localhost:8765"
else
  echo "dashboard already running → http://localhost:8765"
fi
[ "$1" = "--no-term" ] && exit 0

P="$DIR/terminal/pane.sh"
if command -v terminator >/dev/null; then
  cat > state/terminator.conf <<CONF
[global_config]
  title_hide_sizetext = True
[keybindings]
[profiles]
  [[default]]
    scrollback_lines = 10000
    use_system_font = True
[layouts]
  [[workflow]]
    [[[window0]]]
      type = Window
      parent = ""
      size = 1700, 980
      title = WORKFLOW
    [[[root]]]
      type = HPaned
      parent = window0
      ratio = 0.52
    [[[main]]]
      type = Terminal
      parent = root
      order = 0
      profile = default
      title = MAIN CLAUDE
      command = $P main
    [[[right]]]
      type = VPaned
      parent = root
      order = 1
      ratio = 0.42
    [[[board]]]
      type = Terminal
      parent = right
      order = 0
      profile = default
      title = AGENTS
      command = $P board
    [[[right2]]]
      type = VPaned
      parent = right
      order = 1
      ratio = 0.55
    [[[stream]]]
      type = Terminal
      parent = right2
      order = 0
      profile = default
      title = STREAM
      command = $P stream
    [[[bottom]]]
      type = HPaned
      parent = right2
      order = 1
      ratio = 0.5
    [[[status]]]
      type = Terminal
      parent = bottom
      order = 0
      profile = default
      title = STATUS
      command = $P status
    [[[shell]]]
      type = Terminal
      parent = bottom
      order = 1
      profile = default
      title = TELL
      command = $P shell
[plugins]
CONF
  terminator -g "$DIR/state/terminator.conf" -l workflow >/dev/null 2>&1 &
  echo "Terminator opened (layout: main | agents / stream / status + tell)"
else
  echo "Install terminator for the split view: sudo apt install terminator"
fi
