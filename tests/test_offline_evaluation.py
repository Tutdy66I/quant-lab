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

    def test_comparison_is_order_independent_and_keeps_provenance(self):
        records = [evaluation.record_evaluation(config) for config in (
            Config(2, 3), Config(1, 2), Config(2, 3, close_loss=0.01),
        )]
        self.assertEqual(len({r["result_sha256"] for r in records}), 2)
        result = evaluation.compare_evaluations(records)
        self.assertEqual(result, evaluation.compare_evaluations(list(reversed(records))))
        self.assertEqual(result["context"], {
            key: records[0]["spec"][key] for key in ("data", "engine", "window", "costs")
        })
        self.assertNotIn("config", result["context"])
        by_spec = {row["spec_sha256"]: row for row in result["evaluations"]}
        self.assertEqual(len(by_spec), 3)
        for record in records:
            row = by_spec[record["spec_sha256"]]
            self.assertEqual(row["config"], record["spec"]["config"])
            self.assertEqual(row["result_sha256"], record["result_sha256"])
            self.assertEqual(row["summary"], record["result"]["summary"])

    def test_comparison_demands_distinct_configs_and_identical_conditions(self):
        base = evaluation.record_evaluation()
        for group, changes in (
            ("window", {"end": 9}), ("costs", {"fee": 0}), ("costs", {"slippage": 0}),
        ):
            with self.subTest(group=group, changes=changes):
                other = evaluation.record_evaluation(Config(1, 2), **changes)
                self.assertEqual(other, evaluation.verify_evaluation(other))
                with self.assertRaisesRegex(ValueError, f"Record 2: incompatible {group}"):
                    evaluation.compare_evaluations([base, other])
        with self.assertRaisesRegex(ValueError, "duplicate strategy configuration"):
            evaluation.compare_evaluations([base, copy.deepcopy(base)])
        for records in ([], [base], [base] * 9):
            with self.subTest(count=len(records)):
                with self.assertRaisesRegex(ValueError, "requires 2 to 8"):
                    evaluation.compare_evaluations(records)

    def test_comparison_rejects_data_engine_model_and_result_changes(self):
        base = evaluation.record_evaluation()
        for key, part, changed, message in (
            ("data", "sha256", "0" * 64, "Synthetic data identity or fingerprint mismatch"),
            ("engine", "research.py", "0" * 64, "Engine source fingerprints mismatch"),
            ("costs", "model", "unknown", "Unsupported cost model"),
        ):
            with self.subTest(part=part, group=key):
                other = evaluation.record_evaluation(Config(1, 2))
                other["spec"][key][part] = changed
                other["spec_sha256"] = evaluation._digest(other["spec"])
                with self.assertRaisesRegex(ValueError, f"Record 2: {message}"):
                    evaluation.compare_evaluations([base, other])
        other = evaluation.record_evaluation(Config(1, 2))
        other["result"]["summary"]["fees_paid"] += 1
        other["result_sha256"] = evaluation._digest(other["result"])
        with self.assertRaisesRegex(ValueError, "Record 2: Replayed summary"):
            evaluation.compare_evaluations([base, other])

    def test_compare_cli_is_read_only_and_emits_no_partial_output(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = [Path(directory) / name for name in ("a.json", "b space.json")]
            for path, config in ((first, Config(2, 3)), (second, Config(1, 2))):
                path.write_text(json.dumps(evaluation.record_evaluation(config)), encoding="utf-8")
            before = {path: path.read_bytes() for path in (first, second)}
            forward = self.cli(directory, "compare", str(first), str(second))
            reverse = self.cli(directory, "compare", str(second), str(first))
            self.assertEqual(forward.returncode, 0, forward.stderr)
            self.assertEqual(reverse.returncode, 0, reverse.stderr)
            self.assertEqual(forward.stdout, reverse.stdout)
            self.assertEqual(len(json.loads(forward.stdout)["evaluations"]), 2)
            self.assertEqual({path: path.read_bytes() for path in before}, before)
            second.write_text('{"schema":1,"schema":2}', encoding="utf-8")
            failed = self.cli(directory, "compare", str(first), str(second))
            self.assertEqual(failed.returncode, 1)
            self.assertFalse(failed.stdout)
            self.assertIn("Record 2: Duplicate JSON field", failed.stderr)
            self.assertEqual(first.read_bytes(), before[first])

    def cli(self, directory, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "strategies.offline_evaluation", *args],
            cwd=directory, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"},
            capture_output=True, text=True,
        )
