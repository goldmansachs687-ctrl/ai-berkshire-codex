"""Prepare a separate price observation using the installed Investment Agent."""

import argparse
import hashlib
import json
import math
import os
from datetime import datetime, time
from pathlib import Path
import site
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

from delivery_dependencies import strict_json


MARKET = ZoneInfo("America/New_York")
FIELDS = ("timestamp", "open", "high", "low", "close", "volume")
SOURCE_NAME = "source-candles.json"


def market_time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Market close and retrieval time require an explicit offset")
    return stamp


def price_series(bundle, symbol, close):
    requests = [request for request in bundle["requests"] if request["symbol"] == symbol]
    if len(requests) != 1 or requests[0].get("forward_adjust") is not True:
        raise ValueError(f"{symbol}: require one explicitly forward-adjusted request")
    if (requests[0].get("period"), requests[0].get("trade_sessions")) != ("day", "intraday"):
        raise ValueError(f"{symbol}: use regular-session daily candles")
    rows = []
    for raw in bundle["bars"][symbol]:
        if not isinstance(raw, list) or len(raw) != len(bundle["columns"]):
            raise ValueError(f"{symbol}: candle row does not match the capture columns")
        row = dict(zip(bundle["columns"], raw))
        stamp = market_time(row["timestamp"])
        day = stamp.astimezone(MARKET).date()
        if stamp.utcoffset() != stamp.astimezone(MARKET).utcoffset() or day > close.date() or stamp > close:
            raise ValueError(f"{symbol}: candle has a mismatched offset or lies after the market cutoff")
        values = {field: float(row[field]) for field in FIELDS[1:]}
        if not all(math.isfinite(value) for value in values.values()):
            raise ValueError(f"{symbol}: non-finite OHLCV")
        if min(values[field] for field in FIELDS[1:-1]) <= 0 or values["volume"] < 0:
            raise ValueError(f"{symbol}: invalid price or volume")
        if not all(values["low"] <= values[key] <= values["high"] for key in ("open", "close")):
            raise ValueError(f"{symbol}: inconsistent OHLC")
        rows.append({"date": day.isoformat(), **values})
    dates = [row["date"] for row in rows]
    if not dates or dates != sorted(set(dates)) or dates[-1] != close.date().isoformat():
        raise ValueError(f"{symbol}: require ordered unique bars ending on the stated market date")
    return rows


def run(args):
    close = market_time(args.market_close)
    retrieved = market_time(args.retrieved_at)
    if close.utcoffset() != close.astimezone(MARKET).utcoffset() or retrieved < close:
        raise ValueError("Use the New York market-close offset and a retrieval timestamp at or after close")
    if close.time() != time(16):
        raise ValueError("This adapter handles the ordinary 16:00 New York close")
    symbols = [args.ticker, args.benchmark] + ([args.sector] if args.sector else [])
    if len(set(symbols)) != len(symbols) or any(not symbol.endswith(".US") for symbol in symbols):
        raise ValueError("Use distinct US trading symbols, including .US")
    raw = args.candles.read_bytes()
    bundle = strict_json(raw)
    if (not isinstance(bundle, dict) or bundle.get("provider") != "Longbridge"
            or bundle.get("method") != "candlesticks"):
        raise ValueError("Expected a Longbridge candlesticks capture bundle")
    columns = bundle.get("columns")
    if (not isinstance(columns, list) or any(not isinstance(column, str) or not column.strip() for column in columns)
            or len(set(columns)) != len(columns) or not set(FIELDS) <= set(columns)):
        raise ValueError("Capture requires unique column names and all OHLCV fields")
    series = {symbol: price_series(bundle, symbol, close) for symbol in symbols}
    if any([row["date"] for row in rows] != [row["date"] for row in series[args.ticker]]
           for rows in series.values()):
        raise ValueError("Ticker and benchmarks must use the same trading dates")
    if args.out.exists():
        raise ValueError("Output directory must be new")

    engine = args.investment_agent.resolve(strict=True)
    if engine.parts[-2:] != ("bin", "investment-agent"):
        raise ValueError("Use the installed Investment Agent bin/investment-agent entry point")
    plugin = json.loads((engine.parents[1] / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    if plugin.get("name") != "investment-agent":
        raise ValueError("Unexpected plugin manifest")

    report_input = {
        "ticker": args.ticker[:-3], "benchmark": args.benchmark[:-3],
        "as_of": close.date().isoformat(), "corporate_actions_adjusted": True,
        "prices": series[args.ticker], "benchmark_prices": series[args.benchmark],
        "source_files": [SOURCE_NAME],
    }
    if args.sector:
        report_input.update(sector_benchmark=args.sector[:-3], sector_prices=series[args.sector])
    with tempfile.TemporaryDirectory(prefix="berkshire-ia-price-") as temp:
        tmp = Path(temp)
        input_path = tmp / "technical-input.json"
        input_path.write_text(json.dumps(report_input), encoding="utf-8")
        env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL") if key in os.environ}
        env.update(HOME=temp, INVESTMENT_AGENT_HOME=temp, PYTHONUSERBASE=site.getuserbase(),
                   PYTHONDONTWRITEBYTECODE="1")
        process = subprocess.run(
            [str(engine), "technical-setup", str(input_path)], capture_output=True,
            text=True, timeout=90, env=env, cwd=tmp,
        )
    if process.returncode not in {0, 2}:
        raise ValueError(process.stderr.strip() or f"Investment Agent exited {process.returncode}")
    result = json.loads(process.stdout)
    if result.get("ticker") != report_input["ticker"] or result.get("as_of") != report_input["as_of"]:
        raise ValueError("Investment Agent returned a different ticker or cutoff")
    if result.get("route_id") != "technical_setup_review" or result.get("no_execution") is not True:
        raise ValueError("Investment Agent returned an unexpected route or execution boundary")
    status = "AVAILABLE" if process.returncode == 0 and result.get("setup_state") != "insufficient_data" else "INSUFFICIENT"
    observation = {
        "status": status, "ticker": report_input["ticker"], "currency": "USD",
        "market_close_at": close.isoformat(), "retrieved_at": retrieved.isoformat(),
        "capture_scope": "price_observation_from_capture_at_retrieved_at",
        "basis": "Longbridge regular-session forward-adjusted daily OHLCV",
        "observations": len(series[args.ticker]), "plugin_version": plugin["version"],
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "reason_codes": result.get("reason_codes", []), "known_gaps": result.get("known_gaps", []),
        "trend_regime": result.get("trend_regime"),
        "event_gap_risk_state": result.get("event_gap_risk", {}).get("state", "unknown"),
    }
    if status == "AVAILABLE":
        path = result["technical_path"]
        close_price = report_input["prices"][-1]["close"]
        if not math.isclose(path["current_price"], close_price, rel_tol=0, abs_tol=0.00005):
            raise ValueError("Investment Agent current price does not match the final candle")
        invalidation = result["action_review_levels"]["technical_invalidation_below"]
        observation.update(close=close_price, support=path["key_support"], resistance=path["next_resistance"],
                           technical_invalidation=invalidation, relative_strength=result["relative_strength"])
        if invalidation is not None:
            observation["return_to_technical_invalidation_pct"] = round(100 * (invalidation / close_price - 1), 4)

    files = {"technical-input.json": report_input, "technical-result.json": result,
             "price-observation.json": observation}
    with tempfile.TemporaryDirectory(prefix=".price-observation-", dir=args.out.parent) as staging:
        saved = Path(staging) / "result"
        saved.mkdir()
        (saved / SOURCE_NAME).write_bytes(raw)
        for name, content in files.items():
            (saved / name).write_text(json.dumps(content, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        saved.rename(args.out)
    print(json.dumps(observation, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if status == "AVAILABLE" else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--investment-agent", type=Path, required=True)
    parser.add_argument("--candles", type=Path, required=True)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--benchmark", required=True)
    parser.add_argument("--sector")
    parser.add_argument("--market-close", required=True)
    parser.add_argument("--retrieved-at", required=True)
    parser.add_argument("--out", type=Path, required=True)
    try:
        return run(parser.parse_args())
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"Price observation unavailable: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
