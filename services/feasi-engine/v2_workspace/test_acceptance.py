"""Guard the runner itself; the full browser and Word scenarios run via -m v2_workspace.acceptance."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import acceptance as runner


class AcceptanceRunnerTests(unittest.TestCase):
    def test_complete_matrix_and_strict_schema(self):
        suite = deepcopy(runner.test_packs.SUITE)
        runner.validate_suite(suite)
        self.assertEqual(
            {c["action"] for c in suite["cases"]},
            runner.FLOW | runner.WORD | runner.BROWSER | set(runner.FUNCTIONS),
        )
        self.assertEqual(len(runner.PROBES), 6)
        for change in ({"expect": {}}, {"phase": "full"}, {"id": suite["cases"][1]["id"]}):
            bad = deepcopy(suite)
            bad["cases"][0].update(change)
            with self.assertRaises(ValueError):
                runner.validate_suite(bad)

    def test_unknown_is_not_missing_and_types_are_preserved(self):
        result = runner.compare(
            {"x": None, "y": 0, "z": [1, 2]}, dict(x=None, y=False, z=[True, 2], absent=None)
        )
        self.assertEqual(result, dict(x="ok", y="mismatch", z="mismatch", absent="missing"))

    def test_action_uses_input_and_never_an_answer_lookup(self):
        case = {"id": "Q90", "action": "calculate", "input": {"classes": 42}, "expect": {"seats": 1800}}

        def evaluate():
            return runner.measure(case, lambda: runner.dispatch(case, {}, None))

        row = evaluate()
        self.assertEqual(row["observed"], {"seats": 2100})
        self.assertEqual(row["status"], "FAIL")
        case["expect"]["seats"] = 2100
        self.assertEqual(evaluate()["status"], "PASS")

    def test_failures_and_missing_environment_remain_visible(self):
        case = next(c for c in runner.test_packs.SUITE["cases"] if c["action"] == "switch_session")
        with TemporaryDirectory() as d, patch.object(runner, "PLUGIN", Path(d)):
            browser = runner.browser_cases([case])
        blocked = runner.measure(case, lambda: runner.dispatch(case, browser, None))
        self.assertEqual(blocked["status"], "BLOCKED")
        failed = runner.measure(case, lambda: 1 / 0)
        self.assertEqual(failed["status"], "FAIL")
        self.assertIn("ZeroDivisionError", failed["evidence"]["reason"])
        for row in [blocked, failed]:
            report = dict(summary=runner.summarize([row]), cases=[row])
            with patch.object(runner, "run", return_value=report), redirect_stdout(StringIO()):
                self.assertNotEqual(runner.main([]), 0)

    def test_output_must_be_external_empty_and_private(self):
        with self.assertRaises(ValueError):
            runner.prepare(runner.ROOT / "artifacts")
        with TemporaryDirectory() as d:
            p = runner.prepare(Path(d) / "report")
            self.assertEqual(p.stat().st_mode & 0o077, 0)
            p.chmod(0o755)
            with self.assertRaises(ValueError):
                runner.prepare(p)
            p.chmod(0o700)
            (p / "evidence").touch()
            with self.assertRaises(ValueError):
                runner.prepare(p)


if __name__ == "__main__":
    unittest.main()
