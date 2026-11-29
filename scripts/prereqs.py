#!/usr/bin/env python3
"""Prerequisite check for a run. Prints a compact checklist: REQUIRED items block the run,
OPTIONAL items only reduce what can be automated. Never prints secret values."""
import json
import re
import shutil
import sys

from common import ENGINE, INTAKE, PROJECT, WF_HOME, load_env as wf_env

ok, req_missing, opt_missing = [], [], []


def load_env(path):
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def main():
    # 1. tools
    for tool, required, hint in [
        ("git", True, "sudo apt install git"),
        ("python3", True, "sudo apt install python3"),
        ("gh", False, "https://cli.github.com (needed only to open PRs)"),
        ("docker", False, "https://docs.docker.com/engine/install/ (only if the goal builds containers)"),
    ]:
        if shutil.which(tool):
            ok.append(f"tool {tool}")
        else:
            (req_missing if required else opt_missing).append(f"tool {tool}: install → {hint}")

    # 2. repos + privacy from resources.md
    res = INTAKE / "resources.md"
    text = re.sub(r"<!--.*?-->", "", res.read_text(), flags=re.S) if res.exists() else ""
    repo_paths = re.findall(r"local_path:[ \t]*(\S+)", text)
    if not repo_paths:
        req_missing.append("no repo in intake/resources.md → fill local_path (run /intake)")
    for path in repo_paths:
        p = (PROJECT / path).resolve() if not path.startswith(("/", "~")) else __import__("pathlib").Path(path).expanduser()
        if not p.exists():
            req_missing.append(f"repo path {p} does not exist")
        elif not (p / ".git").exists():
            req_missing.append(f"repo {p} is not a git repo → run: git -C {p} init (or clone it)")
        else:
            ok.append(f"repo {p}")
    m = re.search(r"privacy:\s*(\w+)", text)
    privacy = m.group(1) if m else "internal"
    ok.append(f"privacy = {privacy}")

    # 3. free-LLM keys (optional)
    prov = json.loads((ENGINE / "mcp" / "free-llm-router" / "providers.json").read_text())
    env = wf_env()
    usable = []
    if privacy == "secret":
        ok.append("free LLMs disabled (privacy = secret)")
    else:
        for p in prov["providers"]:
            if not p.get("enabled", True) or privacy not in p["allowed_privacy"]:
                continue
            if env.get(p["key_env"]) and all(env.get(v) for v in p.get("extra_env", [])):
                usable.append(p["name"])
            else:
                need = " and ".join([p["key_env"]] + p.get("extra_env", []))
                opt_missing.append(f"free LLM {p['name']}: add {need} to {WF_HOME}/.env "
                                   f"(get a free key: {p['signup']})")
        if usable:
            ok.append("free LLMs ready: " + ", ".join(usable))

    # 4. plugins / MCP servers for the goal: see scripts/tool_setup.py (run-goal stage 1)

    print("PREREQS")
    for o in ok:
        print("  ok      ", o)
    for r in req_missing:
        print("  REQUIRED", r)
    for o in opt_missing:
        print("  optional", o)
    print("RESULT:", "BLOCKED (fix REQUIRED items)" if req_missing else "READY")
    return 1 if req_missing else 0


if __name__ == "__main__":
    sys.exit(main())
