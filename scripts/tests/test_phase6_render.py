"""Static isolation and secret-handling acceptance, never Docker execution."""

import importlib.util
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "phase6_render", ROOT / "scripts/render-phase6-sandbox.py"
)
module = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(module)
REV = "1" * 40


class Isolation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="phase6-render-test-")
        self.root = Path(self.temp.name)
        self.out = self.root / "instance"
        module.render(self.out, "test-one", REV, 23000, list(module.RUNTIMES))

    def tearDown(self):
        self.temp.cleanup()

    def alter(self, filename, change):
        path = self.out / filename
        doc = json.loads(path.read_text())
        change(doc)
        path.write_text(json.dumps(doc))
        with self.assertRaises((ValueError, KeyError, TypeError)):
            module.verify(self.out)

    def test_complete_private_bundle(self):
        self.assertEqual(module.verify(self.out), 9)
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o700)
        for path in self.out.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_two_isolated_instances_and_independent_keys(self):
        other = self.root / "other"
        module.render(other, "test-two", REV, 24000, list(module.RUNTIMES))
        a = json.loads((self.out / "compose.mock.json").read_text())
        b = json.loads((other / "compose.mock.json").read_text())
        self.assertNotEqual(a["name"], b["name"])
        for runtime in module.RUNTIMES:
            self.assertNotEqual(
                a["services"][runtime]["ports"], b["services"][runtime]["ports"]
            )
            self.assertNotEqual(
                (self.out / f"{runtime}.env").read_text(),
                (other / f"{runtime}.env").read_text(),
            )
        # All nine key values are distinct within each deployment bundle.
        self.assertEqual(module.verify(other), 9)

    def test_refuse_existing_output(self):
        with self.assertRaises(ValueError):
            module.render(self.out, "test-one", REV, 23000, ["python"])

    def test_reject_properties(self):
        for kw in (
            {"instance": "production/service"},
            {"revision": "main"},
            {"base_port": 443},
            {"names": ["go", "go"]},
            {"names": ["unknown"]},
        ):
            args = {
                "output": self.root / "invalid",
                "instance": "test-ok",
                "revision": REV,
                "base_port": 25000,
                "names": ["go"],
            }
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                module.render(**{**args, **kw})

    def test_reject_source_checkout_output(self):
        with self.assertRaises(ValueError):
            module.render(ROOT / "test-no-create", "test-one", REV, 23000, ["python"])

    def test_no_inherited_provider_credentials(self):
        other = self.root / "secret-test"
        with patch.dict(
            "os.environ",
            {
                "KRA_PIN_CONSUMER_KEY": "fixture-should-not-copy",
                "KRA_ENVIRONMENT": "production",
                "KRA_MOCK": "false",
                "KRA_SERVICE_PATHS_JSON": "unsafe",
            },
        ):
            module.render(other, "test-three", REV, 25000, ["python"])
        self.assertNotIn("fixture-should-not-copy", (other / "python.env").read_text())
        self.assertEqual(module.verify(other), 1)

    def test_public_binding_rejected(self):
        self.alter(
            "compose.mock.json",
            lambda d: d["services"]["go"].update(ports=["0.0.0.0:23001:8000"]),
        )

    def test_external_network_rejected(self):
        self.alter(
            "compose.mock.json",
            lambda d: d["networks"]["isolated"].update(internal=False),
        )

    def test_host_network_rejected(self):
        self.alter(
            "compose.mock.json",
            lambda d: d["services"]["python"].update(network_mode="host"),
        )

    def test_root_rejected(self):
        self.alter(
            "compose.mock.json", lambda d: d["services"]["dotnet"].update(user="0:0")
        )

    def test_writable_container_rejected(self):
        self.alter(
            "compose.mock.json", lambda d: d["services"]["ruby"].update(read_only=False)
        )

    def test_host_mount_rejected(self):
        self.alter(
            "compose.mock.json",
            lambda d: d["services"]["java"].update(
                volumes=["/var/run/docker.sock:/var/run/docker.sock"]
            ),
        )

    def test_privileged_container_rejected(self):
        self.alter(
            "compose.mock.json", lambda d: d["services"]["php"].update(privileged=True)
        )

    def test_pull_rejected(self):
        self.alter(
            "compose.mock.json",
            lambda d: d["services"]["rust"].update(pull_policy="always"),
        )

    def test_missing_scan_evidence_cannot_be_overridden(self):
        self.alter("rehearsal.json", lambda d: d.update(deploy_allowed=True))

    def test_provider_gate_cannot_be_overridden(self):
        self.alter("rehearsal.json", lambda d: d.update(provider_calls_allowed=True))

    def test_reject_provider_secret(self):
        p = self.out / "go.env"
        p.write_text(
            p.read_text().replace(
                "KRA_PIN_CONSUMER_KEY=\n", "KRA_PIN_CONSUMER_KEY=fixture-forbidden\n"
            )
        )
        with self.assertRaises(ValueError):
            module.verify(self.out)

    def test_reject_live_env(self):
        p = self.out / "go.env"
        p.write_text(p.read_text().replace("KRA_MOCK=true", "KRA_MOCK=false"))
        with self.assertRaises(ValueError):
            module.verify(self.out)

    def test_reject_duplicate_env(self):
        p = self.out / "go.env"
        p.write_text(p.read_text() + "KRA_MOCK=false\n")
        with self.assertRaises(ValueError):
            module.verify(self.out)

    def test_reject_overpermissive_file(self):
        (self.out / "python.env").chmod(0o644)
        with self.assertRaises(ValueError):
            module.verify(self.out)

    def test_reject_symlink(self):
        p = self.out / "ruby.env"
        p.unlink()
        p.symlink_to(self.out / "go.env")
        with self.assertRaises(ValueError):
            module.verify(self.out)

    def test_reject_unexpected_files(self):
        (self.out / "override.env").write_text("KRA_MOCK=false")
        with self.assertRaises(ValueError):
            module.verify(self.out)


if __name__ == "__main__":
    unittest.main()
