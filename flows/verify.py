# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0.2,<7"]
# ///
"""Validation and approval for the HGSDLC planning flow. Run with Python 3.11+."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tomllib

import yaml
import activate
import launch
from activate import sha as digest

RUNTIME = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("BMAD_CHECKOUT", RUNTIME))
SKILLS = RUNTIME / ".agents/skills"
OUTPUT = ROOT / "_bmad-output"


class DesignChanged(ValueError):
    """Previously approved specialist decisions need another review."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_trace(result, thin=()):
    for key in ("uncovered_ids", "dangling_covers", "covers_drift", "missing_context",
                "missing_ids", "dangling_invariants", "unmapped_okrs"):
        require(not result.get(key), f"{result.get('folder', result.get('ref'))} {key}: {result.get(key)}")
    for key in ("epics", "initiatives", "plan_coverage"):
        for child in result.get(key, []):
            check_trace(child, thin)
    if "folder" in result:
        require(result.get("clean") is True and (result.get("declared_ids") or result["folder"] in thin), f"Invalid trace: {result['folder']}")


def inspect_tree(folder):
    def tickets(action):
        command = ["uv", "run", RUNTIME / "_bmad/method/scripts/tickets.py", "--project-root", RUNTIME, action, str(folder)]
        data = json.loads(subprocess.check_output(command, cwd=RUNTIME, timeout=120))
        for key in ("error", "problems", "undeclared_after", "order_conflict", "unpinned_after"):
            require(not data.get(key), f"{action}: {key} {data.get(key)}")
        return data

    status = tickets("status")
    trace = tickets("trace")
    check_trace(trace, {e["folder"] for e in status["epics"] if not e["refined"]})
    upcoming = tickets("next")
    require(status.get("store") == "repo", "Expected local tickets")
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
    "ai-validate-split": "split-review.md",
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


def metadata(path):
    head, sep, body = path.read_text().partition("\n---\n")
    require(head.startswith("---\n") and sep and body.strip(), f"Missing frontmatter/body: {path}")
    values = yaml.safe_load(head)
    require(isinstance(values, dict), f"Invalid frontmatter: {path}")
    return values


def relative(path):
    return str(path.relative_to(ROOT))


def owned(name, owner):
    path = ROOT / name
    require(not Path(name).is_absolute() and relative(path.resolve()) == name
            and path.is_relative_to(owner) and path.is_file() and path.stat().st_size,
            f"Missing or misplaced file: {name}")
    return path


def verify_activation(out, initiative):
    # A missing or mismatched binding cannot be repaired by revising a planning document.
    try:
        check_activation(out, initiative)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise BindingError(str(exc)) from exc


class BindingError(ValueError):
    """Stop the run instead of routing a skill error into product rework."""


def check_activation(out, initiative):
    node = out.parent.name
    skill, mode, *templates = activate.profile(node)
    receipt = json.loads((out / "activation.json").read_text())
    require(receipt["node"] == node and receipt["attempt"] == int(out.name[8:])
            and receipt["initiative"] == initiative, f"Wrong skill or attempt: {node}")
    lock = json.loads((RUNTIME / "flows/bindings.json").read_text())
    require(receipt["runner"] == os.environ["BMAD_RUNNER"]
            and receipt["skills"] == {s: lock["packages"][s]["ref"] for s in lock["nodes"][node]},
            f"Missing platform binding: {node}")
    toolkit = Path(receipt["toolkit"])
    require(receipt["entrypoint"] == str(toolkit / ".agents/skills" / skill / "SKILL.md")
            and receipt["output_dir"] == str(out.resolve()) and receipt["project"] == str(ROOT),
            f"Wrong role path or project: {node}")
    launch.check_toolkit(toolkit, lock, node, RUNTIME.parent)
    launch.check_package(toolkit / "flows", os.environ["BMAD_PIN"])
    role = json.loads((out / "role.json").read_text())
    require(all(role.get(k) == receipt[k] for k in ("node", "attempt", "initiative", "skill", "mode", "files")),
            f"Role receipt mismatch: {node}")
    require(receipt["skill"] == skill and receipt["mode"] == mode, f"Wrong skill mode: {node}")
    expected = {"workflow.md", "store.json"} if skill == activate.PO else {skill + ".json"}
    if templates:
        expected.update(["bmad-facilitate.json", "design-config.json", *(t + ".md" for t in templates)])
    if skill == activate.TEA:
        expected.add("tea-config.json")
    require(set(receipt["files"]) == expected and all(
        (out / n).stat().st_size and digest(out / n) == receipt["files"][n] for n in expected
    ), f"Missing or changed skill evidence: {node}")


def check_scope(folder, scope):
    slug = scope["epic"]
    require(re.fullmatch(r"epic-[a-z0-9]+(?:-[a-z0-9]+)*", slug), "Invalid epic slug")
    for flag in ("ui", "prd", "architecture"):
        require(isinstance(scope[flag], bool), f"Missing scope flag {flag}")
    require(scope["reason"].strip(), "Explain specialist choices")
    epic = folder / "tickets" / slug
    require(epic.resolve() == epic, "Invalid epic path")
    return epic


def document_set(folder, scope, docs):
    epic = check_scope(folder, scope)
    owners = {"prd": folder, "ux-system": folder, "arch-spine": folder,
              "prd-epic": epic, "ux-epic": epic, "arch-epic": epic}
    require(docs.keys() <= owners.keys(), "Unknown document role")
    for key, flag in (("prd-epic", "prd"), ("ux-epic", "ui"), ("arch-epic", "architecture")):
        require((key in docs) == scope[flag], f"Scope requires matching {key} decision")
    result = {}
    for kind, name in docs.items():
        path = owned(name, owners[kind])
        run = path.parent
        require(run.parent == owners[kind] and run.name.startswith(kind + "-")
                and path.name == run.name + ".md" and metadata(path).get("template") == kind
                and metadata(path).get("status") == "final", f"Wrong owner/template/status: {name}")
        for item in run.rglob("*"):
            require(not item.is_symlink(), f"Unexpected link: {item}")
            if item.is_file():
                result[relative(item)] = digest(item)
        if kind.startswith("ux-"):
            for companion in ("EXPERIENCE.md", "DESIGN.md"):
                if companion == "DESIGN.md" and kind == "ux-epic" and "ux-system" in docs:
                    continue
                owned(relative(run / companion), run)
    for kind in ("prd-epic", "arch-epic", "ux-epic"):
        for misplaced in folder.glob(kind + "-*"):
            require(not misplaced.is_dir(), f"Epic document in initiative: {misplaced.name}")
    return result


def check_log(folder, base):
    log = folder / ".memlog.md"
    owned(relative(log), folder)
    metadata(log)
    text = log.read_text()
    require(re.search(r"^- \([^)]+\) \S", text, re.M), f"Empty SPEC journal: {folder.name}")
    previous = base.get("journals", {}).get(relative(log))
    if previous:
        require(text.startswith(previous), f"Rewritten SPEC journal: {folder.name}")


def check_adoption(folder, scope, docs, base):
    epic = check_scope(folder, scope)
    for owner in (folder, epic):
        check_log(owner, base)
        spec = owner / (owner.name + ".md")
        front = metadata(spec)
        if owner == epic:
            require(front.get("refined") is True and front.get("parent") == folder.name
                    and not re.search(r"^\s*(?:- )?Open question:", spec.read_text(), re.M),
                    "Selected epic not settled")
        for kind, name in docs.items():
            if (kind.endswith("-epic")) != (owner == epic):
                continue
            field = "sources" if kind.startswith("prd") else "companions"
            if kind.startswith("ux-"):
                contracts = [relative(p) for p in (ROOT / name).parent.glob("*.md")
                             if p.name in ("DESIGN.md", "EXPERIENCE.md")]
            else:
                contracts = [name]
            for item in contracts:
                require(item in (front.get(field) or []), f"Missing {field}: {item}")
    return epic


def check_design(entry, docs):
    run = Path(docs["ux-epic"]).parent
    design = run / "DESIGN.md"
    if not (ROOT / design).exists() and "ux-system" in docs:
        design = Path(docs["ux-system"]).parent / "DESIGN.md"
    for path in (design, run / "EXPERIENCE.md"):
        name = str(path)
        refs = [ref.split(" — ")[-1] for ref in entry.get("references", [])]
        require(name in entry.get("context", []) and any(ref.split("#")[0] == name for ref in refs),
                f"Missing context/references for {name}")
        if path.name == "EXPERIENCE.md":
            links = [ref.partition("#")[2] for ref in refs if ref.split("#")[0] == name]
            headings = re.findall(r"^##+\s+(.+)$", (ROOT / path).read_text(), re.M)
            anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
            require(links and all(link and link in anchors for link in links), f"Broken UX anchor in {name}")


def check_decomposition(folder, status, new, seal, base):
    scope, docs = seal["scope"], seal["docs"]
    epic = check_adoption(folder, scope, docs, base)
    require(all(t["epic"] == epic.name for t in new), "Plan one epic per run")
    for item in status["epics"]:
        if item["folder"] == epic.name:
            require(item["refined"] and not item["gated_by"], "Epic blocked or unrefined")
        elif item["folder"] not in base["epics"]:
            other = folder / "tickets" / item["folder"]
            check_log(other, base)
            other_doc = other / (other.name + ".md")
            require(metadata(other_doc).get("refined") is False
                    and not re.search(r"^## Requirements\s*$", other_doc.read_text(), re.M),
                    "Later epics must stay thin")
    entries = tomllib.loads((epic / "tickets/tickets.toml").read_text())["entry"]
    by_id = {e["id"]: e for e in entries}
    require(len(entries) == len(by_id), "Duplicate story ID")
    ui = []
    for t in new:
        require(t["refine"] and not t["refined"], f"{t['ref']}: refine = true, refined: false until Approve")
        check_decision(epic / (epic.name + ".md"), t)
        if t.get("file"):
            path = owned(relative(epic / "tickets" / t["file"]), epic / "tickets")
            require(path.name.startswith("story-"), "Invalid story path")
            draft_header(path)
        entry = by_id[t["id"]]
        require(isinstance(entry.get("ui"), bool) and entry.get("ui_reason", "").strip(),
                f"Classify UI for {t['ref']}")
        if entry["ui"]:
            require(scope["ui"], "UI contradicts approved scope")
            check_design(entry, docs)
            ui.append(t["id"])
    require(bool(ui) == scope["ui"], "UI stories differ from approved scope")


def tea_files(tree, tea):
    key = str(tree["epic_id"])
    root = OUTPUT / "test-artifacts/test-design"
    plan = owned(relative(root / f"test-design-epic-{key}.md"), root)
    checkpoint = owned(relative(root / f"test-design-progress-epic-{key}.md"), root)
    meta = metadata(checkpoint)
    require(meta.get("runScope") == "epic" and meta.get("runKey") == "epic-" + key
            and meta.get("workflowStatus") == "completed" and meta.get("totalSteps") == 5
            and meta.get("lastStep") == "step-05-generate-output"
            and meta["lastStep"] in meta.get("stepsCompleted", []), "Incomplete TEA checkpoint")
    require(tea.read_bytes() == plan.read_bytes(), "TEA copy mismatch")
    rows = [list(map(str.strip, line.strip().strip("|").split("|")))
            for line in plan.read_text().splitlines() if line.strip().startswith("|")]
    for item in tree["requirements"]:
        require(any(len(row) == 9 and row[0] == item and row[1] in ("P0", "P1", "P2", "P3")
                    and row[2] in ("1", "2", "3") and row[3] in ("1", "2", "3")
                    and all(s.lower() not in ("", "-", "—", "tbd", "todo", "n/a", item.lower())
                            for s in row[4:]) and row[6] != row[7] for row in rows),
                f"TEA lacks scenario, risk or verification for {item}")
    return [plan, checkpoint]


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
    folder = OUTPUT / os.environ["BMAD_INITIATIVE"]
    require(folder.resolve() == folder, "Unexpected initiative link")
    if stage == "bindings":
        for node, number in attempt.items():
            verify_activation(nodes / node / f"attempt-{number}", relative(folder))
        return dict(runner=os.environ["BMAD_RUNNER"], attempts=attempt)
    if stage == "baseline":
        for module, version in (("core-tools", "7.2.1"), ("method", "7.2.1"), ("tea", "4.10.3")):
            config = tomllib.loads((SKILLS / ("bmod-" + module) / "bmod.toml").read_text())["bmod"]
            require(config["version"] == version, f"{module} requires {version}")

        require(activate.config() == relative(folder), "Configuration mismatch")
        if not folder.exists():
            return dict(initiative=relative(folder), files={}, completed={}, ids=[], epics=[],
                        journals={}, create=True)
        status, _ = inspect_tree(folder)
        completed = {}
        for epic in status["epics"]:
            slug = epic["folder"]
            done = {str(t["id"]) for t in status["tickets"] if t["epic"] == slug and t["state"] == "done"}
            if not done:
                continue
            path = folder / "tickets" / slug / "tickets/tickets.toml"
            completed[slug] = {str(t["id"]): t for t in tomllib.loads(path.read_text())["entry"] if str(t["id"]) in done}
        return dict(initiative=str(folder.relative_to(ROOT)), files=fingerprint(folder), completed=completed,
                    epics=[e["folder"] for e in status["epics"]],
                    journals={relative(p): p.read_text() for p in folder.rglob(".memlog.md")},
                    ids=[[t["epic"], t["id"]] for t in status["tickets"]])

    def artifact(node, name):
        return nodes / node / f"attempt-{attempt[node]}" / name

    def read(node, name):
        return json.loads(artifact(node, name).read_text())

    base = read("command-baseline", "baseline.json")
    require(str(folder.relative_to(ROOT)) == base["initiative"], "Initiative changed")
    files = check_history(folder, base)
    for node in attempt:
        if node.startswith("ai-"):
            verify_activation(artifact(node, "activation.json").parent, base["initiative"])

    if stage == "architecture":
        scope = read("ai-propose-epics", "scope.json")
        epic = check_scope(folder, scope)
        require(attempt["epics"] == attempt["prd"] == "approve", "Approval required")
        require(artifact("ai-propose-epics", "epics.toml").read_bytes()
                == (folder / "tickets/tickets.toml").read_bytes(), "Map differs from approved draft")
        for path in (folder, epic):
            check_log(path, base)
        spec = epic / (epic.name + ".md")
        require(metadata(spec).get("refined") is True
                and artifact("ai-refine-epic", "epic-spec.md").read_bytes() == spec.read_bytes(),
                "Selected epic SPEC changed before design review")
        docs = {}
        authors = {}
        for node, allowed in (("ai-initiative-prd", {"prd"}), ("ai-finalize-prd", {"prd-epic"}),
                              ("ai-ux-design", {"ux-system", "ux-epic"}),
                              ("ai-architecture-delta", {"arch-spine", "arch-epic"})):
            supplied = read(node, "documents.json")
            require(supplied.keys() <= allowed, f"Unexpected documents from {node}")
            require(read(node, "author.json") == {
                name: digest(owned(name, folder)) for name in supplied.values()
            }, f"Document differs from the author version: {node}")
            docs.update(supplied)
            authors.update({kind: node for kind in supplied})
        reviewed = document_set(folder, scope, docs)
        progress = {}
        for kind, name in docs.items():
            template = artifact(authors[kind], kind + ".md")
            check = json.loads(activate.execute(SKILLS / "bmad-facilitate/scripts/progress.py",
                                                "--project-root", RUNTIME, ROOT / name, template))
            # The engine permits localized headings with zero open markers.
            require(check["total"] and not check.get("companions", {}).get("missing")
                    and "<!-- open -->" not in (ROOT / name).read_text()
                    and (check.get("next_phase") == "finalize" or check["missing"] or check["extra"]),
                    f"Unfinished document: {name}")
            progress[kind] = check
        if scope["prd"]:
            draft = artifact("ai-update-prd", "draft.md")
            final = ROOT / docs["prd-epic"]
            require(draft.read_text().partition("\n---\n")[2] == final.read_text().partition("\n---\n")[2]
                    and metadata(draft)["template"] == "prd-epic", "PRD changed after approval")
        review = read("ai-review-architecture", "review.json")
        require(review["verdict"] == "pass" and review["blockers"] == [], "Unresolved design findings")
        require(review["reviewed_files"] == reviewed, "Design differs from the reviewed version")
        for kind in ("rubric", "reality", "adversarial", "prd"):
            report = artifact("ai-review-architecture", kind + ".md")
            require(report.read_text().strip(), f"Empty review: {kind}")
        return dict(scope=scope, docs=docs, reviewed_files=reviewed, progress=progress,
                    journals={relative(f / ".memlog.md"): (f / ".memlog.md").read_text() for f in (folder, epic)},
                    map_sha256=digest(folder / "tickets/tickets.toml"),
                    review_attempt=attempt["ai-review-architecture"])

    seal = read("command-check-architecture-artifacts", "architecture.json")
    require(attempt["design"] == "approve", "Design approval required")
    try:
        require(document_set(folder, seal["scope"], seal["docs"]) == seal["reviewed_files"]
                and digest(folder / "tickets/tickets.toml") == seal["map_sha256"],
                "Approved design changed. Repeat specialist review and approval.")
        for name, old in seal.get("journals", {}).items():
            require(owned(name, folder).read_text().startswith(old), f"Rewritten SPEC journal: {name}")
    except (ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as err:
        raise DesignChanged(str(err)) from err

    if stage in ("readiness", "approve"):
        tree = read("command-check-tickets", "tree.json")
        require(files == tree["files"], "Initiative snapshot mismatch. Recheck the changed files.")
        require(tree.get("stories") and all(name in files for name in tree["stories"]), "Invalid story set")
        review = artifact("command-check-tickets", "stories.md")
        require(review.read_text() == story_review(tree["stories"]), "Story review snapshot mismatch")
        tea = artifact("ai-tea-test-design", "test-design.md")
        report = artifact("ai-gate-check", "readiness-report.md")
        reports = [tea, report, review, *tea_files(tree, tea)]
        require(report.read_text().strip(), "Empty readiness report")
        if stage == "readiness":
            return dict(tree_sha256=digest(artifact("command-check-tickets", "tree.json")),
                        reports={p.name: digest(p) for p in reports})
        require(attempt["decision"] == "approve", "Approval required")
        checked = read("command-check-readiness", "readiness.json")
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
    epic = check_scope(folder, seal["scope"])
    require(attempt["split"] == "approve", "Story split approval required")
    draft = artifact("ai-draft-stories", "tickets.toml")
    require(tomllib.loads(draft.read_text()) == tomllib.loads((epic / "tickets/tickets.toml").read_text()),
            "Story set differs from approved draft")
    if stage == "decomposition":
        node = "ai-decompose-epics"
        summary = read(node, "step-summary.json")
        require(summary.get("step_id") == node and summary.get("attempt") == attempt[node]
                and summary.get("status") == "done" and summary.get("route", "on_success") == "on_success",
                "Missing or stale decomposition summary")
        feedback = read("command-collect-feedback", "feedback.json")
        body = artifact(node, "breakdown.md").read_text()
        require(body.startswith(feedback["marker"] + "\n") and body.split("\n", 1)[1].strip(),
                "Rewrite breakdown.md using the current feedback marker")
    check_decomposition(folder, status, new, seal, base)
    if stage == "decomposition":
        return dict(checked=[t["ref"] for t in new], split=digest(draft))
    require(read("command-check-decomposition", "decomposition.json")["split"] == digest(draft),
            "Approved split has changed")
    stories = []
    for t in new:
        require(t["file"] and t["state"] == "backlog",
                f"Expected unapproved story with refine = true: {t['ref']}")
        path = folder / "tickets" / t["epic"] / "tickets" / t["file"]
        text = path.read_text()
        meta = metadata(path)
        require(meta.get("parent") == epic.name and meta.get("id") == t["id"]
                and set(meta.get("covers", [])) == set(t["covers"]), "Invalid story identity or covers")
        entry = next(row for row in tomllib.loads(draft.read_text())["entry"] if row["id"] == t["id"])
        require(set(meta.get("context", [])) >= set(entry.get("context", []))
                and set(meta.get("invariants", [])) == set(entry.get("invariants", []))
                and set(meta.get("okrs", [])) == set(entry.get("okrs", [])),
                f"Story lost context, invariants or OKRs: {path.name}")
        require("## Invariants & Boundaries" in text and "## References" in text,
                f"Story lacks boundaries or references: {path.name}")
        for heading in ("Requirements", "Verification"):
            section = re.search(rf"^## {heading}[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
            require(section and section[1].strip(), f"{path.name}: missing {heading}")
            for item in t["covers"]:
                require(re.search(rf"(?<![\w.-]){re.escape(item)}(?![\w-])", section[1]), f"{path.name}: {heading} lacks {item}")
        stories.append(str(path.relative_to(ROOT)))
    epic_id = next(e["id"] for e in status["epics"] if e["folder"] == epic.name)
    require(not any(t.get("unknown") for t in tomllib.loads(draft.read_text())["entry"]),
            "Unresolved selected epic scope")
    return dict(epic_id=epic_id, new=[[t["epic"], t["id"]] for t in new], stories=stories, next=upcoming, files=files,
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
    except (ValueError, KeyError, TypeError, yaml.YAMLError, OSError, subprocess.SubprocessError) as err:
        if isinstance(err, BindingError) or stage in ("baseline", "feedback", "bindings"):
            raise
        route = "on_redesign" if isinstance(err, DesignChanged) else "on_rework"
        summary.update(route=route, actions=[str(err)], rework_instruction=str(err))
        data = {"error": str(err)}
        if stage == "tree":
            (out / "stories.md").write_text("Проверка отклонена. Подробности в tree.json.\n")
    (out / (stage + ".json")).write_text(json.dumps(data, ensure_ascii=False))
    (out / "step-summary.json").write_text(json.dumps(summary, ensure_ascii=False))
