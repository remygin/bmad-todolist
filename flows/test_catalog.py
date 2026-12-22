"""Codex release and project isolation checks. No HGSDLC server required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

import catalog
import launch


class CatalogTests(unittest.TestCase):
    def test_release_matches_all_declared_packages_and_commands(self):
        text, packages = catalog.build()
        self.assertEqual(text, (catalog.HERE / "planning-v7.yaml").read_text())
        flow = yaml.safe_load(text)
        refs = set()
        for node in flow["nodes"]:
            if node["type"] != "ai":
                continue
            prompt = node["instruction"]
            self.assertNotRegex(prompt, r"HGSDLC|\.hgsdlc|step-summary\.json|attempt-[0-9]|todolist")
            runner = node["skill_refs"][-1]
            lock = json.loads(packages[runner]["bindings.json"])
            name = node["id"]
            self.assertIn(f".codex/skills/{runner}/launch.py", prompt)
            self.assertIn(f"finish {name} ask ", prompt)
            self.assertIn(f"finish {name} on_success ", prompt)
            self.assertEqual(lock["nodes"][name], catalog.dependencies(name))
            expected = [lock["packages"][s]["ref"] for s in lock["nodes"][name]]
            self.assertEqual(node["skill_refs"], expected + [runner])
            refs.update(node["skill_refs"])
        self.assertEqual(refs, set(packages))
        self.assertTrue(all("-codex-" in ref and ref.endswith("@0.1") for ref in refs))

    def test_no_project_fallback_or_changed_package(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp).resolve()
            repo = run / "other-project"
            (repo / ".git").mkdir(parents=True)
            self.assertEqual(launch.checkout(run), repo)
            self.assertEqual(launch.select(repo, "initiative-stock"), "initiative-stock")
            for name in ("initiative-a", "initiative-b"):
                (repo / "_bmad-output" / name).mkdir(parents=True)
            with self.assertRaisesRegex(SystemExit, "explicitly"):
                launch.select(repo, "")
            with self.assertRaisesRegex(SystemExit, "Incomplete"):
                launch.select(repo, "initiative-a")
            local = repo / ".agents/skills/bmad"
            local.mkdir(parents=True)
            (local / "SKILL.md").write_text("wrong")
            src = run / ".codex/skills"
            ref = "bmad-codex@0.1"
            lock = dict(nodes={"node": ["bmad"]},
                        packages={"bmad": dict(ref=ref, files=catalog.manifest({"SKILL.md": "right"}))})
            with self.assertRaisesRegex(SystemExit, "Missing package"):
                launch.install(run / "toolkit", src, lock, "node")
            (src / ref).mkdir(parents=True)
            (src / ref / "SKILL.md").write_text("wrong")
            with self.assertRaisesRegex(SystemExit, "mismatch"):
                launch.install(run / "toolkit", src, lock, "node")

    def test_agent_only_supplies_question_or_route_and_result(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "ai-test/attempt-2"
            out.mkdir(parents=True)
            spec = dict(routes=["on_success"], outputs=["result.md"])
            launch.finish(out, spec, ["ask", "Choose", "A", "B"])
            question = json.loads((out / "step-summary.json").read_text())
            self.assertEqual(question["status"], "needs_input")
            self.assertNotIn("route", question)
            self.assertEqual(question["clarification"]["form"]["fields"][1]["label"], "Свой ответ")
            with self.assertRaisesRegex(SystemExit, "Missing output"):
                launch.finish(out, spec, ["on_success", "done"])
            (out / "result.md").write_text("ok")
            launch.finish(out, spec, ["on_success", "done"])
            data = json.loads((out / "step-summary.json").read_text())
            self.assertEqual((data["step_id"], data["attempt"], data["status"]), ("ai-test", 2, "done"))
