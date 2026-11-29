#!/usr/bin/env bash
# One Terminator pane for a workflow project. Usage: WF_PROJECT=<folder> pane.sh main|board|stream|status|shell
ENGINE="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
WF="$ENGINE/bin/wf"
cd "${WF_PROJECT:?WF_PROJECT not set}" || exit 1
export WF_PROJECT
case "$1" in
  main)
    # extra repos listed in .workflow/intake/resources.md (outside this folder) get --add-dir
    mapfile -t ADD < <(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import tool_setup as t, common
for p in t.repo_paths():
    if p != common.PROJECT and common.PROJECT not in p.parents: print("--add-dir"); print(p)' "$ENGINE/scripts")
    echo "MAIN CLAUDE · $(basename "$WF_PROJECT")"
    echo "  /workflow:intake   then   /workflow:run-goal      (you approve, log in and answer gates here)"
    echo "  steer an agent:  [to developer] use int8 calibration"
    claude "${ADD[@]}" ;;
  board)  "$WF" watch board ;;
  stream) "$WF" watch stream ;;
  status) "$WF" watch status ;;
  shell)
    echo "Project: $WF_PROJECT"
    echo 'Steer an agent: type in the MAIN Claude pane:   [to developer] use int8 calibration'
    echo 'Watch one agent:  wf watch agent developer      Agents in use:  wf agents'
    echo 'Watchdog:         wf watchdog status | resume   Tokens:         wf tokens'
    echo 'Dashboards:       wf list   (hub: http://localhost:8760)' ;;
esac
exec bash
