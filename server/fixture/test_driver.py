"""Unit checks for the native test-only Python fixture driver; no sockets."""

import unittest

from phase3_driver import PostgresFixtureDriver, strict_json


class ValidationTests(unittest.TestCase):
    def test_config(self):
        env = {
            "KRA_PHASE3_FIXTURE": "1",
            "KRA_PHASE3_HOST": "127.0.0.1",
            "KRA_PHASE3_PORT": "12345",
            "KRA_PHASE3_DATABASE": "kra_phase3_fixture",
            "KRA_PHASE3_USER": "fixture_dispatch_login",
            "KRA_PHASE3_PASSWORD": "fixture-value",
        }
        PostgresFixtureDriver(env)
        for key, value in [
            ("KRA_PHASE3_FIXTURE", "0"),
            ("KRA_PHASE3_HOST", "example.invalid"),
            ("KRA_PHASE3_PORT", "65536"),
            ("KRA_PHASE3_DATABASE", "postgres"),
            ("KRA_PHASE3_USER", "other"),
            ("KRA_PHASE3_PASSWORD", ""),
            ("PGHOST", "127.0.0.1"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                PostgresFixtureDriver({**env, key: value})

    def test_malformed_documents(self):
        for data in (
            b'{"action":"dispatch","actio\\u006e":"finish"}',
            b"null",
            b"{}",
            b"[0]",
            b"\xff",
            b"0" * 8193,
        ):
            with self.subTest(data=data[:20]), self.assertRaises(ValueError):
                strict_json(data)


if __name__ == "__main__":
    unittest.main()
