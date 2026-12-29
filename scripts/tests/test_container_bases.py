import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "container_bases", ROOT / "scripts/validate-container-bases.py"
)
bases = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bases)


class BaseInventoryTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads((ROOT / "ops/container-base-lock.json").read_text())

    def test_valid(self):
        self.assertEqual(bases.validate(ROOT, self.record), 11)

    def test_removed_base_rejected(self):
        self.record["bases"].pop()
        with self.assertRaises(ValueError):
            bases.validate(ROOT, self.record)

    def test_mismatched_platform_rejected(self):
        self.record["bases"][0]["linux_amd64"]["manifest_digest"] = "sha256:" + "0" * 64
        with self.assertRaises(ValueError):
            bases.validate(ROOT, self.record)

    def test_duplicate_reference_rejected(self):
        self.record["bases"].append(copy.deepcopy(self.record["bases"][0]))
        with self.assertRaises(ValueError):
            bases.validate(ROOT, self.record)

    def test_unpinned_or_new_external_stage_rejected(self):
        for bad in ("FROM python:3.12-slim", "COPY --from=unknown /x /y"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                for name in bases.FILES:
                    p = root / name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text((ROOT / name).read_text())
                p = root / "server/Dockerfile"
                p.write_text(p.read_text() + "\n" + bad + "\n")
                with self.assertRaises(ValueError):
                    bases.validate(root, self.record)


if __name__ == "__main__":
    unittest.main()
