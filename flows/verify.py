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


# HGSDLC can omit optional artifact_ref inputs when a loop revisits a node.
# Bind the previous attempts to a required input before entering decomposition.
FEEDBACK = {
    "command-check-decomposition": "decomposition.json",
    "command-check-tickets": "tree.json",
    "ai-gate-check": "readiness-report.md",
    "command-check-readiness": "readiness.json",
    "command-approve-stories": "approve.json",
    "ai-apply-change-proposal": "apply-summary.md",
}


def collect_feedback(nodes, number):
    refs = {}
    for node, name in FEEDBACK.items():
        attempts = sorted((nodes / node).glob("attempt-*/step-summary.json"),
                          key=lambda p: int(p.parent.name[8:]), reverse=True)
        for path in attempts:
            result = json.loads(path.read_text())
            if result.get("status") != "done":
                continue
            require(result.get("step_id") == node and result.get("attempt") == int(path.parent.name[8:]),
                    f"Invalid feedback identity: {path}")
            artifact = path.with_name(name)
            require(artifact.is_file() and artifact.stat().st_size, f"Missing feedback: {artifact}")
            refs[node] = dict(path=str(artifact), sha256=digest(artifact), route=result.get("route"))
            break
    return dict(marker=f"<!-- planning-feedback: {number} -->", references=refs)


def mentions(line, value):
    return re.search(r"(?<![\d.])" + re.escape(value) + r"(?!\d)", line)


def check_decision(epic, ticket):
    if not ticket["after"]:
        return
    notes = re.search(r"^## Notes[ \t]*\n(.*?)(?=^## |\Z)", epic.read_text(), re.M | re.S)
    lines = notes[1].splitlines() if notes else []
    ref = ticket["ref"]
    for dependency in ticket["after"]:
        parent = str(dependency)
        if "." not in parent:
            parent = ref.split(".")[0] + "." + parent
        require(any("Decision:" in line and re.search(r"\b\d{4}-\d{2}-\d{2}\b", line)
                    and mentions(line, ref) and mentions(line, parent) for line in lines),
                f"{epic.name} ## Notes: dated Decision: required for {parent} -> {ref}")


def check_decomposition(folder, status, new, architecture, ui_epics):
    companions = {entry["path"] for entry in status["companions"]}
    require(architecture["architecture"] in companions,
            f"Add approved architecture to initiative companions: {architecture['architecture']}")
    unadopted = {item["path"] for item in status["unadopted_runs"]}
    for key in ("prd", "architecture"):
        path = ROOT / architecture[key]
        require(str(path.relative_to(folder)) not in unadopted, f"Unadopted {key}: {path.name}")
    require(isinstance(ui_epics, list) and set(ui_epics) <= {t["epic"] for t in new},
            "ui_epics must list UI epic slugs, or [] for non-UI work")
    for t in new:
        require(t["refine"] and not t["refined"], f"{t['ref']}: refine = true, refined: false until Approve")
        base = folder / "tickets" / t["epic"]
        check_decision(base / (base.name + ".md"), t)
        if t.get("file"):
            path = base / "tickets" / t["file"]
            require(path.resolve().is_relative_to((base / "tickets").resolve())
                    and not path.is_symlink() and path.name.startswith("story-"), f"Invalid story: {path.name}")
            draft_header(path)
        if t["epic"] in ui_epics:
            entries = tomllib.loads((base / "tickets/tickets.toml").read_text())["entry"]
            entry = {item["id"]: item for item in entries}[t["id"]]
            for name in ("DESIGN.md", "EXPERIENCE.md"):
                paths = [p for p in entry.get("context", []) if Path(p).name == name]
                require(any((ROOT / p).resolve().is_relative_to(folder.resolve())
                            and (ROOT / p).is_file() and (ROOT / p).read_text().strip()
                            and any(p in ref for ref in entry.get("references", [])) for p in paths),
                        f"{t['ref']}: missing {name} in context/references")


def draft_header(path):
    header, sep, body = path.read_text().partition("\n---\n")
    require(sep and header.startswith("---\n") and header.splitlines().count("refined: false") == 1,
            f"Expected refined: false in {path.name}")
    return header, sep + body


def story_review(stories):
    return "# Истории для согласования\n\n" + "\n\n".join(
        f"## `{path}`\n\n" + (ROOT / path).read_text() for path in stories)


def run(stage, nodes, attempt):
    if stage == "feedback":
        return collect_feedback(nodes, attempt["round"])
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

    def artifact(node, name):
        return nodes / node / f"attempt-{attempt[node]}" / name

    def read(node, name):
        return json.loads(artifact(node, name).read_text())

    base = read("command-baseline", "baseline.json")
    require(str(folder.relative_to(ROOT)) == base["initiative"], "Initiative changed")
    files = check_history(folder, base)
    if stage == "architecture":
        draft = read("ai-architecture-delta", "architecture-draft.json")
        result = read("ai-review-architecture", "node-result.json")
        require(result.get("status") == "done" and result.get("step_id") == "ai-review-architecture"
                and result.get("attempt") == attempt["ai-review-architecture"], "Wrong architecture review attempt")
        for key in ("prd", "architecture"):
            path = draft[key]
            require(result[key] == path and draft["reviewed_files"][path] == files.get(path),
                    f"Reviewed document differs from the draft: {path}")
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
        require(result["verdict"] == "pass" and result["blockers"] == [],
                f"Unresolved architecture issues: {result['blockers']}")
        return dict(reviewed_files={p: files[p] for p in paths}, architecture_attempt=attempt["ai-architecture-delta"], review_attempt=result["attempt"],
                    prd=result["prd"], architecture=result["architecture"])

    if stage in ("readiness", "approve"):
        tree = read("command-check-tickets", "tree.json")
        require(files == tree["files"], "Initiative snapshot mismatch. Recheck the changed files.")
        require(tree.get("stories") and all(name in files for name in tree["stories"]), "Invalid story set")
        review = artifact("command-check-tickets", "stories.md")
        require(review.read_text() == story_review(tree["stories"]), "Story review snapshot mismatch")
        if stage == "readiness":
            tea = artifact("ai-tea-test-design", "test-design.md")
            report = artifact("ai-gate-check", "readiness-report.md")
            design = OUTPUT / "test-artifacts" / ("run-" + attempt["run"]) / "test-design.md"
            require(report.read_text().strip() and tea.read_bytes() == design.read_bytes(),
                    "Missing readiness report or TEA copy mismatch")
            text = tea.read_text()
            for item in tree["requirements"]:
                require(re.search(rf"(?<![\w.-]){re.escape(item)}(?![\w-])", text),
                        f"TEA lacks literal requirement {item}")
            return dict(tree_sha256=digest(artifact("command-check-tickets", "tree.json")),
                        reports={p.name: digest(p) for p in (tea, report, review)})
        require(attempt["decision"] == "approve", "Approval required")
        checked = read("command-check-readiness", "readiness.json")
        reports = [artifact("ai-tea-test-design", "test-design.md"),
                   artifact("ai-gate-check", "readiness-report.md"), review,
                   OUTPUT / "test-artifacts" / ("run-" + attempt["run"]) / "test-design.md"]
        require(checked["tree_sha256"] == digest(artifact("command-check-tickets", "tree.json"))
                and all(digest(p) == checked["reports"][p.name] for p in reports),
                "Readiness snapshot mismatch")
        edits = {}
        for name in tree["stories"]:
            path = ROOT / name
            require(name in files and path.resolve().is_relative_to(folder.resolve())
                    and not path.is_symlink() and path.name.startswith("story-"), f"Invalid story: {name}")
            header, body = draft_header(path)
            edits[path] = (header + body, re.sub(r"^refined: false$", "refined: true", header, flags=re.M) + body)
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
    architecture = read("command-check-architecture-artifacts", "architecture.json")
    if stage == "decomposition":
        node = "ai-decompose-epics"
        summary = read(node, "step-summary.json")
        require(summary.get("step_id") == node and summary.get("attempt") == attempt[node]
                and summary.get("status") == "done" and summary.get("route") == "on_success",
                "Missing or stale decomposition summary")
        feedback = read("command-collect-feedback", "feedback.json")
        body = artifact(node, "breakdown.md").read_text()
        require(body.startswith(feedback["marker"] + "\n") and body.split("\n", 1)[1].strip(),
                "Rewrite breakdown.md using the current feedback marker")
        ui_epics = summary.get("ui_epics")
    else:
        ui_epics = read("command-check-decomposition", "decomposition.json")["ui_epics"]
    check_decomposition(folder, status, new, architecture, ui_epics)
    if stage == "decomposition":
        return dict(ui_epics=ui_epics, checked=[t["ref"] for t in new])
    stories = []
    for t in new:
        require(t["file"] and t["state"] == "backlog",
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
    return dict(new=[[t["epic"], t["id"]] for t in new], stories=stories, next=upcoming, files=files,
                requirements=sorted({item for t in new for item in t["covers"]}))


if __name__ == "__main__":
    stage, node, inputs = sys.argv[1:]
    nodes = Path(".hgsdlc/nodes")
    out = max((nodes / node).glob("attempt-*"), key=lambda p: int(p.name[8:]))
    summary = dict(step_id=node, attempt=int(out.name[8:]), status="done", route="on_success")
    try:
        args = json.loads(inputs)
        if stage == "feedback":
            args["round"] = summary["attempt"]
        data = run(stage, nodes, args)
        if stage == "tree":
            (out / "stories.md").write_text(story_review(data["stories"]))
        summary["actions"] = [f"BMAD {stage} OK"]
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as err:
        if stage in ("baseline", "feedback"):
            raise
        summary.update(route="on_rework", actions=[str(err)], rework_instruction=str(err))
        data = {"error": str(err)}
        if stage == "tree":
            (out / "stories.md").write_text("Проверка отклонена. Подробности в tree.json.\n")
    (out / (stage + ".json")).write_text(json.dumps(data, ensure_ascii=False))
    (out / "step-summary.json").write_text(json.dumps(summary, ensure_ascii=False))
