import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from strategies import offline_evaluation as evaluation
from strategies.research import Config


ROOT = Path(__file__).resolve().parents[1]


class OfflineEvaluationTests(unittest.TestCase):
    def test_pinned_synthetic_data_and_result_are_reproducible(self):
        record = evaluation.record_evaluation()
        self.assertEqual(record, evaluation.record_evaluation())
        self.assertEqual(record, evaluation.verify_evaluation(record))
        self.assertEqual(record["spec"]["data"]["sha256"],
                         "ff19fec0f0aa5b2c9a8cbea18dd61fb6dd508a5c6e5b50549bdd8774fa33f123")
        self.assertEqual(record["result_sha256"],
                         "c2ba50d0a35b8b763928048cf9f20c3e2254451b059a11bf3e0b3b26ac5672fc")
        self.assertEqual(len(record["result"]["trades"]), 2)

    def test_replay_uses_recorded_configuration_window_and_costs_not_defaults(self):
        config = Config(1, 2, close_loss=0.10, max_daily_vol=0.5, vol_window=3)
        record = evaluation.record_evaluation(config, start=5, end=9, fee=0, slippage=0.1)
        self.assertEqual(record, evaluation.verify_evaluation(record))
        self.assertNotEqual(record["result_sha256"], evaluation.record_evaluation()["result_sha256"])
        self.assertEqual(record["spec"]["window"], {"start": 5, "end": 9})
        self.assertEqual(record["spec"]["costs"]["fee"], 0)
        self.assertEqual(record["result"]["summary"]["days"], 4)

    def test_fingerprint_or_model_mismatch_is_rejected_even_if_spec_is_rehashed(self):
        changes = (
            ("data", "sha256", "0" * 64, "data identity or fingerprint mismatch"),
            ("engine", "execution.py", "0" * 64, "Engine source fingerprints mismatch"),
            ("costs", "model", "other", "Unsupported cost model"),
        )
        for group, key, changed, message in changes:
            with self.subTest(field=key):
                record = evaluation.record_evaluation()
                record["spec"][group][key] = changed
                record["spec_sha256"] = evaluation._digest(record["spec"])
                with self.assertRaisesRegex(ValueError, message):
                    evaluation.verify_evaluation(record)

    def test_changed_config_window_or_fee_invalidates_specification(self):
        for group, key, value in (("config", "fast", 1), ("window", "end", 5), ("costs", "fee", 0.2)):
            with self.subTest(field=key):
                record = evaluation.record_evaluation()
                record["spec"][group][key] = value
                with self.assertRaisesRegex(ValueError, "specification fingerprint mismatch"):
                    evaluation.verify_evaluation(record)

    def test_changed_result_is_rejected_even_if_result_is_rehashed(self):
        original = evaluation.record_evaluation()
        record = copy.deepcopy(original)
        record["result"]["equity"][-1] += 1
        with self.assertRaisesRegex(ValueError, "Stored result fingerprint mismatch"):
            evaluation.verify_evaluation(record)
        record["result_sha256"] = evaluation._digest(record["result"])
        with self.assertRaisesRegex(ValueError, "differ from the stored result"):
            evaluation.verify_evaluation(record)
        self.assertEqual(evaluation.verify_evaluation(original), original)

    def test_cli_creates_new_file_verifies_read_only_and_rejects_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evaluation with spaces.json"
            first = self.cli(directory, "record", "--output", str(path), "--fee", "0")
            self.assertEqual(first.returncode, 0, first.stderr)
            content = path.read_bytes()
            self.assertEqual(json.loads(content)["spec"]["costs"]["fee"], 0)
            self.assertEqual(self.cli(directory, "verify", str(path)).returncode, 0)
            self.assertEqual(self.cli(directory, "record", "--output", str(path)).returncode, 1)
            self.assertEqual(path.read_bytes(), content)
            invalid = Path(directory) / "invalid.json"
            bad = self.cli(directory, "record", "--output", str(invalid), "--slippage", "nan")
            self.assertEqual(bad.returncode, 1)
            self.assertFalse(invalid.exists())

    def test_cli_rejects_ambiguous_or_oversized_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evaluation.json"
            for payload, message in (
                (b'{"schema":1,"schema":2}', "Duplicate JSON field"),
                (b'{"result":NaN}', "Non-finite JSON number"),
                (b" " * (evaluation.RECORD_LIMIT + 1), "record is too large"),
            ):
                with self.subTest(message=message):
                    path.write_bytes(payload)
                    result = self.cli(directory, "verify", str(path))
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(path.read_bytes(), payload)

    def cli(self, directory, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "strategies.offline_evaluation", *args],
            cwd=directory, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"},
            capture_output=True, text=True,
        )
