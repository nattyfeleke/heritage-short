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
    python pipeline/report_runs.py --costs-md COSTS.md # write COSTS.md (make costs)
    python pipeline/report_runs.py --mark / --since-mark # per-run summary (make film)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import wave
from datetime import datetime, timezone
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS_LOG = ROOT / "runs.jsonl"
PRICING = ROOT / "pricing.json"
CLOUDFLARE_FREE_NEURONS_PER_DAY = 10_000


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
        "errors": Counter(), "first": None, "last": None, "gpu_min": 0.0,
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
        s["gpu_min"] += r.get("gpu_minutes") or 0.0  # remote GPU work (Kaggle/Colab manifests)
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


# --------------------------------------------------------------------- costs

def _hash8(inputs) -> str:
    """Same as common.input_hash (kept stdlib-only so this script runs anywhere)."""
    blob = json.dumps(inputs, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def _price(pricing: dict, key: str) -> tuple[float | None, str]:
    """(value, label for the table). Anything not marked ok is flagged."""
    p = pricing.get(key) or {}
    v = p.get("value")
    if v is None:
        return None, "**TODO**"
    return v, f"{v}" + ("" if p.get("status") == "ok" else f" ({p.get('status', 'TODO')})")


def _money(x: float | None) -> str:
    if x is None:
        return "**TODO**"
    if x == 0:
        return "$0"
    return f"${x:,.2f}" if x >= 0.01 else f"${x:.4f}"


def _observed_neurons_per_image(rows: list[dict], model: str) -> tuple[float | None, str]:
    """Free daily allocation / images that succeeded on the UTC day of the first daily-quota
    error, before it. Assumes the allocation was unused at the start of that day."""
    def is_quota(r):
        e = r.get("error") or ""
        return r.get("model") == model and ("4006" in e or "daily free allocation" in e or "daily quota" in e)
    first = next((r for r in rows if is_quota(r)), None)
    if not first:
        return None, "no daily-quota error in the log yet"
    day = first["timestamp"][:10]
    n = sum(1 for r in rows if r.get("model") == model and r.get("status") == "ok" and not r.get("cache_hit")
            and r["timestamp"][:10] == day and r["timestamp"] < first["timestamp"])
    if not n:
        return None, "no successful images before the quota error"
    return CLOUDFLARE_FREE_NEURONS_PER_DAY / n, (
        f"the {CLOUDFLARE_FREE_NEURONS_PER_DAY:,} free daily neurons ran out after {n} images on {day} "
        "(assumes none were used earlier that day; mixes reference portraits and 704x1280 shots)")


def _tts_audio_seconds(rows: list[dict]) -> tuple[float, int, int]:
    """Audio seconds of successful TTS calls whose output file is still in outputs/narration
    (path = <shot>-<hash of the logged params>.wav). Returns (seconds, found, total)."""
    secs, found, total = 0.0, 0, 0
    for r in rows:
        if r.get("stage") != "narration" or r.get("status") != "ok" or r.get("cache_hit"):
            continue
        total += 1
        f = ROOT / "outputs" / "narration" / f"{r.get('shot_id')}-{_hash8(r.get('params') or {})}.wav"
        if f.exists():
            with wave.open(str(f)) as w:
                secs += w.getnframes() / w.getframerate()
            found += 1
    return secs, found, total


def costs_markdown(rows: list[dict], stats: dict[str, dict], log: Path) -> str:
    pricing = json.loads(PRICING.read_text(encoding="utf-8")) if PRICING.exists() else {}
    first, last = rows[0]["timestamp"][:16], rows[-1]["timestamp"][:16]
    out = [
        "# COSTS",
        "",
        f"Generated by `make costs` (`pipeline/report_runs.py --costs-md`) from `{log.name}` "
        f"({len(rows)} lines, {first} → {last} UTC). Don't edit by hand: unit prices live in "
        "`pricing.json`; fill in its TODOs and re-run.",
        "",
        "## What was actually paid",
        "",
        f"**{_money(sum(s['cost'] for s in stats.values()))}**. Every call ran on a free tier "
        "(Gemini API free tier, Cloudflare Workers AI free daily allocation, Kaggle/Colab free GPUs), "
        "and each logs `cost_usd: 0`.",
        "",
        "## Usage per stage",
        "",
        "Calls = real API attempts including retries; cache hits = served from `outputs/` without a call. "
        "Latency = wall-clock time waiting on the model. GPU-min = remote GPU time from the Kaggle/Colab manifests.",
        "",
        "| Stage | Model(s) | Calls | OK | Retried | Failed | Cache hits | Mean latency (s) | Total latency (min) | GPU-min |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for stage, s in sorted(stats.items()):
        mean = f"{sum(s['ok_latency']) / len(s['ok_latency']):.1f}" if s["ok_latency"] else "–"
        models = ", ".join(f"`{m}`" for m in s["models"] if m)
        out.append(f"| {stage} | {models} | {s['calls']} | {s['ok']} | {s['retry']} | {s['failed']} | "
                   f"{s['cache']} | {mean} | {s['total_s'] / 60:.1f} | {s['gpu_min']:.1f} |")
    for stage in ("shots", "music"):
        if stage not in stats:
            out.append(f"| {stage} | (Kaggle / Colab, nothing imported yet) | 0 | 0 | 0 | 0 | 0 | – | 0.0 | 0.0 |")
    out += ["", "Assembly (FFmpeg) and the 16:9 crops run locally and make no model calls, so they aren't logged.", ""]

    # ---- list-price equivalents
    usd_kn, usd_kn_s = _price(pricing, "cloudflare_usd_per_1k_neurons")
    npi, _ = _price(pricing, "flux2_dev_neurons_per_image")
    flux_model = "@cf/black-forest-labs/flux-2-dev"
    images = sum(1 for r in rows if r.get("model") == flux_model and r.get("status") == "ok" and not r.get("cache_hit"))
    obs, obs_note = _observed_neurons_per_image(rows, flux_model)
    npi_used = npi if npi is not None else obs
    flux_cost = images * npi_used * usd_kn / 1000 if (npi_used and usd_kn is not None) else None

    tts_usd, tts_usd_s = _price(pricing, "gemini_tts_usd_per_1m_audio_tokens")
    tps, tps_s = _price(pricing, "gemini_tts_audio_tokens_per_second")
    secs, found, total = _tts_audio_seconds(rows)
    tts_cost = secs * tps * tts_usd / 1e6 if (tps is not None and tts_usd is not None) else None

    gpu_usd, gpu_usd_s = _price(pricing, "gpu_usd_per_hour")
    gpu = {st: (stats[st]["gpu_min"] if st in stats else 0.0) for st in ("shots", "music")}

    def gpu_cost(minutes):
        return _money(minutes / 60 * gpu_usd) if gpu_usd is not None else "**TODO**"

    npi_label = f"{npi_used:,.0f}" if npi_used else "**TODO**"
    out += [
        "## List-price equivalents",
        "",
        "What the same usage would cost at paid list prices. These are estimates, not invoices.",
        "",
        "| Item | Quantity (from the log) | Unit price | Equivalent |",
        "| --- | --- | --- | ---: |",
        f"| FLUX.2 [dev] images (Cloudflare Workers AI) | {images} images × {npi_label} neurons"
        f"{'' if npi is not None else ' (observed estimate)'} | {usd_kn_s} $/1k neurons | {_money(flux_cost)} |",
        f"| Gemini TTS narration | {total} successful calls; {secs:.0f} s of audio measurable "
        f"({found}/{total} clips still on disk) | {tps_s} tokens/s × {tts_usd_s} $/1M tokens | "
        f"{_money(tts_cost)}{' (measurable clips only)' if tts_cost is not None and found < total else ''} |",
        f"| Wan 2.2 TI2V-5B on a rented GPU | {gpu['shots']:.1f} GPU-min | {gpu_usd_s} $/GPU-hour | {gpu_cost(gpu['shots'])} |",
        f"| ACE-Step 1.5 on a rented GPU | {gpu['music']:.1f} GPU-min | {gpu_usd_s} $/GPU-hour | {gpu_cost(gpu['music'])} |",
        "",
        "Notes:",
        "",
        ("- **FLUX neurons per image** come from `pricing.json`." if npi is not None else
         f"- **FLUX neurons per image** is an observed estimate: {obs_note}. "
         "**TODO:** put Cloudflare's figure for FLUX.2 [dev] in `pricing.json`."),
        f"- **Gemini TTS:** audio length isn't logged per call, so it's measured from the WAV files still in "
        f"`outputs/narration/`. {total - found} of {total} successful calls made clips that were later replaced "
        "(e.g. the first batch that read the style instruction aloud, FAILURES F-001) and aren't counted.",
        ("- **Wan / ACE-Step:** no Kaggle/Colab manifests imported yet, so 0 GPU-minutes. **TODO:** re-run "
         "`make costs` after `make shots-import` / `make music-import`." if not any(gpu.values()) else
         "- **Wan / ACE-Step:** GPU-minutes include per-clip generation plus model load and prompt encoding."),
        "- Failed and retried calls count towards latency but not towards the equivalents, on the assumption "
        "that providers don't bill failed requests. **TODO: verify** per provider.",
        "",
    ]
    return "\n".join(out)


# ------------------------------------------------------------- run summary

MARK = ROOT / "outputs" / ".run_mark.json"
FILM_STAGES = ("narration", "keyframes", "shots", "music")  # stages of `make film` that call models


def write_mark(log: Path) -> None:
    """Remember where runs.jsonl ends, so --since-mark can summarise only this run."""
    n = sum(1 for _ in log.open(encoding="utf-8")) if log.exists() else 0
    MARK.parent.mkdir(parents=True, exist_ok=True)
    MARK.write_text(json.dumps({"lines": n, "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}))


def run_summary(log: Path) -> int:
    """ASCII-only (Windows consoles): per-stage new calls vs cache hits since the mark."""
    if not MARK.exists():
        print("No run mark (outputs/.run_mark.json); run `make film` or report_runs.py --mark first.")
        return 0
    mark = json.loads(MARK.read_text())
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    rows = []
    for line in lines[mark["lines"]:]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass

    bar = "=" * 78
    print(f"\n{bar}\nRUN SUMMARY  (runs.jsonl lines {mark['lines'] + 1}-{len(lines)}, "
          f"since {mark['time'][11:19]} UTC)\n{bar}")
    stages = list(FILM_STAGES) + sorted({r.get("stage") for r in rows} - set(FILM_STAGES))
    for stage in stages:
        rs = [r for r in rows if r.get("stage") == stage]
        new = [r for r in rs if not r.get("cache_hit")]
        hits = [r for r in rs if r.get("cache_hit")]
        if not rs:
            print(f"  {stage:<10} no model calls")
            continue
        ok = sorted({r.get("shot_id") or "-" for r in new if r.get("status") == "ok"})
        bad = sorted({r.get("shot_id") or "-" for r in new if r.get("status") == "failed"})
        parts = [f"{len(ok)} NEW call(s)" + (f": {', '.join(ok)}" if ok else ""),
                 f"{len(hits)} cache hit(s)"]
        if bad:
            parts.append(f"{len(bad)} FAILED: {', '.join(bad)}")
        retries = sum(1 for r in new if r.get("status") == "retry")
        if retries:
            parts.append(f"{retries} retried attempt(s)")
        print(f"  {stage:<10} " + " | ".join(parts))
    print("  assemble   no model calls (local FFmpeg; see its 'rebuilt/cached' lines above)")

    new = [r for r in rows if not r.get("cache_hit")]
    print(f"\nNew model calls this run: {len(new)}")
    if new:
        print(f"  {'line':>5}  {'time (UTC)':<10} {'stage':<10} {'shot':<5} {'status':<7} {'latency':>8}  model")
        for idx, r in enumerate(rows, mark["lines"] + 1):
            if r.get("cache_hit"):
                continue
            lat = r.get("latency_s")
            print(f"  {idx:>5}  {r.get('timestamp', '')[11:19]:<10} {r.get('stage', ''):<10} "
                  f"{r.get('shot_id') or '-':<5} {r.get('status', ''):<7} "
                  f"{(f'{lat:.1f}s' if lat is not None else '-'):>8}  {r.get('model', '')}")
    else:
        print("  none: everything came from the cache")
    print(bar)
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", type=Path, default=RUNS_LOG)
    ap.add_argument("--since", help="only lines with timestamp >= this ISO prefix, e.g. 2026-11-26T12")
    ap.add_argument("--stage", help="only this stage")
    ap.add_argument("--errors", action="store_true", help="list distinct errors per stage")
    ap.add_argument("--costs-md", type=Path, help="write a costs report (markdown) to this path")
    ap.add_argument("--mark", action="store_true", help="remember the current end of the log (start of a run)")
    ap.add_argument("--since-mark", action="store_true", help="per-stage summary of lines added since --mark")
    args = ap.parse_args(argv)
    if args.mark:
        write_mark(args.log)
        return 0
    if args.since_mark:
        return run_summary(args.log)

    rows, bad = load(args.log, args.since, args.stage)
    if not rows:
        print("No matching lines.")
        return 0
    stats = summarize(rows)
    if args.costs_md:
        args.costs_md.write_text(costs_markdown(rows, stats, args.log), encoding="utf-8")
        print(f"wrote {args.costs_md}")
        return 0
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
