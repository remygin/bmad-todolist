"""Run from the repository root with python3 -m unittest discover -s flows."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import verify


class PlanningChecks(unittest.TestCase):
    def test_trace_checks_nested_results_even_when_clean(self):
        for key in ("missing_context", "missing_ids", "uncovered_ids", "covers_drift"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                verify.check_trace({"clean": True, "epics": [{"plan_coverage": [{key: ["R1"]}]}]})

    def test_numeric_feedback_attempt_and_missing_result(self):
        with TemporaryDirectory() as tmp:
            nodes = Path(tmp)
            for attempt in (2, 10):
                out = nodes / "ai-gate-check" / f"attempt-{attempt}"
                out.mkdir(parents=True)
                (out / "step-summary.json").write_text(json.dumps(
                    dict(step_id="ai-gate-check", status="done", attempt=attempt, route="on_rework")))
                (out / "readiness-report.md").write_text(f"Issue {attempt}")
            data = verify.collect_feedback(nodes, 5)
            self.assertEqual(data["marker"], "<!-- planning-feedback: 5 -->")
            self.assertIn("attempt-10", data["references"]["ai-gate-check"]["path"])
            (out / "readiness-report.md").unlink()
            with self.assertRaisesRegex(ValueError, "Missing feedback"):
                verify.collect_feedback(nodes, 6)

    def test_decomposition_requires_fresh_summary_and_breakdown(self):
        with TemporaryDirectory() as tmp, patch.object(verify, "ROOT", Path(tmp)), \
                patch.object(verify, "OUTPUT", Path(tmp)), patch.object(verify, "inspect_tree") as inspect:
            root = Path(tmp)
            folder = root / "initiative-test"
            (folder / "tickets").mkdir(parents=True)
            (folder / "tickets/tickets.toml").touch()
            inspect.return_value = dict(tickets=[dict(epic="epic-test", id=1, ref="4.1", state="planned",
                                        covers=["E04-REQ-01"], refine=True, refined=False, after=[])],
                                        epics=[], companions=[dict(path="initiative-test/arch.md")],
                                        unadopted_runs=[]), {}
            attempts = {}
            for node, name, data in [
                ("command-baseline", "baseline", dict(initiative=folder.name, files={}, completed={}, ids=[])),
                ("command-check-architecture-artifacts", "architecture",
                 dict(architecture="initiative-test/arch.md", prd="initiative-test/prd.md")),
                ("command-collect-feedback", "feedback", dict(marker="new-marker")),
                ("ai-decompose-epics", "step-summary", dict(status="done", step_id="ai-decompose-epics",
                                                           attempt=1, route="on_success", ui_epics=[])),
            ]:
                attempts[node] = 2
                out = root / node / "attempt-2"
                out.mkdir(parents=True)
                (out / (name + ".json")).write_text(json.dumps(data))
            (out / "breakdown.md").write_text("old-marker\nPrevious content")
            with self.assertRaisesRegex(ValueError, "stale"):
                verify.run("decomposition", root, attempts)
            data["attempt"] = 2
            (out / "step-summary.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "marker"):
                verify.run("decomposition", root, attempts)
            (out / "breakdown.md").write_text("new-marker\nNew content")
            self.assertEqual(verify.run("decomposition", root, attempts)["checked"], ["4.1"])

    def test_architecture_sequence_ux_and_premature_refinement(self):
        with TemporaryDirectory() as tmp, patch.object(verify, "ROOT", Path(tmp)):
            folder = Path(tmp) / "initiative-x"
            epic = folder / "tickets/epic-x"
            (epic / "tickets").mkdir(parents=True)
            doc = epic / "epic-x.md"
            doc.write_text("## Notes\n- Decision: 4.1 → 4.2")
            story = dict(epic="epic-x", ref="4.2", id=2, after=[1], refine=True, refined=False)
            arch = dict(architecture="initiative-x/arch.md", prd="initiative-x/prd.md")
            status = dict(companions=[], unadopted_runs=[dict(path="archive-v6/epics.md")])
            args = (folder, status, [story], arch, ["epic-x"])
            with self.assertRaisesRegex(ValueError, "companions"):
                verify.check_decomposition(*args)
            status["companions"].append(dict(path=arch["architecture"]))
            with self.assertRaisesRegex(ValueError, "dated Decision"):
                verify.check_decomposition(*args)
            doc.write_text("## Notes\n- 2026-12-22 — Decision: 4.1 → 4.2")
            entries = epic / "tickets/tickets.toml"
            entries.write_text("[[entry]]\nid = 2\n")
            with self.assertRaisesRegex(ValueError, "DESIGN.md"):
                verify.check_decomposition(*args)
            refs = ["initiative-x/DESIGN.md", "initiative-x/EXPERIENCE.md"]
            for name in refs:
                (Path(tmp) / name).write_text("# UX")
            entries.write_text(f"[[entry]]\nid = 2\ncontext = {refs}\nreferences = {refs}\n")
            verify.check_decomposition(*args)
            story["refined"] = True
            with self.assertRaisesRegex(ValueError, "refined: false"):
                verify.check_decomposition(*args)

    def test_only_approved_version_can_become_ready(self):
        with TemporaryDirectory() as tmp, patch.object(verify, "ROOT", Path(tmp)), \
                patch.object(verify, "OUTPUT", Path(tmp)), patch.object(verify, "inspect_tree") as inspect:
            root = Path(tmp)
            folder = root / "initiative-test"
            tickets = folder / "tickets"
            tickets.mkdir(parents=True)
            (tickets / "tickets.toml").touch()
            path = tickets / "story-test.md"
            draft = "---\nrefined: false\n---\n# Test\n"
            path.write_text(draft)
            snapshot = verify.fingerprint(folder)
            attempts = {"command-baseline": 1, "command-check-tickets": 1, "decision": "rework",
                        "command-check-readiness": 1, "ai-tea-test-design": 1, "ai-gate-check": 1, "run": "test"}
            for node, name, data in [
                ("command-baseline", "baseline", dict(initiative=folder.name, files=snapshot, completed={})),
                ("command-check-tickets", "tree", dict(stories=[str(path.relative_to(root))], files=snapshot,
                                                        requirements=["REQ-1"], new=[["epic-test", 1]])),
            ]:
                out = root / node / "attempt-1"
                out.mkdir(parents=True)
                (out / (name + ".json")).write_text(json.dumps(data))
            (out / "stories.md").write_text(verify.story_review(data["stories"]))
            design = root / "test-artifacts/run-test/test-design.md"
            tea = root / "ai-tea-test-design/attempt-1/test-design.md"
            report = root / "ai-gate-check/attempt-1/readiness-report.md"
            for file in (tea, design, report):
                file.parent.mkdir(parents=True)
                file.write_text("REQ-10")
            with self.assertRaisesRegex(ValueError, "TEA lacks"):
                verify.run("readiness", root, attempts)
            for file in (tea, design):
                file.write_text("REQ-1")
            seal = root / "command-check-readiness/attempt-1/readiness.json"
            seal.parent.mkdir(parents=True)
            seal.write_text(json.dumps(verify.run("readiness", root, attempts)))
            with self.assertRaisesRegex(ValueError, "Approval"):
                verify.run("approve", root, attempts)
            attempts["decision"] = "approve"
            design.write_text("changed")
            with self.assertRaisesRegex(ValueError, "Readiness snapshot"):
                verify.run("approve", root, attempts)
            design.write_text("REQ-1")
            path.write_text(draft + "Changed")
            with self.assertRaisesRegex(ValueError, "snapshot"):
                verify.run("approve", root, attempts)
            self.assertEqual(path.read_text(), draft + "Changed")
            path.write_text(draft)
            inspect.return_value = {}, {"ready_to_start": []}
            with self.assertRaisesRegex(ValueError, "No new approved story"):
                verify.run("approve", root, attempts)
            self.assertEqual(path.read_text(), draft)
            inspect.return_value = {}, {"ready_to_start": [{"epic": "epic-test", "id": 1}]}
            verify.run("approve", root, attempts)
            self.assertEqual(path.read_text(), draft.replace("false", "true"))

    def test_architecture_review_must_match_author_and_saved_files(self):
        with TemporaryDirectory() as tmp, patch.object(verify, "ROOT", Path(tmp)), \
                patch.object(verify, "OUTPUT", Path(tmp)):
            root = Path(tmp)
            folder = root / "initiative-review"
            (folder / "tickets").mkdir(parents=True)
            (folder / "tickets/tickets.toml").touch()
            files = {}
            for name in ("product", "arch", "rubric", "reality", "adversarial", "prd"):
                path = folder / (name + ".md")
                path.write_text(name)
                files[name] = str(path.relative_to(root))
            checksums = {path: verify.digest(root / path) for path in files.values()}
            draft = dict(prd=files["product"], architecture=files["arch"],
                         reviewed_files={files[k]: checksums[files[k]] for k in ("product", "arch")})
            review = dict(draft, step_id="ai-review-architecture", status="done", attempt=1,
                          verdict="pass", blockers=[], reviewed_files=checksums,
                          reviews={k: files[k] for k in ("rubric", "reality", "adversarial", "prd")})
            attempts = {}
            for node, name, data in [
                ("command-baseline", "baseline", dict(initiative=folder.name, files={}, completed={})),
                ("ai-architecture-delta", "architecture-draft", draft),
                ("ai-review-architecture", "node-result", review),
            ]:
                attempts[node] = 1
                directory = root / node / "attempt-1"
                directory.mkdir(parents=True)
                (directory / (name + ".json")).write_text(json.dumps(data))
            result = verify.run("architecture", root, attempts)
            self.assertEqual(result["reviewed_files"], checksums)
            (root / files["arch"]).write_text("different")
            with self.assertRaisesRegex(ValueError, "differs from the draft"):
                verify.run("architecture", root, attempts)
