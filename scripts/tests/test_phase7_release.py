"""Release template is not an approval or an executable configuration."""

import copy
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/validate-phase7-release.py"
SPEC = importlib.util.spec_from_file_location("phase7_release", SCRIPT)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseRecordTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads((ROOT / "ops/phase7-release.example.json").read_text())

    def test_blocked_template(self):
        release.validate(self.record)

    def test_no_self_approval(self):
        for value in (True, "false", 0, None):
            with self.subTest(value=value):
                record = copy.deepcopy(self.record)
                record["release_allowed"] = value
                with self.assertRaises(ValueError):
                    release.validate(record)

    def test_gate_cannot_be_claimed_or_removed(self):
        for gate in release.GATES:
            for remove in (True, False):
                record = copy.deepcopy(self.record)
                if remove:
                    del record["gate_evidence"][gate]
                else:
                    record["gate_evidence"][gate] = True
                with (
                    self.subTest(gate=gate, remove=remove),
                    self.assertRaises(ValueError),
                ):
                    release.validate(record)

    def test_no_fake_image_evidence(self):
        for runtime in release.RUNTIMES:
            for field in release.IMAGE_FIELDS:
                record = copy.deepcopy(self.record)
                record["images"][runtime][field] = "placeholder"
                with (
                    self.subTest(runtime=runtime, field=field),
                    self.assertRaises(ValueError),
                ):
                    release.validate(record)
            record = copy.deepcopy(self.record)
            del record["images"][runtime]
            with self.assertRaises(ValueError):
                release.validate(record)

    def test_approval_lists_and_unknown_fields(self):
        for field in (
            "approved_service_ids",
            "approved_oscu_operation_ids",
            "unexpected",
        ):
            record = copy.deepcopy(self.record)
            record[field] = ["placeholder"]
            with self.assertRaises(ValueError):
                release.validate(record)

        for field, value in (
            ("schema_version", True),
            ("schema_version", 2),
            ("candidate_commit", "placeholder"),
            ("reviewed_base_commit", "placeholder"),
            ("rollout_plan_evidence", "placeholder"),
            ("rollback_rehearsal_evidence", "placeholder"),
        ):
            record = copy.deepcopy(self.record)
            record[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                release.validate(record)

    def test_duplicate_fields_rejected(self):
        with self.assertRaises(ValueError):
            json.loads(
                '{"release_allowed":true,"release_allowed":false}',
                object_pairs_hook=release.unique_object,
            )

    def test_required_release_fails(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--require-release"],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("BLOCKED:", result.stderr)


if __name__ == "__main__":
    unittest.main()
