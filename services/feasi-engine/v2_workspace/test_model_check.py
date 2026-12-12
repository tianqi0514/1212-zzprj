"""No network, user data or supplied credentials are needed."""
from contextlib import redirect_stdout
from io import StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys
import types
import unittest

from . import model_check
from .jobs_model import Gateway


class OfflineModelChecks(unittest.TestCase):
    def test_default_never_reads_credentials_or_uses_sockets(self):
        out = StringIO()
        with patch.object(Gateway, "configured", side_effect=AssertionError), patch(
            "socket.getaddrinfo", side_effect=AssertionError
        ), patch("socket.socket.connect", side_effect=AssertionError), redirect_stdout(out):
            self.assertEqual(model_check.main([]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["live"], "待联调")
        self.assertFalse(report["network"])
        self.assertEqual(report["replay"]["write"]["usage"], "settled")
        self.assertEqual(report["replay"]["blind"]["status"], "reviewed")
        self.assertEqual(report["replay"]["malformed"]["usage"], "uncertain")
        self.assertEqual(report["replay"]["budget"]["calls"], 0)
        self.assertEqual(report["replay"]["denied"]["calls"], 0)
        self.assertNotIn("Authorization", str(report))

    def test_configured_local_count_never_requests_a_secret(self):
        class Settings(dict):
            def get(self, key, *default):
                if key.endswith("TOKEN"):
                    raise AssertionError
                return super().get(key, *default)

        pid = "d" * 32
        with TemporaryDirectory() as root:
            config = Settings(
                {
                    "FEASI_JOBS_" + k: v
                    for k, v in {
                        "ENABLED": "1",
                        "URL": "https://mock.invalid/v1/chat/completions",
                        "PROJECTS": pid,
                        "FAST_MODEL": "local-fast",
                        "STRONG_MODEL": "local-strong",
                        "FAST_TOKENIZER": root,
                        "STRONG_TOKENIZER": root,
                        "TOTAL": "80000",
                        "PROJECT": "60000",
                        "STRONG": "30000",
                        "JOB": "30000",
                        "SINCE": "0",
                    }.items()
                }
            )

            class Loader:
                @staticmethod
                def from_pretrained(root, *, local_files_only, trust_remote_code):
                    if not local_files_only or trust_remote_code:
                        raise AssertionError
                    return model_check.Template()

            tokenizer = Loader
            with patch.dict(
                sys.modules, {"transformers": types.SimpleNamespace(AutoTokenizer=tokenizer)}
            ), patch.object(Gateway, "complete", side_effect=AssertionError):
                result = model_check.check_local(pid, config)
                self.assertEqual(set(result), {"fast", "strong"})
                self.assertTrue(all(v["reserved"] == 6300 for v in result.values()))
                for name, val in (
                    ("ENABLED", "0"),
                    ("PROJECTS", "*"),
                    ("PROJECTS", "a" * 32),
                    ("JOB", "42"),
                    ("STRONG", "0"),
                    ("SINCE", "99999999999"),
                    ("URL", "http://mock.invalid/v1"),
                    ("STRONG_TOKENIZER", "relative"),
                ):
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        model_check.check_local(pid, {**config, "FEASI_JOBS_" + name: val})

    def test_disabled_explicit_check_blocks_and_redacts(self):
        out = StringIO()
        with patch.object(model_check, "replay", return_value={}), patch.object(
            model_check, "check_local", side_effect=ValueError("not-in-report")
        ), redirect_stdout(out):
            self.assertEqual(model_check.main(["--check-local", "d" * 32]), 2)
        self.assertNotIn("not-in-report", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["live"], "待联调")
