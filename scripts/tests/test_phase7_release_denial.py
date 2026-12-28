"""Ensure a permissive listener or unrelated exit cannot pass the release test."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/run-release-denial.py"
FAKE = """
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
{condition}
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({{'mock': True, 'environment': 'sandbox'}}).encode())
HTTPServer(('127.0.0.1', int(os.environ['PORT'])), Handler).serve_forever()
"""


class ReleaseDenialHarnessTests(unittest.TestCase):
    def run_fake(self, condition, expected):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "fake.py"
            fake.write_text(FAKE.format(condition=condition))
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--", sys.executable, str(fake)],
                capture_output=True,
                text=True,
                check=False,
                timeout=45,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("sandbox mock=true: mock_ready", result.stdout)
            self.assertIn(expected, result.stderr)

    def test_rejects_unrelated_startup_failure(self):
        self.run_fake(
            "if os.environ['KRA_ENVIRONMENT'] == 'production': sys.exit('unrelated failure')",
            "Exit did not show",
        )

    def test_rejects_permissive_production_listener(self):
        self.run_fake("", "unexpectedly accepted")


if __name__ == "__main__":
    unittest.main()
