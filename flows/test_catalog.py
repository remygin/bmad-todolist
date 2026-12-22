"""Codex release and project isolation checks. No HGSDLC server required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

import catalog
import launch


class CatalogTests(unittest.TestCase):
    def test_release_matches_all_declared_packages_and_business_instructions(self):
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
            self.assertNotRegex(prompt, r"(?i)\.codex|\.agents/|\.py\b|\.sh\b|python3?|uv run|--project-root|@[0-9]|[0-9a-f]{64}")
            self.assertNotIn(runner, prompt)
            routes = lock["tasks"][name]["routes"]
            self.assertEqual(node["routing_type"], "static" if len(routes) == 1 else "dynamic")
            if len(routes) > 1:
                for route in routes:
                    self.assertIn(route, prompt)
            if name != catalog.BIND:
                self.assertIn(catalog.RUNNER, prompt)
                self.assertIn(lock["tasks"][name]["role"], prompt)
            self.assertEqual(lock["nodes"][name], catalog.dependencies(name))
            expected = [lock["packages"][s]["ref"] for s in lock["nodes"][name]]
            self.assertEqual(node["skill_refs"], expected + [runner])
            refs.update(node["skill_refs"])
        self.assertEqual(refs, set(packages))
        self.assertTrue(all("-codex-" in ref and ref.endswith("@0.1") for ref in refs))

    def test_every_ai_step_requires_native_clarification(self):
        flow = yaml.safe_load((catalog.HERE / "planning-v7.yaml").read_text())
        for node in flow["nodes"]:
            if node["type"] != "ai":
                continue
            with self.subTest(node=node["id"]):
                rule = node["instruction"]
                for term in ("needs_input", "без route", "clarification.form", "один вопрос",
                             "radio", "«Свой ответ»", "textarea", "дождись ответа", "done"):
                    self.assertIn(term, rule)
                self.assertNotIn("on_needs_input", node)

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

    def test_commands_verify_each_role_before_approval(self):
        flow = yaml.safe_load((catalog.HERE / "planning-v7.yaml").read_text())
        nodes = {n["id"]: n for n in flow["nodes"]}
        verified = set()
        for node in nodes.values():
            if node["type"] == "command":
                for ref in node["execution_context"]:
                    if ref["path"] == "activation.json":
                        verified.add(ref["node_id"])
                        self.assertTrue(ref["required"])
                        self.assertIn('step["' + ref["node_id"] + '"].attempt', node["instruction"])
            if node["type"] == "ai":
                target = nodes[node["on_success"]["transition"]]
                self.assertNotEqual(target["type"], "human_approval")
        self.assertEqual(verified, {n for n in nodes if n.startswith("ai-") and n != catalog.BIND})

    def test_bootstrap_rejects_modified_runtime_and_extra_files(self):
        text, packages = catalog.build()
        flow = yaml.safe_load(text)
        command = next(n for n in flow["nodes"] if n["id"] == "command-baseline")
        runner = next(k for k in packages if k.startswith(catalog.RUNNER))
        args = command["instruction"].splitlines()[-1].split()
        pin = args[4]
        self.assertEqual(args[5], runner)
        self.assertIn(".codex/skills/" + runner + "/launch.py", command["instruction"])
        with TemporaryDirectory() as tmp:
            package = Path(tmp).resolve()
            for name, content in packages[runner].items():
                (package / name).write_text(content)
            launch.check_package(package, pin)
            for name in ("extra.py", "bindings.json"):
                with self.subTest(name=name):
                    (package / name).write_text("wrong")
                    with self.assertRaisesRegex(SystemExit, "Unexpected planning runtime"):
                        launch.check_package(package, pin)
                    (package / name).unlink()
