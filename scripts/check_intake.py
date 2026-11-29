#!/usr/bin/env python3
"""Check that the intake files are filled in. Prints only the problems (cheap to read).
Exit code 0 = all OK, 1 = something missing."""
import re
import sys

from common import INTAKE, PROFILE, is_project

COMMENT = re.compile(r"<!--.*?-->", re.S)
PLACEHOLDER = re.compile(r"<[^>]*>")


def sections(text: str) -> dict:
    text = COMMENT.sub("", text)
    out, cur = {"_title": ""}, "_pre"
    for line in text.splitlines():
        if line.startswith("# "):
            out["_title"] = line[2:].strip()
        elif line.startswith("## "):
            cur = line[3:].strip()
            out[cur] = []
        else:
            out.setdefault(cur, []).append(line)
    return out


def meaningful(lines) -> list:
    """Lines with real content: placeholders, empty bullets, 'key:' with no value and
    pre-filled defaults like 'Depends on: none' do not count."""
    keep = []
    for raw in lines:
        s = PLACEHOLDER.sub("", raw).strip()
        s = re.sub(r"^(-\s*\[[ xX]\]|-|###)\s*", "", s).strip().strip("| ").strip()
        if not s:
            continue
        if ":" in s:
            key, val = (x.strip() for x in s.split(":", 1))
            if not val or key.lower() in ("depends on", "base_branch", "work_branch_prefix"):
                continue
        keep.append(s)
    return keep


def check(name, required, extra=None):
    path = PROFILE if name == "profile.md" else INTAKE / name
    if not path.exists():
        return [f"{name}: file missing ({path})"]
    sec = sections(path.read_text())
    probs = []
    for head in required:
        if head == "_title":
            t = PLACEHOLDER.sub("", sec["_title"]).split(":", 1)[-1].strip()
            if not t:
                probs.append(f"{name}: title is still the placeholder")
        elif head not in sec:
            probs.append(f"{name}: heading '## {head}' missing (don't rename headings)")
        elif not meaningful(sec[head]):
            probs.append(f"{name}: '## {head}' is empty")
    if extra:
        probs += extra(sec)
    return probs


def profile_extra(sec):
    domains = "\n".join(sec.get("Domains I work in   ", sec.get("Domains I work in", [])))
    if not re.search(r"\[[xX]\]", domains):
        return ["profile.md: tick at least one box under '## Domains I work in'"]
    return []


def resources_extra(sec):
    probs = []
    body = "\n".join(sec.get("Privacy", []))
    m = re.search(r"privacy:\s*(\w+)", body)
    if not m or m.group(1) not in ("open", "internal", "secret"):
        probs.append("resources.md: privacy must be open, internal or secret")
    repos = "\n".join(sec.get("Repositories", []))
    if not re.search(r"local_path:[ \t]*\S", repos):
        probs.append("resources.md: at least one repo needs local_path")
    return probs


def main():
    if not is_project():
        print("not inside a workflow project: run `wf init` in your project folder first")
        return 1
    probs = []
    probs += check("profile.md", ["Role", "Main languages & frameworks"], profile_extra)
    probs += check("goal.md", ["_title", "End outcome", "Acceptance criteria", "Major tasks",
                               "Testing", "Production / deploy", "Token budget"])
    probs += check("resources.md", ["Repositories", "Privacy", "How to build / run / test"],
                   resources_extra)
    if probs:
        print("INTAKE INCOMPLETE:")
        for p in probs:
            print(" -", p)
        return 1
    print("INTAKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
