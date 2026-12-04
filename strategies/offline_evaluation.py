"""Record, replay, and compare synthetic evaluations with the existing offline engine."""

import argparse
from dataclasses import asdict, fields
import hashlib
import json
from pathlib import Path
import sys

from strategies.execution import FEE, SLIPPAGE
from strategies.market_data import Candle
from strategies.research import Config, run_backtest


SCHEMA = 1
DATA_ID = "synthetic-ma-round-trip-v1"
COST_MODEL = "next-open-adverse-slippage-and-per-side-fee-v1"
ENGINE_FILES = ("execution.py", "market_data.py", "research.py")
RECORD_LIMIT = 128 * 1024
COMPARISON_SCHEMA = 1
COMPARISON_LIMIT = 8
COMPARISON_FIELDS = ("data", "engine", "window", "costs")
# All prices are authored test values, not historical market data.
SYNTHETIC_PRICES = (
    (100, 100), (100, 100), (100, 100), (110, 120), (150, 120),
    (110, 80), (90, 80), (80, 80), (100, 120), (110, 120),
)


def _canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _same(left, right):
    return _canonical(left) == _canonical(right)


def _fixture():
    return [
        Candle(1704067200 + i * 86400, opening, max(opening, close), min(opening, close), close)
        for i, (opening, close) in enumerate(SYNTHETIC_PRICES)
    ]


def _input_info(candles):
    return {
        "id": DATA_ID,
        "rows": len(candles),
        "sha256": _digest([asdict(candle) for candle in candles]),
    }


def _engine_info():
    directory = Path(__file__).resolve().parent
    return {
        name: hashlib.sha256((directory / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for name in ENGINE_FILES
    }


def _object(value, keys, name):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError(f"Invalid {name} fields")
    return value


def _config(values):
    _object(values, (field.name for field in fields(Config)), "strategy configuration")
    for field in ("fast", "slow", "vol_window"):
        if type(values[field]) is not int:
            raise ValueError(f"{field} must be an integer")
    for field in ("close_loss", "max_daily_vol"):
        if values[field] is not None and type(values[field]) not in (float, int):
            raise ValueError(f"{field} must be a number or null")
    return Config(**values)


def record_evaluation(config=None, *, start=4, end=None, fee=FEE, slippage=SLIPPAGE):
    """Build a deterministic report using only the versioned synthetic fixture."""
    candles = _fixture()
    config = _config(asdict(Config(2, 3) if config is None else config))
    end = len(candles) if end is None else end
    if type(start) is not int or type(end) is not int:
        raise ValueError("Window indices must be integers")
    if type(fee) not in (float, int) or type(slippage) not in (float, int):
        raise ValueError("Fee and slippage must be numbers")
    spec = {
        "data": _input_info(candles),
        "engine": _engine_info(),
        "config": asdict(config),
        "window": {"start": start, "end": end},
        "costs": {"model": COST_MODEL, "fee": fee, "slippage": slippage},
    }
    result = run_backtest(candles, config, start, end, fee, slippage)
    return {
        "schema": SCHEMA,
        "spec": spec,
        "spec_sha256": _digest(spec),
        "result": result,
        "result_sha256": _digest(result),
    }


def verify_evaluation(record):
    """Check input identity, rerun the spec, and require exact output equality."""
    top = _object(record, ("schema", "spec", "spec_sha256", "result", "result_sha256"), "record")
    if type(top["schema"]) is not int or top["schema"] != SCHEMA:
        raise ValueError("Unsupported evaluation schema")
    spec = _object(top["spec"], ("data", "engine", "config", "window", "costs"), "spec")
    if not _same(spec["data"], _input_info(_fixture())):
        raise ValueError("Synthetic data identity or fingerprint mismatch")
    if not _same(spec["engine"], _engine_info()):
        raise ValueError("Engine source fingerprints mismatch; use the recorded engine version")
    costs = _object(spec["costs"], ("model", "fee", "slippage"), "cost model")
    if costs["model"] != COST_MODEL:
        raise ValueError("Unsupported cost model")
    if _digest(spec) != top["spec_sha256"]:
        raise ValueError("Evaluation specification fingerprint mismatch")
    if _digest(top["result"]) != top["result_sha256"]:
        raise ValueError("Stored result fingerprint mismatch")
    window = _object(spec["window"], ("start", "end"), "window")
    if type(window["end"]) is not int:
        raise ValueError("Window end must be an integer")
    replayed = record_evaluation(
        _config(spec["config"]), start=window["start"], end=window["end"],
        fee=costs["fee"], slippage=costs["slippage"],
    )
    if replayed["spec_sha256"] != top["spec_sha256"]:
        raise ValueError("Replayed specification fingerprint mismatch")
    if not _same(replayed["result"], top["result"]):
        raise ValueError("Replayed summary, trades or equity differ from the stored result")
    return replayed


def _check_comparison_count(count):
    if not 2 <= count <= COMPARISON_LIMIT:
        raise ValueError(f"Comparison requires 2 to {COMPARISON_LIMIT} records")


def compare_evaluations(records):
    """Replay every input and compare summaries only when the setup is identical."""
    _check_comparison_count(len(records))
    context = None
    rows = []
    for index, record in enumerate(records, 1):
        try:
            replayed = verify_evaluation(record)
        except (OSError, ValueError, OverflowError, RecursionError) as error:
            raise ValueError(f"Record {index}: {error}") from error
        spec = replayed["spec"]
        if context is None:
            context = {field: spec[field] for field in COMPARISON_FIELDS}
        else:
            for field in COMPARISON_FIELDS:
                if not _same(context[field], spec[field]):
                    raise ValueError(f"Record {index}: incompatible {field}")
        if any(row["config"] == spec["config"] for row in rows):
            raise ValueError(f"Record {index}: duplicate strategy configuration")
        rows.append({
            "config": spec["config"],
            "spec_sha256": replayed["spec_sha256"],
            "result_sha256": replayed["result_sha256"],
            "summary": replayed["result"]["summary"],
        })
    rows.sort(key=lambda row: row["spec_sha256"])
    return {"schema": COMPARISON_SCHEMA, "context": context, "evaluations": rows}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def _nonfinite(token):
    raise ValueError(f"Non-finite JSON number: {token}")


def _read_record(path):
    with path.open("rb") as handle:
        data = handle.read(RECORD_LIMIT + 1)
    if len(data) > RECORD_LIMIT:
        raise ValueError("Evaluation record is too large")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("record", help="Write a new synthetic record")
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--start", type=int, default=4)
    create.add_argument("--end", type=int)
    create.add_argument("--fast", type=int, default=2)
    create.add_argument("--slow", type=int, default=3)
    create.add_argument("--close-loss", type=float)
    create.add_argument("--max-daily-vol", type=float)
    create.add_argument("--vol-window", type=int, default=20)
    create.add_argument("--fee", type=float, default=FEE)
    create.add_argument("--slippage", type=float, default=SLIPPAGE)
    verify = commands.add_parser("verify", help="Verify an existing record without writing")
    verify.add_argument("record", type=Path)
    compare = commands.add_parser("compare", help="Replay and compare 2 to 8 compatible records")
    compare.add_argument("records", type=Path, nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            config = Config(args.fast, args.slow, args.close_loss, args.max_daily_vol, args.vol_window)
            report = record_evaluation(
                config, start=args.start, end=args.end, fee=args.fee, slippage=args.slippage,
            )
            rendered = json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            with args.output.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(rendered)
            print(f"Recorded: {args.output}")
        elif args.command == "verify":
            report = verify_evaluation(_read_record(args.record))
            print(f"Verified: {report['result_sha256']}")
        else:
            _check_comparison_count(len(args.records))
            records = []
            for index, path in enumerate(args.records, 1):
                try:
                    records.append(_read_record(path))
                except (OSError, ValueError, OverflowError, RecursionError) as error:
                    raise ValueError(f"Record {index}: {error}") from error
            report = compare_evaluations(records)
            print(json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, OverflowError, RecursionError) as error:
        print(f"Offline evaluation: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
