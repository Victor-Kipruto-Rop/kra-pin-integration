"""Offline verifier regressions. All Docker and scanner responses here are fixtures."""

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "local_images", ROOT / "scripts/verify-local-images.py"
)
v = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(v)
IID = "sha256:" + "f" * 64


class Verifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # main carries the verifier. The workflow, locks and fixtures belong to PR 24.
        source = tempfile.TemporaryDirectory()
        cls.addClassCleanup(source.cleanup)
        cls.source = Path(source.name)
        archive = subprocess.run(
            ["git", "--no-replace-objects", "archive", "--format=tar", v.HEAD],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
        if archive.returncode:
            raise RuntimeError(
                "PR 24 fixtures unavailable. Fetch the pinned commit first with "
                "git fetch origin refs/pull/24/head"
            )
        subprocess.run(
            ["tar", "-xf", "-", "-C", cls.source], input=archive.stdout, check=True
        )

    def setUp(self):
        self.plan = v.plan(self.source)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.state = Path(d.name)
        self.images = {}
        self.builds = []
        self.scans = []
        self.probes = []
        self.native = []
        self.removed = []
        self.risk = None
        self.tools = {"databases": {}, "verifier_sha256": "stub"}

    def test_matrix_and_versions(self):
        self.assertEqual(len(self.plan), 14)
        self.assertEqual(sum(t["kind"] == "final" for t in self.plan.values()), 9)
        self.assertEqual(self.plan["rust-builder"]["target"], "builder")
        self.assertEqual(
            self.plan["java-builder"]["floors"]["login"], "1:4.13+dfsg1-4ubuntu3.4"
        )
        self.assertEqual(
            self.plan["python-final"]["floors"]["sqlite-libs"], "3.54.1-r1"
        )
        pkgs, _ = v.report_summary(
            {
                "Metadata": {"ImageID": IID},
                "Results": [
                    {
                        "Class": "os-pkgs",
                        "Packages": [
                            {
                                "Name": "passwd",
                                "Epoch": 1,
                                "Version": "4.17.4",
                                "Release": "2ubuntu3.2",
                            }
                        ],
                    }
                ],
            },
            IID,
        )
        self.assertEqual(pkgs["passwd"], "1:4.17.4-2ubuntu3.2")

    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            v.report_summary({"Metadata": {"ImageID": IID}, "Results": []}, IID)
        with self.assertRaises(ValueError):
            v.denied("1", b"no file")
        with self.assertRaises(ValueError):
            v.denied("0", b"production is gated")
        with self.assertRaises(ValueError):
            v.fresh(
                {
                    "UpdatedAt": "2020-01-01T00:00:00Z",
                    "NextUpdate": "2020-01-02T00:00:00Z",
                }
            )
        with (
            patch.object(v, "out", return_value=IID + " linux/arm64"),
            self.assertRaises(ValueError),
        ):
            v.inspect("test")

    def test_dpkg_native_comparison(self):
        (self.state / "status").write_text(
            "Package: libc6\nStatus: install ok installed\nArchitecture: amd64\n"
            "Version: 2.43-2ubuntu2.7\nMaintainer: Test <test@example.invalid>\n"
            "Description: Synthetic package database\n\n"
        )
        for minimum, verdict in [
            ("2.43-2ubuntu2.7", "pass"),
            ("2.43-2ubuntu2.8", "fail"),
        ]:
            result = v.out(
                "/bin/sh",
                "-c",
                v.CHECK_FLOOR,
                "check",
                "dpkg",
                "libc6",
                minimum,
                extra={"DPKG_ADMINDIR": str(self.state)},
            )
            self.assertEqual(result.split()[-1], verdict)

    def fake(self, argv, **kw):
        a = list(map(str, argv))

        def value(flag):
            return a[a.index(flag) + 1]

        def reply(data="", rc=0, stderr=b""):
            return subprocess.CompletedProcess(a, rc, data.encode(), stderr)

        self.assertNotIn("--push", a)
        self.assertNotIn("--ignore-unfixed", a)
        if a[:3] == ["docker", "buildx", "build"]:
            for item in ("--pull", "--load", "linux/amd64"):
                self.assertIn(item, a)
            tag = value("--tag")
            key = tag.split(":")[0][4:]
            self.assertEqual(
                value("--target") if "--target" in a else "", self.plan[key]["target"]
            )
            self.assertEqual(a[-1], str(self.source / self.plan[key]["context"]))
            self.images[tag] = "sha256:" + hashlib.sha256(tag.encode()).hexdigest()
            self.builds.append(key)
            return reply()
        if a[:3] == ["docker", "image", "inspect"]:
            return reply(self.images.get(a[-1], a[-1]) + " linux/amd64")
        if a[1] == "image" and "trivy" in a[0]:
            self.assertEqual(value("--image-src"), "docker")
            self.assertEqual(value("--pkg-types"), "os,library")
            tag = a[-1]
            key = tag.split(":")[0][4:]
            packages = [
                {"Name": k, "Version": val}
                for k, val in self.plan[key]["floors"].items()
            ]
            row = {
                "Class": "os-pkgs",
                "Packages": packages or [{"Name": "sample", "Version": "1"}],
            }
            report = {"Metadata": {"ImageID": self.images[tag]}, "Results": [row]}
            if value("--scanners") == "vuln":
                self.scans.append(key)
                self.assertIn("--list-all-pkgs", a)
                if self.risk == "id":
                    report["Metadata"]["ImageID"] = IID
                if self.risk == "critical":
                    row["Vulnerabilities"] = [{"Severity": "CRITICAL"}]
                v.write(Path(value("--output")), report)
                return reply()
            self.assertEqual(value("--scanners"), "vuln,secret")
            self.assertEqual(value("--severity"), "HIGH,CRITICAL")
            self.assertNotIn("--output", a)
            if self.risk == "error":
                return reply("", 1)
            if self.risk == "secret":
                row["Secrets"] = [{"Match": "RAW_SECRET_NEVER_SAVE"}]
                return reply(json.dumps(report), 42)
            return reply(json.dumps(report))
        if a[1] == "convert":
            iid = v.read(Path(a[-1]))["Metadata"]["ImageID"]
            v.write(
                Path(value("--output")),
                {
                    "bomFormat": "CycloneDX",
                    "components": [{}],
                    "metadata": {
                        "component": {
                            "properties": [
                                {
                                    "name": "aquasecurity:trivy:ImageID",
                                    "value": IID if self.risk == "bom" else iid,
                                }
                            ]
                        }
                    },
                },
            )
            return reply()
        if a[:2] == ["docker", "run"]:
            self.assertIn("never", a)
            self.assertNotIn("-p", a)
            self.assertNotIn("--publish", a)
            if value("--network").startswith("container:"):
                self.probes.append(kw["input"])
                if self.risk == "smoke":
                    return reply("", 1)
                if b"\ndenial=True\n" in kw["input"]:
                    return reply("http_configuration_rejected")
                n = 76 if b"\nlegacy=True\n" in kw["input"] else 74
                return reply(
                    f"Common mock catalog contract passed: 22 services, {n} checks, zero provider calls"
                )
            self.assertEqual(value("--network"), "none")
            if a[-2] == "artifact":
                return reply("a" * 64 + "  " + a[-1])
            if "--entrypoint" in a:
                self.native.append(a[-2])
                return reply(a[-1] + (" fail" if self.risk == "floor" else " pass"))
            self.assertEqual(kw["env"]["KRA_PIN_CONSUMER_KEY"], "")
            self.assertNotIn(kw["env"]["PROXY_API_KEYS"], a)
            return reply("a" * 64)
        if a[1] == "wait":
            return reply("1")
        if a[1] == "logs":
            return reply(stderr=b"Production is gated")
        if a[1] == "rm":
            self.removed.append(a[-1])
            return reply()
        raise AssertionError(a[:3])

    def simulate(self, only=None, rebuild=False):
        args = argparse.Namespace(only=only, plan=False, prepare=False, rebuild=rebuild)
        with (
            patch.object(v, "snapshot"),
            patch.object(v, "docker_setup", return_value="local"),
            patch.object(v, "prepare", return_value=self.tools),
            patch.object(v.sp, "run", side_effect=self.fake),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return v.execute(args, self.source, self.state)

    def test_all_then_resume(self):
        self.assertEqual(self.simulate(), 0)
        self.assertEqual(len(self.removed), 27)
        self.assertEqual(len(self.probes), 11)
        self.assertEqual(len(self.native), 41)
        self.assertEqual(self.simulate(), 0)
        self.assertEqual(len(self.builds), 14)
        self.assertEqual(len(self.scans), 14)
        summary = v.read(self.state / "summary.json")
        self.assertIs(summary["release_allowed"], False)
        self.assertTrue(all(row["resumed"] for row in summary["targets"].values()))

    def test_partial_tamper_retag_and_rebuild(self):
        key = "python-final"
        self.assertEqual(self.simulate([key]), 1)
        dest = self.state / "evidence" / key
        (dest / "sbom.cdx.json").unlink()
        self.assertEqual(self.simulate([key]), 1)
        (dest / "patches.json").write_text("[]")
        self.simulate([key])
        self.tools["verifier_sha256"] = "different"
        self.simulate([key])
        self.assertEqual(len(self.scans), 4)
        self.assertEqual(len(self.builds), 1)
        self.images[next(iter(self.images))] = IID
        self.simulate([key])
        self.simulate([key], True)
        self.assertEqual(len(self.builds), 3)

    def test_gate_failure_retains_evidence_then_recovers(self):
        self.risk = "secret"
        self.assertEqual(self.simulate(), 1)
        self.assertEqual(len(self.scans), 14)
        for path in self.state.rglob("*.json"):
            self.assertNotIn(b"RAW_SECRET_NEVER_SAVE", path.read_bytes())
        self.assertTrue((self.state / "evidence/java-builder/sbom.cdx.json").exists())
        self.risk = None
        self.assertEqual(self.simulate(), 0)
        self.assertEqual(len(self.builds), 14)
        self.assertEqual(len(self.scans), 28)

    def test_no_false_success(self):
        for risk in ("id", "bom", "critical", "floor", "error", "smoke"):
            with self.subTest(risk=risk):
                self.risk = risk
                self.simulate(["python-final"])
                result = v.read(self.state / "summary.json")["targets"]["python-final"]
                self.assertEqual(result["status"], "failed")
        self.assertEqual(len(self.removed), 16)


if __name__ == "__main__":
    unittest.main()
