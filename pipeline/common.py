"""Shared helpers for every pipeline stage.

- env / secrets      : load_env(), require_env()
- storyboard contract: load_storyboard() validates against schema/storyboard.schema.json
- logging            : log_run() appends one JSON line per model call to runs.jsonl
- caching            : cache_path() -> outputs/<stage>/<shot_id>-<hash8>.<ext>
- retries            : post_json() + run_model() retry 429/5xx/timeouts 3x with backoff
"""

from __future__ import annotations

import hashlib
import json
import os
import base64
import io
import random
import re
import shutil
import sys
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:
    import jsonschema  # noqa: F401  (used in validate_storyboard)
    import requests
except ImportError as _exc:  # run with a Python that lacks the project deps
    sys.exit(
        f"{_exc}. You're running {sys.executable} (Python {sys.version.split()[0]}).\n"
        "Use the project venv: `make setup` once, then `.venv/Scripts/python.exe pipeline/<stage>.py` "
        "(or `source .venv/Scripts/activate`, or the make targets)."
    )

ROOT = Path(__file__).resolve().parent.parent
STORYBOARD = ROOT / "storyboard.json"
SCHEMA = ROOT / "schema" / "storyboard.schema.json"
OUTPUTS = ROOT / "outputs"
RUNS_LOG = ROOT / "runs.jsonl"

MAX_ATTEMPTS = 3
BACKOFF_BASE_S = 2.0
NETWORK_BACKOFF_BASE_S = 10.0  # timeouts / DNS / dropped connections: 10 s, then 20 s
DEFAULT_TIMEOUT_S = 120


# --------------------------------------------------------------------------- env

def load_env() -> None:
    """Load .env from the repo root (never committed). Real env vars win."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    load_dotenv(ROOT / ".env", override=False)


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"Missing {name}. Copy .env.example to .env and fill it in.")
    return value


# -------------------------------------------------------------------- storyboard

def validate_storyboard(data: dict) -> list[str]:
    """Return a list of human-readable schema errors (empty = valid)."""
    import jsonschema

    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    errors = []
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
        where = "/".join(str(p) for p in err.path) or "<root>"
        errors.append(f"{where}: {err.message}")
    return errors


def load_storyboard(path: Path | None = None) -> dict:
    """Load and validate storyboard.json. Exits loudly on any error."""
    path = path or STORYBOARD  # resolved at call time
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"Cannot read {path}: {exc}")
    errors = validate_storyboard(data)
    if errors:
        msg = "\n  ".join(errors)
        sys.exit(f"storyboard.json failed validation ({len(errors)} errors):\n  {msg}")
    return data


def character_descriptions(board: dict, ids: list[str]) -> dict[str, str]:
    by_id = {c["id"]: c["description"] for c in board.get("characters", [])}
    return {i: by_id[i] for i in ids if i in by_id}


# ------------------------------------------------------------------------- cache

def input_hash(inputs: Any) -> str:
    """sha256 of canonical JSON of the inputs; first 8 hex chars."""
    blob = json.dumps(inputs, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8]


def cache_path(stage: str, shot_id: str, inputs: Any, ext: str) -> Path:
    """outputs/<stage>/<shot_id>-<hash8>.<ext>. Pass only inputs that affect the output."""
    path = OUTPUTS / stage / f"{shot_id}-{input_hash(inputs)}.{ext.lstrip('.')}"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def rel(path: Path) -> str:
    """Repo-relative POSIX path for logs/manifests (absolute if outside the repo)."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# ----------------------------------------------------------------------- logging

def log_run(
    *,
    stage: str,
    shot_id: str | None,
    model: str,
    params: dict | None = None,
    seed: int | None = None,
    latency_s: float | None = None,
    cost_usd: float = 0.0,
    status: str,
    cache_hit: bool = False,
    error: str | None = None,
    **extra: Any,
) -> dict:
    """Append one JSON line to runs.jsonl and return it."""
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "stage": stage,
        "shot_id": shot_id,
        "model": model,
        "params": params or {},
        "seed": seed,
        "latency_s": None if latency_s is None else round(latency_s, 3),
        "cost_usd": cost_usd,
        "status": status,
        "cache_hit": cache_hit,
        "error": error,
    }
    record.update(extra)
    with RUNS_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def append_remote_manifest(records: list[dict], stage: str, source: str) -> tuple[int, int]:
    """Append manifest lines produced on a remote GPU (Kaggle/Colab) to runs.jsonl.

    Each line keeps its own fields (latency_s, gpu_minutes, seed, ...); the remote time is
    kept as remote_timestamp. Lines already logged (same run_id, worker, shot_id, phase)
    are skipped, so importing the same zip twice is harmless. Returns (appended, skipped).
    """
    def key(r: dict) -> tuple:
        return (r.get("run_id"), r.get("worker"), r.get("shot_id"), (r.get("params") or {}).get("phase"))

    seen = set()
    if RUNS_LOG.exists():
        for line in RUNS_LOG.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("run_id"):
                seen.add(key(r))

    appended = 0
    for rec in records:
        if key(rec) in seen:
            continue
        core = {k: rec.get(k) for k in ("shot_id", "model", "seed", "latency_s", "status", "error")}
        extra = {k: v for k, v in rec.items()
                 if k not in core and k not in ("timestamp", "stage", "cost_usd", "params", "cache_hit")}
        log_run(stage=stage, cost_usd=rec.get("cost_usd") or 0.0, params=rec.get("params") or {},
                cache_hit=bool(rec.get("cache_hit")), source=source,
                remote_timestamp=rec.get("timestamp"), **core, **extra)
        seen.add(key(rec))
        appended += 1
    return appended, len(records) - appended


# ----------------------------------------------------------------------- retries

class RetryableError(Exception):
    """429, 5xx, timeouts, connection drops."""


class FatalError(Exception):
    """4xx (other than 429) and anything else not worth retrying."""


class QuotaExhausted(FatalError):
    """Daily quota used up: stop the whole stage, every further call would fail too."""


def post_json(
    url: str,
    *,
    headers: dict | None = None,
    payload: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> requests.Response:
    """POST JSON; classify failures as RetryableError or FatalError."""
    return _post(url, headers=headers, json=payload, timeout=timeout)


def post_multipart(
    url: str,
    *,
    headers: dict | None = None,
    fields: dict[str, Any] | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> requests.Response:
    """POST multipart/form-data. Text fields are sent as parts too, so the body is
    multipart even with no files (requests would otherwise urlencode them)."""
    parts: list[tuple[str, tuple]] = [(k, (None, str(v))) for k, v in (fields or {}).items()]
    parts += [(k, v) for k, v in (files or {}).items()]
    return _post(url, headers=headers, files=parts, timeout=timeout)


def _post(url: str, *, timeout: float, **kwargs: Any) -> requests.Response:
    try:
        resp = requests.post(url, timeout=timeout, **kwargs)
    except (requests.Timeout, requests.ConnectionError) as exc:
        err = RetryableError(f"{type(exc).__name__}: {exc}")
        err.network = True  # type: ignore[attr-defined]  # longer backoff: wait out a network blip
        raise err from exc
    # Retry-After header, or Gemini's "retryDelay": "37s" in the error body.
    retry_after = resp.headers.get("Retry-After")
    if not retry_after:
        m = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', resp.text)
        retry_after = m.group(1) if m else None
    if resp.status_code == 429 and _is_daily_quota(resp.text, retry_after):
        wait = f"; resets in ~{float(retry_after) / 3600:.1f} h" if retry_after else ""
        raise QuotaExhausted(f"HTTP 429: daily quota exhausted ({_quota_info(resp.text)}){wait}. "
                             "Retrying won't help until it resets.")
    if resp.status_code == 429 or resp.status_code >= 500:
        info = _quota_info(resp.text)
        err = RetryableError(f"HTTP {resp.status_code}: " + (info if info else resp.text[:300]))
        err.retry_after = retry_after  # type: ignore[attr-defined]
        raise err
    if resp.status_code >= 400:
        raise FatalError(f"HTTP {resp.status_code}: {resp.text[:500]}")
    return resp


def _is_daily_quota(body: str, retry_after: str | None = None) -> bool:
    """A quota that resets daily, so retries within this run are pointless:
    Cloudflare Workers AI neuron limit (code 4006), Gemini *PerDay* quotas, or any
    429 that asks us to wait more than 10 minutes."""
    if '"code":4006' in body.replace(" ", "") or "daily free allocation" in body:
        return True
    if re.search(r'"quotaId":\s*"[^"]*PerDay', body):
        return True
    try:
        return retry_after is not None and float(retry_after) > 600
    except ValueError:
        return False


def _quota_info(body: str) -> str:
    """'quota GenerateRequestsPerDayPerProjectPerModel-FreeTier, limit 10' from a Gemini 429
    body (the message text alone doesn't say which quota), or the first message line."""
    qid = re.search(r'"quotaId":\s*"([^"]+)"', body)
    val = re.search(r'"quotaValue":\s*"?(\d+)', body)
    if qid:
        return f"quota {qid.group(1)}" + (f", limit {val.group(1)}" if val else "")
    msg = re.search(r'"message":\s*"([^"\\]*)', body)
    return msg.group(1)[:200] if msg else ""


def _backoff_seconds(attempt: int, exc: Exception) -> float:
    retry_after = getattr(exc, "retry_after", None)
    if retry_after:
        try:
            return min(float(retry_after), 60.0)
        except ValueError:
            pass
    base = NETWORK_BACKOFF_BASE_S if getattr(exc, "network", False) else BACKOFF_BASE_S
    return base * (2 ** (attempt - 1)) + random.uniform(0, 0.5)


def run_model(
    fn: Callable[[], bytes],
    *,
    stage: str,
    shot_id: str | None,
    model: str,
    params: dict | None = None,
    seed: int | None = None,
    out_path: Path | None = None,
    cost_usd: float | Callable[[], float] = 0.0,
    force: bool = False,
) -> tuple[Path | None, dict]:
    """Run one model call with caching, retries and logging.

    fn() performs the request and returns the output bytes. If out_path exists
    (and not force) the call is skipped and logged with cache_hit=true.
    Each failed attempt is logged; the final outcome is logged once more.
    Returns (out_path, final_log_record). Raises the last error if all attempts fail.
    """
    common = dict(stage=stage, shot_id=shot_id, model=model, params=params, seed=seed)

    if out_path is not None and out_path.exists() and not force:
        rec = log_run(**common, latency_s=0.0, status="ok", cache_hit=True)
        return out_path, rec

    last_exc: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t0 = time.perf_counter()
        try:
            data = fn()
        except RetryableError as exc:
            last_exc = exc
            latency = time.perf_counter() - t0
            final = attempt == MAX_ATTEMPTS
            log_run(**common, latency_s=latency, status="failed" if final else "retry",
                    error=str(exc), attempt=attempt)
            if final:
                break
            wait = _backoff_seconds(attempt, exc)
            print(f"  [{stage}/{shot_id}] attempt {attempt} failed ({exc}); retrying in {wait:.1f}s",
                  file=sys.stderr)
            time.sleep(wait)
            continue
        except Exception as exc:  # FatalError or bug: don't retry
            log_run(**common, latency_s=time.perf_counter() - t0, status="failed",
                    error=f"{type(exc).__name__}: {exc}", attempt=attempt)
            raise

        latency = time.perf_counter() - t0
        if out_path is not None:
            write_atomic(out_path, data)
        cost = cost_usd() if callable(cost_usd) else cost_usd
        rec = log_run(**common, latency_s=latency, cost_usd=cost, status="ok",
                      cache_hit=False, attempt=attempt)
        return out_path, rec

    assert last_exc is not None
    raise last_exc


# ------------------------------------------------------------------------ gemini

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def gemini_generate(model: str, payload: dict, timeout: float = DEFAULT_TIMEOUT_S) -> dict:
    resp = post_json(
        f"{GEMINI_BASE}/{model}:generateContent",
        headers={"x-goog-api-key": require_env("GEMINI_API_KEY")},
        payload=payload,
        timeout=timeout,
    )
    return resp.json()


def gemini_first_part(body: dict) -> dict:
    try:
        return body["candidates"][0]["content"]["parts"][0]
    except (KeyError, IndexError) as exc:
        raise FatalError(f"Unexpected Gemini response: {str(body)[:400]}") from exc


def pcm_to_wav(pcm: bytes, rate: int, channels: int = 1, sampwidth: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(sampwidth)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def gemini_tts(model: str, voice: str, prompt: str) -> bytes:
    """One Gemini TTS call; returns a WAV file (the API returns raw 16-bit PCM).
    `prompt` is spoken verbatim: don't prepend English directions, they get voiced."""
    body = gemini_generate(model, {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    })
    inline = gemini_first_part(body).get("inlineData") or {}
    if "data" not in inline:
        raise FatalError(f"No audio in TTS response: {str(body)[:400]}")
    m = re.search(r"rate=(\d+)", inline.get("mimeType", ""))
    return pcm_to_wav(base64.b64decode(inline["data"]), int(m.group(1)) if m else 24000)


# ------------------------------------------------------------------- framing

LANDSCAPE_SIZE = (1920, 1080)
DEFAULT_CROP_FOCUS_Y = 0.4  # faces in the 9:16 keyframes usually sit a bit above centre


def landscape_crop_box(width: int, height: int, focus_y: float = DEFAULT_CROP_FOCUS_Y
                       ) -> tuple[int, int, int, int]:
    """Largest 16:9 box (x, y, w, h) inside a portrait frame, full width, centred
    vertically on focus_y (0 = top, 1 = bottom) and clamped to the frame.
    Shared by keyframes (stills) and assemble (Wan clips via ffmpeg crop) so both match."""
    crop_w = width
    crop_h = min(height, round(width * 9 / 16))
    crop_h -= crop_h % 2  # even, for yuv420p video
    top = round(focus_y * height - crop_h / 2)
    top = max(0, min(top, height - crop_h))
    return 0, top, crop_w, crop_h


def cloudflare_ai_url(model: str) -> str:
    account = require_env("CLOUDFLARE_ACCOUNT_ID")
    return f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"


def cloudflare_headers() -> dict:
    return {"Authorization": f"Bearer {require_env('CLOUDFLARE_API_TOKEN')}"}


def cloudflare_image(resp: requests.Response) -> bytes:
    """Decode {"result": {"image": "<base64>"}} from a Workers AI image model."""
    try:
        body = resp.json()
    except ValueError as exc:
        raise FatalError(f"Non-JSON Cloudflare response: {resp.text[:300]}") from exc
    if body.get("success") is False:
        raise FatalError(f"Cloudflare error: {body.get('errors')}")
    image = (body.get("result") or {}).get("image")
    if not image:
        raise FatalError(f"No image in Cloudflare response: {str(body)[:400]}")
    return base64.b64decode(image)


def wav_duration(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


# ------------------------------------------------------------------------ ffmpeg

def media_seconds(path: Path) -> float | None:
    """Duration of an audio/video file, parsed from ffmpeg's header dump (no ffprobe needed)."""
    import subprocess
    res = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def ffmpeg_exe() -> str:
    """FFMPEG_BIN env var, else ffmpeg on PATH, else the imageio-ffmpeg bundled binary."""
    explicit = os.environ.get("FFMPEG_BIN", "").strip()
    if explicit:
        return explicit
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        sys.exit(f"ffmpeg not found (PATH, FFMPEG_BIN or imageio-ffmpeg): {exc}")
