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
import math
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
# Longest clip of the first TTS batch (style instruction read aloud), measured in E-001 before the
# files were replaced. Upper bound for successful TTS calls whose audio is no longer on disk.
UNMEASURED_TTS_CLIP_S_MAX = 21.1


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
        "`pricing.json`; update it there and re-run.",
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
    def price(key):
        return _price(pricing, key)[0]

    usd_kn = price("cloudflare_usd_per_1k_neurons")
    flux2 = "@cf/black-forest-labs/flux-2-dev"
    schnell = "@cf/black-forest-labs/flux-1-schnell"
    billed = [r for r in rows if r.get("status") == "ok" and not r.get("cache_hit")]

    # FLUX.2 [dev]: neurons = steps x (output tiles x out rate + input tiles x in rate).
    # Cloudflare prices per 512x512 tile; whether partial tiles round up isn't stated, so the
    # low end counts area (w*h / 512^2) and the high end rounds each side up.
    out_rate, in_rate = price("flux2_dev_neurons_per_output_tile_step"), price("flux2_dev_neurons_per_input_tile_step")
    flux_rows = [r for r in billed if r.get("model") == flux2]
    n_refs = sum(len((r.get("params") or {}).get("refs") or []) for r in flux_rows)
    neurons_lo = neurons_hi = 0.0
    for r in flux_rows:
        p = r.get("params") or {}
        w, h, steps = p.get("width", 1024), p.get("height", 1024), p.get("steps", 20)
        refs = len(p.get("refs") or [])  # each reference is uploaded at <= 496 px: one input tile
        neurons_lo += steps * (w * h / 512 ** 2 * out_rate + refs * in_rate)
        neurons_hi += steps * (math.ceil(w / 512) * math.ceil(h / 512) * out_rate + refs * in_rate)
    obs, obs_note = _observed_neurons_per_image(rows, flux2)

    s_rows = [r for r in billed if r.get("model") == schnell]
    s_neurons = sum(4 * price("flux1_schnell_neurons_per_tile")  # 1024x1024 default = 4 tiles
                    + (r.get("params") or {}).get("steps", 4) * price("flux1_schnell_neurons_per_step") for r in s_rows)

    # Gemini TTS: audio tokens = seconds x tokens/s; text input tokens <= characters sent.
    tps, usd_audio, usd_text = (price("gemini_tts_audio_tokens_per_second"),
                                price("gemini_tts_usd_per_1m_audio_tokens"), price("gemini_tts_usd_per_1m_text_tokens"))
    secs, found, total = _tts_audio_seconds(rows)
    tts_rows = [r for r in billed if str(r.get("model", "")).endswith("-tts")]
    unmeasured = len(tts_rows) - found
    secs_hi = secs + unmeasured * UNMEASURED_TTS_CLIP_S_MAX
    text_chars = sum(len((r.get("params") or {}).get("text") or "") + len((r.get("params") or {}).get("style_instruction") or "")
                     for r in tts_rows)
    text_usd = text_chars * usd_text / 1e6

    gpu_usd = price("gpu_usd_per_hour")
    gpu = {st: (stats[st]["gpu_min"] if st in stats else 0.0) for st in ("shots", "music")}

    def usd_n(n):
        return n * usd_kn / 1000

    def rng(lo, hi):
        return _money(lo) if abs(hi - lo) < 0.005 else f"{_money(lo)} – {_money(hi)}"

    flux_lo, flux_hi = usd_n(neurons_lo), usd_n(neurons_hi)
    tts_lo, tts_hi = secs * tps * usd_audio / 1e6 + text_usd, secs_hi * tps * usd_audio / 1e6 + text_usd
    gpu_cost = {st: m / 60 * gpu_usd for st, m in gpu.items()}
    total_lo = flux_lo + usd_n(s_neurons) + tts_lo + sum(gpu_cost.values())
    total_hi = flux_hi + usd_n(s_neurons) + tts_hi + sum(gpu_cost.values())

    out += [
        "## List-price equivalents",
        "",
        "What the same usage would have cost at paid list prices (unit prices and sources in `pricing.json`, "
        "checked 2026-11-26). Estimates, not invoices; ranges show where the billing unit is ambiguous.",
        "",
        "| Item | Quantity (from the log) | Unit price | Equivalent |",
        "| --- | --- | --- | ---: |",
        f"| FLUX.2 [dev] images (Cloudflare) | {len(flux_rows)} images (704×1280 shots, 768×1024 / 1024×768 portraits), "
        f"20 steps, {n_refs} reference inputs → {neurons_lo:,.0f}–{neurons_hi:,.0f} neurons | "
        f"{out_rate} neurons per output 512² tile per step, {in_rate} per input tile per step; ${usd_kn}/1k neurons | "
        f"{rng(flux_lo, flux_hi)} |",
        f"| FLUX.1 [schnell] smoke test (Cloudflare) | {len(s_rows)} image, 4 steps → {s_neurons:,.0f} neurons | "
        f"{price('flux1_schnell_neurons_per_tile')} neurons/tile + {price('flux1_schnell_neurons_per_step')} neurons/step | "
        f"{_money(usd_n(s_neurons))} |",
        f"| Gemini 3.8 Flash TTS | {len(tts_rows)} successful calls; {secs:.0f} s of audio measured ({found} clips on disk), "
        f"≤ {secs_hi:.0f} s counting {unmeasured} replaced clips at ≤ {UNMEASURED_TTS_CLIP_S_MAX} s; ≤ {text_chars:,} text tokens | "
        f"{tps} audio tokens/s × ${usd_audio}/1M audio tokens; ${usd_text}/1M text tokens | {rng(tts_lo, tts_hi)} |",
        f"| Wan 2.2 TI2V-5B (Kaggle T4) | {gpu['shots']:.1f} GPU-min | ${gpu_usd}/T4 GPU-hour | {_money(gpu_cost['shots'])} |",
        f"| ACE-Step 1.5 (Colab T4) | {gpu['music']:.1f} GPU-min | ${gpu_usd}/T4 GPU-hour | {_money(gpu_cost['music'])} |",
        f"| **Total** | | | **{rng(total_lo, total_hi)}** |",
        "",
        "Per finished film (11 keyframes with references, 3 portraits, 11 narration clips, no retries) the same prices give "
        f"about **{rng(*_film_estimate(pricing))}**, plus $0.35 per T4 GPU-hour of Wan/ACE-Step rendering.",
        "",
        "Notes:",
        "",
        "- **FLUX.2 cross-check:** the free tier says something different. " + (
            f"{obs_note.capitalize()}, i.e. ≈ {obs:,.0f} neurons per image, while the tile formula gives "
            f"{neurons_lo / max(len(flux_rows), 1):,.0f}–{neurons_hi / max(len(flux_rows), 1):,.0f}. "
            f"At the observed rate the {len(flux_rows)} images would cost {_money(usd_n(obs * len(flux_rows)))}. "
            "The table uses the published formula (the higher figure)." if obs else obs_note),
        f"- **Gemini TTS:** audio length isn't logged per call, so it's measured from the WAV files still in "
        f"`outputs/narration/`. The {unmeasured} unmeasured calls are the first batch that read the English style "
        f"instruction aloud (FAILURES F-001, files since replaced) and the smoke test; E-001 measured that batch at "
        f"15.2–{UNMEASURED_TTS_CLIP_S_MAX} s per clip, so they're counted at the maximum. Text tokens are bounded by "
        "characters sent. Prices double from 2027-01-01.",
        ("- **Wan / ACE-Step:** no Kaggle/Colab manifests imported yet, so 0 GPU-minutes and $0. Each T4 GPU-hour "
         f"adds ${gpu_usd} (Kaggle's 2×T4 = ${2 * gpu_usd:.2f} per wall-clock hour). Re-run `make costs` after "
         "`make shots-import` / `make music-import`." if not any(gpu.values()) else
         "- **Wan / ACE-Step:** GPU-minutes include per-clip generation plus model load and prompt encoding."),
        "- Failed and retried calls count towards latency but not towards the equivalents: both providers bill "
        "successful generations (Cloudflare bills neurons used; Gemini bills tokens returned).",
        "",
    ]
    return "\n".join(out)


def _film_estimate(pricing: dict) -> tuple[float, float]:
    """List price of one complete film from scratch, at the current storyboard's settings."""
    p = {k: (v or {}).get("value") for k, v in pricing.items() if isinstance(v, dict)}
    sb = json.loads((ROOT / "storyboard.json").read_text(encoding="utf-8"))
    shots = sb["shots"]
    steps, out_r, in_r = 20, p["flux2_dev_neurons_per_output_tile_step"], p["flux2_dev_neurons_per_input_tile_step"]
    refs = sum(len(s.get("characters") or []) for s in shots)
    portraits = len(sb["characters"])
    lo = steps * (len(shots) * 704 * 1280 / 512 ** 2 * out_r + portraits * 768 * 1024 / 512 ** 2 * out_r + refs * in_r)
    hi = steps * (len(shots) * 6 * out_r + portraits * 4 * out_r + refs * in_r)
    flux = [n * p["cloudflare_usd_per_1k_neurons"] / 1000 for n in (lo, hi)]
    secs = sum(s["duration_s"] for s in shots)  # narration can't be longer than the shots (upper bound)
    chars = sum(len(s["narration_native"]) for s in shots)
    tts = secs * p["gemini_tts_audio_tokens_per_second"] * p["gemini_tts_usd_per_1m_audio_tokens"] / 1e6 \
        + chars * p["gemini_tts_usd_per_1m_text_tokens"] / 1e6
    return flux[0] + tts, flux[1] + tts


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
