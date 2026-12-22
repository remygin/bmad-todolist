"""Run with uv run --with pyyaml python -m unittest discover -s flows."""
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

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for key in ("ROOT", "OUTPUT"):
            change = patch.object(verify, key, self.root)
            change.start()
            self.addCleanup(change.stop)
        self.folder = self.root / "initiative-test"
        self.enterContext(patch.dict("os.environ", BMAD_INITIATIVE=self.folder.name))
        self.epic = self.folder / "tickets/epic-test"
        self.epic.mkdir(parents=True)
        self.scope = dict(epic="epic-test", ui=False, prd=False, architecture=False, reason="API only")
        self.base = dict(initiative=self.folder.name, files={}, completed={}, ids=[], epics=[])
        self.seal = dict(scope=self.scope, docs={}, reviewed_files={})
        self.index = self.folder / "tickets/tickets.toml"
        self.index.touch()
        self.seal["map_sha256"] = verify.digest(self.index)
        self.attempt = {"design": "approve", "split": "approve"}
        self.write("command-baseline", "baseline.json", self.base)
        self.write("command-check-architecture-artifacts", "architecture.json", self.seal)

    def write(self, node, name, data):
        self.attempt[node] = 2
        path = self.root / node / "attempt-2" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def stage(self, stage):
        return verify.run(stage, self.root, self.attempt)

    def document(self, kind, owner):
        run = owner / (kind + "-test")
        run.mkdir(exist_ok=True)
        doc = run / (run.name + ".md")
        doc.write_text(f"---\ntemplate: {kind}\nstatus: final\n---\n# Test\n")
        return verify.relative(doc)

    def test_owner_and_template(self):
        for kind, flag in (("prd-epic", "prd"), ("arch-epic", "architecture")):
            with self.subTest(kind=kind):
                scope = dict(self.scope, **{flag: True})
                docs = {kind: self.document(kind, self.folder)}
                with self.assertRaisesRegex(ValueError, "misplaced"):
                    verify.document_set(self.folder, scope, docs)
                docs[kind] = self.document(kind, self.epic)
                with self.assertRaisesRegex(ValueError, "in initiative"):
                    verify.document_set(self.folder, scope, docs)
                (self.folder / (kind + "-test")).rename(self.root / kind)
                self.assertIn(docs[kind], verify.document_set(self.folder, scope, docs))

    def test_wrong_active_initiative(self):
        paths = {"core.output_folder": "{project-root}/_bmad-output",
                 "modules.tea.test_artifacts": "{project-root}/_bmad-output/test-artifacts",
                 "core.active_initiative": "initiative-other"}
        with patch.object(verify.activate, "execute", return_value=json.dumps(paths)):
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                verify.activate.config()

    def test_stale_activation(self):
        receipt = self.write("ai-refine-stories", "activation.json", dict(node="ai-refine-stories", attempt=1))
        with self.assertRaisesRegex(ValueError, "Wrong skill or attempt"):
            verify.verify_activation(receipt.parent, self.folder.name)

    def test_unsettled_future_epic_only(self):
        future = dict(folder="epic-later", clean=True, declared_ids=[])
        verify.check_trace(future, {"epic-later"})
        with self.assertRaisesRegex(ValueError, "Invalid trace"):
            verify.check_trace(future)
        with self.assertRaisesRegex(ValueError, "dangling_covers"):
            verify.check_trace(dict(future, dangling_covers=["CAP-5"]), {"epic-later"})

    def test_journal_requires_previous_entries(self):
        with self.assertRaisesRegex(ValueError, "Missing"):
            verify.check_log(self.epic, self.base)
        log = self.epic / ".memlog.md"
        original = "---\ntopic: Test\n---\n- (decision) Approved\n"
        self.base["journals"] = {verify.relative(log): original}
        log.write_text(original + "- (event) Created\n")
        verify.check_log(self.epic, self.base)
        log.write_text(original.replace("Approved", "Discarded"))
        with self.assertRaisesRegex(ValueError, "Rewritten"):
            verify.check_log(self.epic, self.base)

    def test_inherited_design_and_real_experience_anchors(self):
        docs = {"ux-system": self.document("ux-system", self.folder),
                "ux-epic": self.document("ux-epic", self.epic)}
        parent = self.folder / "ux-system-test"
        ux = self.epic / "ux-epic-test"
        for path in (parent / "EXPERIENCE.md", parent / "DESIGN.md", ux / "EXPERIENCE.md"):
            path.write_text("## Состояние поиска\n")
        self.scope["ui"] = True
        verify.document_set(self.folder, self.scope, docs)
        design, experience = map(verify.relative, (parent / "DESIGN.md", ux / "EXPERIENCE.md"))
        entry = dict(context=[design, experience], references=[design, experience + "#состояние-поиска"])
        verify.check_design(entry, docs)
        entry["references"][1] = experience + "#missing"
        with self.assertRaisesRegex(ValueError, "anchor"):
            verify.check_design(entry, docs)
        entry["references"][1] = "other/" + experience
        with self.assertRaisesRegex(ValueError, "references"):
            verify.check_design(entry, docs)

    def test_new_hash_cannot_replace_approved_design(self):
        self.scope["architecture"] = True
        doc = self.document("arch-epic", self.epic)
        self.seal.update(docs={"arch-epic": doc}, reviewed_files={doc: verify.digest(self.root / doc)})
        self.write("command-check-architecture-artifacts", "architecture.json", self.seal)
        with (self.root / doc).open("a") as f:
            f.write("Another version")
        for stage in ("decomposition", "tree", "readiness", "approve"):
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, "Approved design"):
                self.stage(stage)

    @patch.object(verify, "verify_activation")
    @patch.object(verify, "inspect_tree")
    def test_decomposition_requires_fresh_summary_and_breakdown(self, inspect, _):
        inspect.return_value = dict(tickets=[dict(epic="epic-test", id=1, ref="4.1", state="planned",
                                    covers=["E04-REQ-01"], refine=True, refined=False, after=[])], epics=[]), {}
        self.write("command-collect-feedback", "feedback.json", dict(marker="new-marker"))
        node = "ai-decompose-epics"
        data = dict(status="done", step_id=node, attempt=1, route="on_success")
        self.write(node, "step-summary.json", data)
        self.write(node, "breakdown.md", "old-marker\nPrevious content")
        draft = self.write("ai-draft-stories", "tickets.toml", "[[entry]]\nid=1\nui=false\nui_reason='API'\n")
        (self.epic / "tickets").mkdir()
        (self.epic / "tickets/tickets.toml").write_text(draft.read_text())
        with self.assertRaisesRegex(ValueError, "stale"):
            self.stage("decomposition")
        self.write(node, "step-summary.json", dict(data, attempt=2))
        with self.assertRaisesRegex(ValueError, "marker"):
            self.stage("decomposition")
        self.write(node, "breakdown.md", "new-marker\nNew content")
        for owner in (self.folder, self.epic):
            (owner / ".memlog.md").write_text("---\ntopic: Test\n---\n- (decision) Go\n")
            (owner / (owner.name + ".md")).write_text("---\nparent: initiative-test\nrefined: true\n---\n# Spec\n")
        self.assertEqual(self.stage("decomposition")["checked"], ["4.1"])
        inspect.return_value[0]["tickets"][0]["refined"] = True
        with self.assertRaisesRegex(ValueError, "refined: false"):
            self.stage("decomposition")

    def test_dated_dependency(self):
        doc = self.epic / "epic-test.md"
        ticket = dict(after=[1], ref="4.2")
        doc.write_text("## Notes\n- Decision: 4.1 → 4.2")
        with self.assertRaisesRegex(ValueError, "dated Decision"):
            verify.check_decision(doc, ticket)
        doc.write_text("## Notes\n- 2026-12-22 Decision: 4.1 → 4.2")
        verify.check_decision(doc, ticket)

    @patch.object(verify, "verify_activation")
    @patch.object(verify, "inspect_tree")
    def test_only_approved_version_can_become_ready(self, inspect, _):
        path = self.epic / "story-test.md"
        draft = "---\nrefined: false\n---\n# Test\n"
        path.write_text(draft)
        tree = dict(stories=[verify.relative(path)], files=verify.fingerprint(self.folder),
                    requirements=["REQ-1"], new=[["epic-test", 1]], epic_id=4)
        self.write("command-check-tickets", "tree.json", tree)
        self.write("command-check-tickets", "stories.md", verify.story_review(tree["stories"]))
        self.write("ai-gate-check", "readiness-report.md", "Reviewed")
        tea = self.write("ai-tea-test-design", "test-design.md", "REQ-1")
        design = self.root / "test-artifacts/test-design/test-design-epic-4.md"
        design.parent.mkdir(parents=True)
        design.write_text(tea.read_text())
        checkpoint = design.with_name("test-design-progress-epic-4.md")
        meta = ("---\nrunScope: epic\nrunKey: epic-4\nworkflowStatus: completed\ntotalSteps: 5\n"
                "lastStep: step-05-generate-output\nstepsCompleted: [step-05-generate-output]\n---\n# Done\n")
        checkpoint.write_text(meta.replace("epic-4", "epic-5"))
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            self.stage("readiness")
        checkpoint.write_text(meta)
        row = "| REQ-1 | P1 | 2 | 3 | missing item | UI | query | results | search |"
        for invalid in ("REQ-1", row.replace("REQ-1", "REQ-10"), row.replace("results", "TODO")):
            design.write_text(invalid)
            tea.write_text(invalid)
            with self.assertRaisesRegex(ValueError, "TEA lacks"):
                self.stage("readiness")
        design.write_text(row)
        tea.write_text(row)
        self.write("command-check-readiness", "readiness.json", self.stage("readiness"))
        self.attempt["decision"] = "rework"
        with self.assertRaisesRegex(ValueError, "Approval"):
            self.stage("approve")
        self.attempt["decision"] = "approve"
        checkpoint.write_text(meta + "changed")
        with self.assertRaisesRegex(ValueError, "Readiness snapshot"):
            self.stage("approve")
        checkpoint.write_text(meta)
        path.write_text(draft + "Changed")
        with self.assertRaisesRegex(ValueError, "snapshot"):
            self.stage("approve")
        path.write_text(draft)
        inspect.return_value = {}, {"ready_to_start": []}
        with self.assertRaisesRegex(ValueError, "No new approved story"):
            self.stage("approve")
        self.assertEqual(path.read_text(), draft)
        inspect.return_value = {}, {"ready_to_start": [{"epic": "epic-test", "id": 1}]}
        self.stage("approve")
        self.assertEqual(path.read_text(), draft.replace("false", "true"))

    def test_graph_routes_and_role_boundaries(self):
        flow = verify.yaml.safe_load(Path(__file__).with_name("planning-v7.yaml").read_text())
        nodes = {n["id"]: n for n in flow["nodes"]}
        self.assertEqual(flow["version"], "0.6")
        seen = set()
        queue = [flow["start_node_id"]]
        while queue:
            node = queue.pop()
            if node in seen:
                continue
            seen.add(node)
            data = nodes[node]
            if data["type"] == "ai":
                self.assertEqual(data["clarification"], dict(enabled=True, assignee="TEAM_MEMBER"))
                for command in ("activate", "finish"):
                    self.assertIn(f" {command} {node}", data["instruction"])
                if node != "ai-bind-toolkit":
                    self.assertIn(verify.activate.profile(node)[0], data["instruction"])
            for ref in data["execution_context"]:
                paths = {f["path"] for f in nodes[ref["node_id"]]["produced_artifacts"]}
                self.assertIn(ref["path"], paths | {"step-summary.json"})
            queue += [r["transition"] for k, r in data.items() if k.startswith("on_")]
        self.assertEqual(seen, set(nodes))
        self.assertEqual(nodes["ai-apply-change-proposal"]["on_success"]["transition"], "ai-initiative-prd")
        self.assertEqual(nodes["ai-ux-design"]["on_success"]["transition"], "ai-architecture-delta")
        self.assertEqual(nodes["human-approve-split"]["on_approve"]["transition"], "ai-decompose-epics")

    @patch.object(verify, "verify_activation")
    @patch.object(verify.activate, "execute", return_value='{"total":1,"next_phase":"finalize"}')
    def test_architecture_review_must_match_author_and_saved_files(self, _execute, _activation):
        self.scope["architecture"] = True
        self.attempt.update(epics="approve", prd="approve")
        self.write("ai-propose-epics", "scope.json", self.scope)
        self.write("ai-propose-epics", "epics.toml", self.index.read_text())
        for owner in (self.folder, self.epic):
            (owner / ".memlog.md").write_text("---\ntopic: Test\n---\n- (decision) Reviewed\n")
        spec = "---\ntype: epic\nrefined: true\n---\n# Spec\n"
        (self.epic / "epic-test.md").write_text(spec)
        self.write("ai-refine-epic", "epic-spec.md", spec)
        doc = self.document("arch-epic", self.epic)
        hashes = {doc: verify.digest(self.root / doc)}
        for node in ("ai-initiative-prd", "ai-finalize-prd", "ai-ux-design", "ai-architecture-delta"):
            arch = node == "ai-architecture-delta"
            self.write(node, "documents.json", {"arch-epic": doc} if arch else {})
            self.write(node, "author.json", hashes if arch else {})
        review = "ai-review-architecture"
        for name in ("rubric", "reality", "adversarial", "prd"):
            self.write(review, name + ".md", "Checked")
        self.write(review, "review.json", dict(verdict="pass", blockers=[], reviewed_files={}))
        with self.assertRaisesRegex(ValueError, "reviewed version"):
            self.stage("architecture")
        self.write(review, "review.json", dict(verdict="pass", blockers=[], reviewed_files=hashes))
        self.assertEqual(self.stage("architecture")["reviewed_files"], hashes)
        (self.root / doc).write_text("different")
        with self.assertRaisesRegex(ValueError, "author version"):
            self.stage("architecture")

    def test_activation_failure_cannot_be_ignored(self):
        for result in (verify.subprocess.CompletedProcess([], 1, stdout="error"),
                       verify.subprocess.CompletedProcess([], 0, stdout="HALT: unsupported")):
            with patch.object(verify.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(SystemExit, "HALT"):
                    verify.activate.execute(Path("render_skill.py"), fresh=True)

    def test_backend_does_not_need_ux_and_mixed_epic_checks_only_ui(self):
        no_ui = self.scope.copy()
        self.assertEqual(verify.document_set(self.folder, no_ui, {}), {})
        self.scope.update(ui=True)
        for owner in (self.folder, self.epic):
            (owner / ".memlog.md").write_text("---\ntopic: Test\n---\n- (decision) Reviewed\n")
            (owner / (owner.name + ".md")).write_text("---\nparent: initiative-test\nrefined: true\n---\n# Spec\n")
        ux = self.document("ux-epic", self.epic)
        self.seal["docs"] = {"ux-epic": ux}
        directory = (self.root / ux).parent
        files = [directory / "DESIGN.md", directory / "EXPERIENCE.md"]
        for file in files:
            file.write_text("## Search\n")
        names = [verify.relative(f) for f in files]
        (self.epic / "epic-test.md").write_text(
            f"---\nparent: initiative-test\nrefined: true\ncompanions: {names}\n---\n# Spec\n")
        tickets = self.epic / "tickets"
        tickets.mkdir()
        entries = tickets / "tickets.toml"
        entries.write_text("[[entry]]\nid=1\nui=false\nui_reason='API'\n"
                           "[[entry]]\nid=2\nui=true\nui_reason='Screen'\n"
                           f"context={names}\nreferences={ [names[0], names[1] + '#search'] }\n")
        new = [dict(id=i, ref=f"4.{i}", epic=self.epic.name, after=[], refined=False, refine=True)
               for i in (1, 2)]
        args = (self.folder, dict(epics=[]), new, self.seal, self.base)
        verify.check_decomposition(*args)
        entries.write_text(entries.read_text().replace("ui=true", "ui=false"))
        with self.assertRaisesRegex(ValueError, "UI stories"):
            verify.check_decomposition(*args)
