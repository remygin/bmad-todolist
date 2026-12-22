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
            attempts = {"command-baseline": 1, "command-check-tickets": 1, "decision": "rework"}
            for node, name, data in [
                ("command-baseline", "baseline", dict(initiative=folder.name, files=snapshot, completed={})),
                ("command-check-tickets", "tree", dict(stories=[str(path.relative_to(root))], files=snapshot,
                                                        new=[["epic-test", 1]])),
            ]:
                out = root / node / "attempt-1"
                out.mkdir(parents=True)
                (out / (name + ".json")).write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "Approval"):
                verify.run("approve", root, attempts)
            attempts["decision"] = "approve"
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
