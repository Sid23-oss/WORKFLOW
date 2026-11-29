#!/usr/bin/env python3
"""Pick, install and remove Claude Code plugins / MCP servers for the current goal.

Only installs from the official marketplace (claude-plugins-official), at LOCAL scope
(this project, this user; nothing is committed). A human approves the list first:
the /run-goal skill shows `plan` output and asks before calling `install`.

  tool_setup.py plan                 suggest plugins for intake/goal.md + the repo (max 5)
  tool_setup.py install a b c        install the approved ones (local scope)
  tool_setup.py mcp <name> <https-url>   add one remote (HTTP) MCP server named in resources.md
  tool_setup.py verify               check that installed plugins' MCP servers are connected
  tool_setup.py status               what this workflow installed
  tool_setup.py remove               uninstall everything this workflow installed (retro stage)

New plugins / MCP servers load when Claude Code starts, so after `install` the user
restarts Claude (the run resumes from state/state.json).
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import user_profile
from common import INTAKE, ROOT, STATE_DIR, append_event, read_json, write_json

MARKET = "claude-plugins-official"
MARKET_FILE = Path.home() / ".claude/plugins/marketplaces" / MARKET / ".claude-plugin/marketplace.json"
PLAN = STATE_DIR / "tool_plan.json"
MAX_SUGGEST = 6

# need → (regex over goal/resources/profile text, repo file globs, plugin, why, requirement note)
SIGNALS = [
    (r"\bpython\b|pytest|django|fastapi|flask", ["*.py", "pyproject.toml"], "pyright-lsp",
     "Python repo: type errors and go-to-definition for agents", "binary: pyright-langserver (npm i -g pyright)"),
    (r"typescript|javascript|node\.?js|react|next\.?js", ["package.json", "tsconfig.json"], "typescript-lsp",
     "TS/JS repo: code intelligence", "binary: typescript-language-server (npm i -g typescript-language-server typescript)"),
    (r"\bgolang\b|\bgo module", ["go.mod"], "gopls-lsp", "Go repo: code intelligence", "binary: gopls"),
    (r"\brust\b|cargo", ["Cargo.toml"], "rust-analyzer-lsp", "Rust repo: code intelligence", "binary: rust-analyzer"),
    (r"c\+\+|\bcpp\b|cmake|\bros2?\b", ["CMakeLists.txt", "package.xml"], "clangd-lsp",
     "C/C++ or ROS repo: code intelligence", "binary: clangd (sudo apt install clangd)"),
    (r"terraform|\biac\b|infrastructure as code", ["*.tf"], "terraform",
     "Terraform files: provider/module docs and plan help", ""),
    (r"frontend|web ?ui|browser|e2e|end-to-end|playwright|selenium", [], "playwright",
     "Web UI work: agents can drive a browser for end-to-end tests", ""),
    (r"\blibrary\b|\bsdk\b|framework|api docs|upgrade|migrat", [], "context7",
     "Up-to-date library docs, so agents don't code against old APIs (hosted, no install)", ""),
    (r"\bpull request|\bpr\b|github issue|github actions", [".github"], "github",
     "GitHub issues/PRs/Actions from agents (the gh CLI also works)", "needs a GitHub token"),
    (r"\baws\b|lambda|\bs3\b|cloudformation|\bcdk\b", [], "aws-core", "AWS work", "AWS credentials"),
    (r"\bazure\b", [], "azure", "Azure work", "Azure login"),
    (r"sentry", [], "sentry", "Read production errors from Sentry", "Sentry login"),
    (r"datadog", [], "datadog", "Read metrics/logs from Datadog", "Datadog keys"),
    (r"grafana", [], "grafana-mcp", "Read Grafana dashboards", "Grafana token"),
    (r"hugging ?face|transformers|\bhf hub", [], "huggingface-skills", "Hugging Face models/datasets", "HF token for private repos"),
    (r"\bcuda\b|tensorrt|triton|\bnvidia\b|jetson|\bnim\b", [], "nvidia-skills", "NVIDIA GPU / TensorRT / NIM work", ""),
    (r"mlflow", [], "mlflow", "MLflow experiment tracking", ""),
    (r"postgres|supabase", [], "supabase", "Supabase/Postgres", "Supabase login"),
    (r"mongodb|mongo\b", [], "mongodb", "MongoDB", "connection string"),
    (r"\bredis\b", [], "redis-development", "Redis", ""),
    (r"\blinear\b", [], "linear", "Linear issues", "Linear login"),
    (r"\bjira\b|confluence|atlassian", [], "atlassian", "Jira/Confluence", "Atlassian login"),
    (r"\bnotion\b", [], "notion", "Notion docs", "Notion login"),
    (r"\bslack\b", [], "slack", "Slack messages", "Slack login"),
    (r"security|vulnerab|owasp|\bsast\b", [], "semgrep", "Static security scanning", ""),
    # developer skill/agent teams (ready-made agents the plan can use)
    (r"production|\breview|pull request|\bpr\b|code quality|merge", [], "pr-review-toolkit",
     "Specialist PR review agents (tests, error handling, comments, types, simplification)", ""),
    (r"\bfeature|implement|new (endpoint|module|page|screen|api)", [], "feature-dev",
     "Feature-development agents: code explorer, architect and reviewer for a new feature", ""),
    (r"security|\bauth|login|password|token|vulnerab|owasp|pentest|secret", [], "claude-security",
     "A security team of agents and skills to find and fix vulnerabilities", ""),
    (r"legacy|moderni[sz]|refactor|migrat|rewrite|upgrade (the|from)", [], "code-modernization",
     "Guided modernization agents for legacy code (assess, plan, migrate)", ""),
    (r"\bcommit|changelog|release notes|\bpush\b", [], "commit-commands",
     "Commit / push / PR commands", ""),
]


def text_of(path: Path) -> str:
    try:
        return re.sub(r"<!--.*?-->", "", path.read_text(), flags=re.S)
    except FileNotFoundError:
        return ""


def user_text(path: Path) -> str:
    """Only what the user wrote: drop headings and template labels like 'Security / compliance:'."""
    keep = []
    for line in text_of(path).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        s = re.sub(r"^-\s*(\[[ xX]\]\s*)?", "", s)
        m = re.match(r"^([^:]{1,40}):\s*(.*)$", s)
        if m and not m.group(2).startswith("//"):
            s = m.group(2)
        if s:
            keep.append(s)
    return "\n".join(keep)


def repo_paths():
    res = text_of(INTAKE / "resources.md")
    out = []
    for p in re.findall(r"local_path:[ \t]*(\S+)", res):
        path = Path(p).expanduser()
        out.append(path if path.is_absolute() else (ROOT / path).resolve())
    return [p for p in out if p.is_dir()]


def repo_has(globs, repos):
    for repo in repos:
        for g in globs:
            if "*" in g:
                # look only 3 levels deep: cheap and enough to spot the language
                for depth in ("", "*/", "*/*/"):
                    if next(iter(repo.glob(depth + g)), None):
                        return f"{g} in {repo.name}"
            elif (repo / g).exists():
                return f"{g} in {repo.name}"
    return None


def contents(name):
    """What a plugin ships (from the local marketplace copy): agents / skills / commands / MCP."""
    try:
        m = json.loads(MARKET_FILE.read_text())
        src = next(p.get("source") for p in m["plugins"] if p["name"] == name)
        root = (MARKET_FILE.parent.parent / src).resolve() if isinstance(src, str) else None
    except (StopIteration, FileNotFoundError, KeyError, json.JSONDecodeError):
        return ""
    if not root or not root.is_dir():
        return ""
    parts = [f"{n} {label}" for n, label in (
        (len(list(root.glob("agents/*.md"))), "agents"), (len(list(root.glob("skills/*/SKILL.md"))), "skills"),
        (len(list(root.glob("commands/*.md"))), "commands")) if n]
    if (root / ".mcp.json").exists():
        parts.append("MCP server")
    return ", ".join(parts)


def marketplace():
    try:
        return {p["name"]: p for p in json.loads(MARKET_FILE.read_text())["plugins"]}
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        return {}


def installed():
    try:
        out = subprocess.run(["claude", "plugin", "list", "--json"], capture_output=True, text=True,
                             timeout=60, cwd=ROOT).stdout
        return {p["id"].split("@")[0] for p in json.loads(out) if p.get("enabled", True)}
    except Exception:
        return set()


def plan():
    goal = re.sub(r"^#\s*Goal:\s*", "", text_of(INTAKE / "goal.md").split("\n", 1)[0]) + "\n" \
        + user_text(INTAKE / "goal.md")
    res = text_of(INTAKE / "resources.md")
    prof = text_of(user_profile.resolve()[0]) if user_profile.resolve()[0] else ""
    # only ticked boxes count: skills listed in a free-form profile shouldn't add plugins to every project
    ticked = " ".join(re.findall(r"\[[xX]\]\s*(.+)", prof))
    text = f"{goal}\n{user_text(INTAKE / 'resources.md')}\n{ticked}".lower()
    wanted_sec = re.search(r"## Extra MCP servers / tools wanted\n(.*?)(\n## |\Z)", res, re.S)
    wanted = [l.strip("- ").strip() for l in (wanted_sec.group(1).splitlines() if wanted_sec else []) if l.strip("- ").strip()]

    market, have, repos = marketplace(), installed(), repo_paths()
    if not market:
        print(f"Marketplace catalog not found at {MARKET_FILE}. Run: claude plugin marketplace update {MARKET}")
        return 1
    picks = {}

    # 1. explicit requests in resources.md win (exact plugin name, else best description match)
    for w in wanted:
        if re.match(r"\S+:\s*https://", w):
            continue  # "name: https://url" → remote MCP, handled by `mcp`
        key = w.lower().split()[0]
        name = key if key in market else next((n for n, p in market.items()
                                               if key in (n + " " + p.get("description", "")).lower()), None)
        if name:
            picks[name] = {"score": 100, "why": f"requested in resources.md ({w})", "needs": ""}
        else:
            print(f"note: no official plugin matches '{w}'. Add it by hand: claude mcp add --help")

    # 2. signals from the goal text and the repo files
    for rx, globs, name, why, needs in SIGNALS:
        if name not in market or name in picks:
            continue
        hit_text = re.search(rx, text)
        hit_repo = repo_has(globs, repos) if globs else None
        if hit_text or hit_repo:
            score = (40 if hit_text else 0) + (60 if hit_repo else 0)
            reason = why + (f" [repo: {hit_repo}]" if hit_repo else f" [goal mentions '{hit_text.group(0)}']")
            picks[name] = {"score": score, "why": reason, "needs": needs}

    ranked = sorted(picks.items(), key=lambda kv: -kv[1]["score"])
    already = [n for n, _ in ranked if n in have]
    ranked = [(n, v) for n, v in ranked if n not in have][:MAX_SUGGEST]

    # remote MCP servers named as "name: https://..." in resources.md
    remote = [dict(zip(("name", "url"), [x.strip() for x in w.split(":", 1)]))
              for w in wanted if re.match(r"\S+:\s*https://", w)]

    data = read_json(PLAN, {})
    data["suggested"] = [{"name": n, **v, "category": market[n].get("category", ""), "ships": contents(n)}
                         for n, v in ranked]
    data["remote_mcp"] = remote
    write_json(PLAN, data)

    print("TOOL PLAN (official marketplace, installs at local scope = this project only)")
    if already:
        print("  already installed:", ", ".join(already))
    if not ranked and not remote:
        print("  nothing extra needed for this goal")
    for n, v in ranked:
        ships = contents(n)
        print(f"  - {n:<20} {v['why']}" + (f"  [ships: {ships}]" if ships else "")
              + (f"  (needs: {v['needs']})" if v["needs"] else ""))
    for r in remote:
        print(f"  - MCP {r['name']:<16} {r['url']}  (remote HTTP server from resources.md)")
    print("Each plugin adds some context tokens to every session; install only what the goal needs.")
    return 0


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=ROOT)
    return p.returncode, (p.stdout + p.stderr).strip()


def install(names):
    data = read_json(PLAN, {})
    mine = set(data.get("installed_by_workflow", []))
    market = marketplace()
    ok = True
    for n in names:
        if n not in market:
            print(f"  {n}: not in {MARKET}, skipped")
            ok = False
            continue
        code, out = run(["claude", "plugin", "install", f"{n}@{MARKET}", "--scope", "local", "--json"])
        last = out.splitlines()[-1] if out else ""
        if code == 0:
            mine.add(n)
            print(f"  {n}: installed")
            append_event({"kind": "note", "agent": "supervisor", "text": f"plugin installed: {n}"})
            need = next((s[4] for s in SIGNALS if s[2] == n and s[4].startswith("binary:")), "")
            if need and not shutil.which(need.split()[1]):
                print(f"     ! also install the {need}")
        elif "shownCommand" in out or "confirm" in out.lower():
            # never auto-accept a marketplace-declared command: a human must see it
            print(f"  {n}: needs your confirmation. Run it yourself: claude plugin install {n}@{MARKET} --scope local")
            ok = False
        else:
            print(f"  {n}: FAILED ({last[:200]})")
            ok = False
    data["installed_by_workflow"] = sorted(mine)
    write_json(PLAN, data)
    verify([n for n in names if n in mine])
    print("Restart Claude Code to load them (then /run-goal resumes where it stopped).")
    return 0 if ok else 1


def add_mcp(name, url):
    if not url.startswith("https://"):
        print("only https:// remote MCP servers are added automatically; add local ones by hand")
        return 1
    code, out = run(["claude", "mcp", "add", "--scope", "local", "--transport", "http", name, url])
    print(out[-300:])
    if code == 0:
        data = read_json(PLAN, {})
        data["mcp_added_by_workflow"] = sorted(set(data.get("mcp_added_by_workflow", [])) | {name})
        write_json(PLAN, data)
        append_event({"kind": "note", "agent": "supervisor", "text": f"MCP server added: {name}"})
    return code


def verify(names=None):
    """Report each workflow-installed plugin's MCP server: connected / needs login / failed."""
    data = read_json(PLAN, {})
    names = names or data.get("installed_by_workflow", [])
    names = list(names) + data.get("mcp_added_by_workflow", [])
    if not names:
        print("nothing installed by the workflow")
        return 0
    code, out = run(["claude", "mcp", "list"])
    problems = 0
    for n in names:
        lines = [l for l in out.splitlines() if l.startswith((f"plugin:{n}:", f"{n}:"))]
        if not lines:
            print(f"  {n}: no MCP server (skills/LSP-only plugin): nothing to check")
            continue
        for l in lines:
            srv = l.split(": ")[0]
            if "Connected" in l:
                print(f"  {srv}: connected")
            elif "authentication" in l.lower():
                problems += 1
                print(f"  {srv}: NEEDS LOGIN → in Claude Code type /mcp, pick it, and sign in (one time)")
            elif "approval" in l.lower():
                problems += 1
                print(f"  {srv}: NEEDS APPROVAL → start `claude` here and approve it")
            else:
                problems += 1
                print(f"  {srv}: NOT CONNECTED → {l.split(' - ')[-1]}")
    return 1 if problems else 0


def remove():
    data = read_json(PLAN, {})
    for n in data.get("installed_by_workflow", []):
        code, out = run(["claude", "plugin", "uninstall", f"{n}@{MARKET}", "--scope", "local", "--json"])
        print(f"  plugin {n}: {'removed' if code == 0 else 'FAILED ' + out[-150:]}")
    for n in data.get("mcp_added_by_workflow", []):
        code, out = run(["claude", "mcp", "remove", "--scope", "local", n])
        print(f"  mcp {n}: {'removed' if code == 0 else 'FAILED ' + out[-150:]}")
    data["installed_by_workflow"], data["mcp_added_by_workflow"] = [], []
    write_json(PLAN, data)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "plan":
        return plan()
    if cmd == "install":
        return install(argv[1:])
    if cmd == "mcp" and len(argv) == 3:
        return add_mcp(argv[1], argv[2])
    if cmd == "verify":
        return verify()
    if cmd == "status":
        print(json.dumps(read_json(PLAN, {}), indent=2))
        return 0
    if cmd == "remove":
        return remove()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
