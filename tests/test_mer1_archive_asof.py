"""MER-1 synthetic requirements check for the existing point-in-time ledger."""
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from research import archive_normalizer as normalizer
from research import archive_observer as observer


DATE = "2026-01-01"
METRICS = f"BTCUSDT-metrics-{DATE}.zip"
CLOSE = "2026-01-01T00:05:00+00:00"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def fixture_zip(value):
    csv = ",".join(normalizer.METRICS) + f"\n{DATE} 00:00:00,BTCUSDT,1,2,3,4,5,{value}\n"
    output = io.BytesIO()
    member = zipfile.ZipInfo(METRICS.removesuffix(".zip") + ".csv")
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(member, csv)
    return output.getvalue()


class SyntheticAsOfTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.root = self.tmp / "observer"
        self.time = datetime(2026, 1, 2, tzinfo=timezone.utc)
        self.blob = fixture_zip("100")
        registry = self.tmp / "registry"
        registry.mkdir()
        # Deliberately scoped to the exact original synthetic bytes. This is
        # not a new semantic approval for exchange data or a revised version.
        contract = [{
            "date": DATE, "offset_minutes": 0, "id": "synthetic",
            "verified_at_utc": "2026-01-01T12:00:00+00:00",
            "sources": [{"file": METRICS, "zip_sha256": digest(self.blob)}],
        }]
        encoded = json.dumps(contract).encode("utf-8")
        (registry / "contracts.json").write_bytes(encoded)
        (registry / "manifest.json").write_text(json.dumps({
            "files": {"contracts.json": digest(encoded)},
        }), encoding="utf-8")
        scope = patch.object(observer, "CONTRACT_ROOT", registry)
        scope.start()
        self.addCleanup(scope.stop)

    def clock(self):
        self.time += timedelta(seconds=1)
        return self.time

    def fake_fetch(self, url, _headers):
        name = url.rsplit("/", 1)[-1]
        if url == observer.TERMS:
            return 200, observer.APPROVED_TERMS.read_bytes(), {}, url
        if name == METRICS:
            return 200, self.blob, {}, url
        if name == METRICS + ".CHECKSUM":
            return 200, f"{digest(self.blob)}  {METRICS}\n".encode("ascii"), {}, url
        return 404, b"", {}, url

    def record(self, *, refresh=False):
        return observer.collect(self.root, DATE, DATE, refresh=refresh,
                                fetcher=self.fake_fetch, clock=self.clock)

    def test_backfilled_bar_is_not_visible_even_after_receipt_until_commit(self):
        receipt = self.record()
        self.assertIsNone(receipt["stop_reason"])
        # Seven objects plus start/config/finish bookkeeping at one-second
        # steps. Independent clock expectations, not timestamps from replay.
        first_observed = "2026-01-02T00:00:07+00:00"
        before_commit = "2026-01-02T00:00:17+00:00"
        committed = "2026-01-02T00:00:18+00:00"
        for cutoff in (CLOSE, first_observed, before_commit):
            with self.subTest(cutoff=cutoff):
                view = observer.snapshot(self.root, DATE, cutoff)
                self.assertEqual(view["accepted"], [])
                self.assertEqual(view["runs_visible"], 0)
                self.assertIsNone(view["ledger_head_sha256"])

        view = observer.snapshot(self.root, DATE, committed)
        self.assertEqual(view["ledger_head_sha256"], receipt["run_sha256"])
        self.assertEqual(view["accepted_taker_windows"], 1)
        row, = view["accepted"]
        self.assertEqual((row["value"], row["event_time_utc"],
                          row["first_observed_at_utc"], row["research_available_at_utc"],
                          row["published_at_utc"]),
                         ("100", CLOSE, first_observed, committed, None))

    def test_future_revision_cannot_change_historical_export_or_admit_new_bytes(self):
        self.assertIsNone(self.record()["stop_reason"])
        as_of = "2026-01-02T00:00:18+00:00"
        initial = self.tmp / "initial"
        observer.export_snapshot(self.root, DATE, initial, as_of)
        self.time = datetime(2026, 1, 2, 0, 4, tzinfo=timezone.utc)
        self.blob = fixture_zip("110")
        self.assertIsNone(self.record(refresh=True)["stop_reason"])
        later = observer.snapshot(self.root, DATE)
        self.assertEqual(later["archives"][0]["sha256"], digest(self.blob))
        self.assertEqual(len(later["revisions"]), 2)
        self.assertEqual(later["accepted"], [])  # no approval for new bytes

        # Even a subsequently verified checksum for structurally unusable
        # publisher bytes must not revise the historical decision. This is
        # distinct from local ledger corruption, which must still fail closed.
        self.blob = b"not a ZIP"
        self.assertEqual(self.record(refresh=True)["stop_reason"], "publisher_integrity_failure")
        replayed = self.tmp / "replayed"
        observer.export_snapshot(self.root, DATE, replayed, as_of)
        for name in ("summary.json", "accepted.jsonl", "manifest.json"):
            with self.subTest(name=name):
                self.assertEqual(digest((replayed / name).read_bytes()),
                                 digest((initial / name).read_bytes()))
        rows = (replayed / "accepted.jsonl").read_text(encoding="utf-8").splitlines()
        row, = map(json.loads, rows)
        self.assertEqual(row["value"], "100")
        self.assertEqual(row["source_version_sha256"], digest(fixture_zip("100")))
        self.assertEqual(observer.verify_snapshot(self.root, initial)["verified_snapshot_files"], 3)
