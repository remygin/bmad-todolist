# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Validation and approval for the HGSDLC planning flow. Run with Python 3.11+."""
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents/skills"
OUTPUT = ROOT / "_bmad-output"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_trace(result):
    for key in ("uncovered_ids", "dangling_covers", "covers_drift", "missing_context",
                "missing_ids", "dangling_invariants", "unmapped_okrs"):
        require(not result.get(key), f"{result.get('folder', result.get('ref'))} {key}: {result.get(key)}")
    for key in ("epics", "initiatives", "plan_coverage"):
        for child in result.get(key, []):
            check_trace(child)
    if "folder" in result:
        require(result.get("clean") is True and result.get("declared_ids"), f"Invalid trace: {result['folder']}")


def inspect_tree(folder):
    def tickets(action):
        command = ["uv", "run", "_bmad/method/scripts/tickets.py", action, str(folder)]
        data = json.loads(subprocess.check_output(command, cwd=ROOT, timeout=120))
        for key in ("error", "problems", "undeclared_after", "order_conflict", "unpinned_after"):
            require(not data.get(key), f"{action}: {key} {data.get(key)}")
        return data

    status = tickets("status")
    trace = tickets("trace")
    check_trace(trace)
    upcoming = tickets("next")
    require(status.get("store") == "repo" and status.get("tickets"), "Expected local tickets")
    require(trace.get("epics") and len(trace["epics"]) == len(status["epics"]), "Incomplete epic tree")
    for container in [trace, *trace["epics"]]:
        path = folder if container is trace else folder / "tickets" / container["folder"]
        text = (path / (path.name + ".md")).read_text()
        requirements = re.search(r"^## Requirements[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        if requirements:
            for line in requirements[1].splitlines():
                match = re.match(r"^(?:- )?([A-Z][A-Z0-9._-]*[0-9][A-Z0-9._-]*)(?: |:)", line)
                if match:
                    require(match[1] in container["declared_ids"], f"Unparsed requirement: {match[1]}")
    return status, upcoming


def fingerprint(folder):
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p.suffix in (".md", ".toml", ".yaml", ".yml", ".html")}


def check_history(folder, baseline):
    current = fingerprint(folder)
    for path, checksum in baseline["files"].items():
        if path.endswith("-plan.md") or "/archive-v6/" in path:
            require(current.get(path) == checksum, f"Historical file changed: {path}")
    for path, checksum in current.items():
        if path.endswith("-plan.md"):
            require(baseline["files"].get(path) == checksum, f"Unexpected build plan: {path}")
    for slug, entries in baseline["completed"].items():
        path = folder / "tickets" / slug / "tickets/tickets.toml"
        now = {str(t["id"]): t for t in tomllib.loads(path.read_text())["entry"]}
        for key, entry in entries.items():
            require(now.get(key) == entry, f"Completed ticket changed: {slug}/{key}")
    return current


def run(stage, nodes, attempt):
    folders = list(OUTPUT.glob("initiative-*/tickets/tickets.toml"))
    require(len(folders) == 1, "Expected exactly one local initiative with tickets/tickets.toml")
    folder = folders[0].parent.parent
    if stage == "baseline":
        for module, version in (("core-tools", "7.2.1"), ("method", "7.2.1"), ("tea", "4.10.3")):
            config = tomllib.loads((SKILLS / ("bmod-" + module) / "bmod.toml").read_text())["bmod"]
            require(config["version"] == version, f"{module} requires {version}")
            for skill in config["skills"]:
                require((SKILLS / skill / "SKILL.md").is_file(), f"Missing {skill}")
        status, _ = inspect_tree(folder)
        completed = {}
        for epic in status["epics"]:
            slug = epic["folder"]
            done = {str(t["id"]) for t in status["tickets"] if t["epic"] == slug and t["state"] == "done"}
            path = folder / "tickets" / slug / "tickets/tickets.toml"
            completed[slug] = {str(t["id"]): t for t in tomllib.loads(path.read_text())["entry"] if str(t["id"]) in done}
        return dict(initiative=str(folder.relative_to(ROOT)), files=fingerprint(folder), completed=completed,
                    ids=[[t["epic"], t["id"]] for t in status["tickets"]])

    def read(node, name):
        return json.loads((nodes / node / f"attempt-{attempt[node]}" / name).read_text())

    base = read("command-baseline", "baseline.json")
    require(str(folder.relative_to(ROOT)) == base["initiative"], "Initiative changed")
    files = check_history(folder, base)
    if stage == "architecture":
        result = read("ai-architecture-delta", "node-result.json")
        require(result.get("status") == "done" and result.get("step_id") == "ai-architecture-delta"
                and result.get("attempt") == attempt["ai-architecture-delta"], "Wrong architecture attempt")
        reviewed = result["reviewed_files"]
        reviews = result["reviews"]
        require(set(reviews) == {"rubric", "reality", "adversarial", "prd"}, "Missing reviews")
        paths = [result["prd"], result["architecture"], *reviews.values()]
        require(len(set(paths)) == len(paths), "Duplicate files")
        for path in paths:
            require(path in files and "/archive-v6/" not in path and path.endswith(".md")
                    and (ROOT / path).resolve().is_relative_to(folder.resolve())
                    and files[path] == reviewed.get(path) and (ROOT / path).read_text().strip(),
                    f"Missing or changed: {path}")
        require(result["verdict"] == "pass" and result["blockers"] == [], "Unresolved architecture issues")
        return dict(reviewed_files={p: files[p] for p in paths}, architecture_attempt=result["attempt"])

    if stage == "approve":
        tree = read("command-check-tickets", "tree.json")
        require(attempt["decision"] == "approve" and files == tree["files"], "Approval or snapshot mismatch")
        edits = {}
        for name in tree["stories"]:
            path = ROOT / name
            require(name in files and path.resolve().is_relative_to(folder.resolve())
                    and not path.is_symlink() and path.name.startswith("story-"), f"Invalid story: {name}")
            before = path.read_text()
            header, sep, body = before.partition("\n---\n")
            require(sep and header.startswith("---\n") and header.splitlines().count("refined: false") == 1,
                    f"Expected refined: false in {name}")
            edits[path] = (before, re.sub(r"^refined: false$", "refined: true", header, flags=re.M) + sep + body)
        try:
            for path, (_, updated) in edits.items():
                path.write_text(updated)
            status, upcoming = inspect_tree(folder)
            require(any([t["epic"], t["id"]] in tree["new"] for t in upcoming["ready_to_start"]),
                    "No new approved story is ready for Build")
        except Exception:
            for path, (before, _) in edits.items():
                path.write_text(before)
            raise
        return dict(stories=tree["stories"], next=upcoming, files=fingerprint(folder))

    status, upcoming = inspect_tree(folder)
    new = [t for t in status["tickets"] if [t["epic"], t["id"]] not in base["ids"]]
    require(new and all(t["covers"] and t["state"] not in ("done", "dropped") for t in new),
            "Expected new, open tickets with requirement coverage")
    require(all(t["epic"] not in {e["folder"] for e in status["epics"] if e["status"] == "done"}
                for t in new), "New ticket in a closed epic")
    stories = []
    for t in new:
        require(t["refine"] and not t["refined"] and t["file"] and t["state"] == "backlog",
                f"Expected unapproved story with refine = true: {t['ref']}")
        path = folder / "tickets" / t["epic"] / "tickets" / t["file"]
        text = path.read_text()
        for heading in ("Requirements", "Verification"):
            section = re.search(rf"^## {heading}[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
            require(section and section[1].strip(), f"{path.name}: missing {heading}")
            for item in t["covers"]:
                require(re.search(rf"(?<![\w.-]){re.escape(item)}(?![\w-])", section[1]), f"{path.name}: {heading} lacks {item}")
        stories.append(str(path.relative_to(ROOT)))
    require(not status["unrefined_epics"] and not status["open_questions_count"], "Unresolved epic scope")
    return dict(new=[[t["epic"], t["id"]] for t in new], stories=stories, next=upcoming, files=files)


if __name__ == "__main__":
    stage, node, inputs = sys.argv[1:]
    nodes = Path(".hgsdlc/nodes")
    out = max((nodes / node).glob("attempt-*"), key=lambda p: int(p.name[8:]))
    summary = dict(step_id=node, attempt=int(out.name[8:]), status="done", route="on_success")
    try:
        data = run(stage, nodes, json.loads(inputs))
        summary["actions"] = [f"BMAD {stage} OK"]
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as err:
        if stage == "baseline":
            raise
        summary.update(route="on_rework", actions=[str(err)], rework_instruction=str(err))
        data = {"error": str(err)}
    (out / (stage + ".json")).write_text(json.dumps(data, ensure_ascii=False))
    (out / "step-summary.json").write_text(json.dumps(summary, ensure_ascii=False))
