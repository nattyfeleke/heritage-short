"""Summarize runs.jsonl per stage: calls, cache hits, failures, latency, cost.

Definitions (one runs.jsonl line = one attempt or one cache lookup):
  lines      all log lines for the stage
  calls      real network attempts (cache_hit = false), including retries
  cache      lines served from cache (no network call)
  ok         network attempts that succeeded
  retry      attempts that failed and were retried
  failed     attempts that failed for good (last retry, or a non-retryable error)
  mean_s     mean latency of successful network calls
  total_s    total latency of all network attempts (time spent waiting on models)

    python pipeline/report_runs.py                    # whole log
    python pipeline/report_runs.py --since 2026-11-26 # from a date (UTC, ISO prefix)
    python pipeline/report_runs.py --stage narration --errors
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

RUNS_LOG = Path(__file__).resolve().parent.parent / "runs.jsonl"


def load(path: Path, since: str | None, stage: str | None) -> tuple[list[dict], int]:
    rows, bad = [], 0
    if not path.exists():
        sys.exit(f"{path} not found. Run a stage first.")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if since and r.get("timestamp", "") < since:
            continue
        if stage and r.get("stage") != stage:
            continue
        rows.append(r)
    return rows, bad


def short_error(err: str) -> str:
    """'HTTP 429: {...json...}' -> 'HTTP 429: <message from the JSON body>' (ids stripped)."""
    head = re.match(r"(?:\w+Error: )?(HTTP \d+)", err)
    # No closing quote required: logged bodies are truncated, which can cut the message.
    msg = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)', err)
    text = msg.group(1) if msg else err.splitlines()[0] if err else ""
    text = re.sub(r"\s*\([0-9a-f-]{20,}\)", "", text).replace("AiError: ", "")
    return ((head.group(1) + ": ") if head and msg else "") + text[:110]


def summarize(rows: list[dict]) -> dict[str, dict]:
    stats: dict[str, dict] = defaultdict(lambda: {
        "lines": 0, "calls": 0, "cache": 0, "ok": 0, "retry": 0, "failed": 0,
        "ok_latency": [], "total_s": 0.0, "cost": 0.0, "models": Counter(),
        "errors": Counter(), "first": None, "last": None,
    })
    for r in rows:
        s = stats[r.get("stage", "?")]
        s["lines"] += 1
        s["models"][r.get("model")] += 1
        ts = r.get("timestamp")
        s["first"] = ts if s["first"] is None else min(s["first"], ts)
        s["last"] = ts if s["last"] is None else max(s["last"], ts)
        if r.get("cache_hit"):
            s["cache"] += 1
            continue
        s["calls"] += 1
        lat = r.get("latency_s") or 0.0
        s["total_s"] += lat
        s["cost"] += r.get("cost_usd") or 0.0
        status = r.get("status")
        if status == "ok":
            s["ok"] += 1
            s["ok_latency"].append(lat)
        elif status in ("retry", "failed"):
            s[status] += 1
            s["errors"][short_error(r.get("error") or "")] += 1
    return stats


def print_table(stats: dict[str, dict]) -> None:
    cols = ["stage", "lines", "calls", "cache", "ok", "retry", "failed", "mean_s", "total_s", "cost_usd"]
    rows = []
    for stage, s in sorted(stats.items()):
        mean = sum(s["ok_latency"]) / len(s["ok_latency"]) if s["ok_latency"] else None
        rows.append([stage, s["lines"], s["calls"], s["cache"], s["ok"], s["retry"], s["failed"],
                     "-" if mean is None else f"{mean:.2f}", f"{s['total_s']:.1f}", f"{s['cost']:.4f}"])
    if len(rows) > 1:
        tot = [sum(r[i] for r in rows) for i in range(1, 7)]
        all_ok = [x for s in stats.values() for x in s["ok_latency"]]
        rows.append(["TOTAL", *tot, f"{sum(all_ok) / len(all_ok):.2f}" if all_ok else "-",
                     f"{sum(s['total_s'] for s in stats.values()):.1f}",
                     f"{sum(s['cost'] for s in stats.values()):.4f}"])
    widths = [max(len(str(x)) for x in [c, *[r[i] for r in rows]]) for i, c in enumerate(cols)]
    fmt = lambda vals: "  ".join(str(v).ljust(w) if i == 0 else str(v).rjust(w)  # noqa: E731
                                 for i, (v, w) in enumerate(zip(vals, widths)))
    print(fmt(cols))
    print("  ".join("-" * w for w in widths))
    for i, r in enumerate(rows):
        if r[0] == "TOTAL" and i:
            print("  ".join("-" * w for w in widths))
        print(fmt(r))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, default=RUNS_LOG)
    ap.add_argument("--since", help="only lines with timestamp >= this ISO prefix, e.g. 2026-11-26T12")
    ap.add_argument("--stage", help="only this stage")
    ap.add_argument("--errors", action="store_true", help="list distinct errors per stage")
    args = ap.parse_args(argv)

    rows, bad = load(args.log, args.since, args.stage)
    if not rows:
        print("No matching lines.")
        return 0
    stats = summarize(rows)
    print(f"{args.log.name}: {len(rows)} lines, {rows[0]['timestamp'][:19]} -> {rows[-1]['timestamp'][:19]} UTC"
          + (f"  ({bad} unreadable lines skipped)" if bad else ""))
    print()
    print_table(stats)

    print()
    for stage, s in sorted(stats.items()):
        models = ", ".join(f"{m} ({n})" for m, n in s["models"].most_common())
        print(f"{stage}: {models}")
        if args.errors and s["errors"]:
            for err, n in s["errors"].most_common():
                print(f"    {n:>3}x  {err}")
    if not args.errors and any(s["errors"] for s in stats.values()):
        print("\n(--errors lists the distinct failure messages)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
