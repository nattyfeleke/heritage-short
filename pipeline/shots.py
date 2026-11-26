"""Stage: shots. Wan 2.2 TI2V-5B image-to-video clips, rendered on Kaggle (2x T4).

There is no local GPU, so this stage is a round trip (see docs/kaggle.md):

    python pipeline/shots.py export         # -> outputs/shots/kaggle/shots_job.json + shots_job.zip
      ... upload the zip to Kaggle, run notebooks/wan22_shots.ipynb, download wan22_clips.zip ...
    python pipeline/shots.py import <zip>   # -> outputs/shots/<shot_id>-<hash8>.mp4 + runs.jsonl
    python pipeline/shots.py status         # which video shots have clips (default; never fails)

Only shots with render == "video" are exported. All generation settings (resolution,
fps, steps, frame count, prompt, seed) are decided HERE and written into the job; the
notebook just executes them. Each job entry carries input_hash = hash of everything
that affects the clip (keyframe file, prompt, negative prompt, seed, model, settings,
frame count). On import the hash is recomputed from the current storyboard and
keyframes; a clip whose hash no longer matches (storyboard or keyframe changed since
export) is reported as stale and not imported.

Clip length: Wan 2.2 is trained on ~5 s clips, so frames = min(duration_s * fps, 121)
(rounded to 4n+1). Longer shots are filled in by assemble (slow-down / hold).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import common
from common import ffmpeg_exe, input_hash, load_env, load_storyboard, log_run, rel
from keyframes import keyframe_path, shot_seed
from narration import shot_timings

STAGE = "shots"
KAGGLE_DIR = "kaggle"  # outputs/shots/kaggle/
JOB_NAME = "shots_job.json"

SETTINGS = {
    "model": "wan2.2-ti2v-5b",
    "model_id": "Wan-AI/Wan2.2-TI2V-5B-Diffusers",
    # 480p, 9:16. Multiples of 32 (VAE 16x + patch 2). Keyframes are 704x1280 (0.55),
    # 480x864 is 0.556, so the notebook's cover-crop trims ~1% of the width.
    "width": 480,
    "height": 864,
    "fps": 24,
    "steps": 30,
    "guidance_scale": 5.0,
    "max_frames": 121,  # ~5 s at 24 fps; Wan 2.2's training length
    "dtype": "float16",  # T4 has no fast bf16
    "negative_prompt": (
        "blurry, low quality, distorted face, deformed hands, extra fingers, flicker, "
        "jitter, text, subtitles, watermark, logo, photorealistic"
    ),
}


# --------------------------------------------------------------------- inputs

def num_frames(duration_s: float, fps: int, max_frames: int) -> int:
    """Wan needs 4n+1 frames; cap at max_frames."""
    target = max(5, round(duration_s * fps))
    frames = 4 * round((target - 1) / 4) + 1
    return min(frames, max_frames)


def clip_prompt(shot: dict, board: dict) -> str:
    """Motion first (what should move), then the scene and the style, so Wan keeps the look."""
    return (f"{shot['motion_prompt'].rstrip('.')}. {shot['image_prompt'].rstrip('.')}. "
            f"{board['style_block']}")


def shot_entry(board: dict, shot: dict, durations: dict[str, float]) -> dict:
    """Everything the notebook needs for one clip, plus the cache hash of those inputs."""
    by_id = {c["id"]: c for c in board["characters"]}
    chars = [by_id[cid] for cid in shot["characters"]]
    kf = keyframe_path(board, shot)
    s = SETTINGS
    frames = num_frames(durations[shot["id"]], s["fps"], s["max_frames"])
    entry = {
        "shot_id": shot["id"],
        "keyframe": f"keyframes/{shot['id']}.png",  # path inside the zip
        "keyframe_source": kf.name,                  # local cache name (contains its hash)
        "motion_prompt": shot["motion_prompt"],
        "prompt": clip_prompt(shot, board),
        "seed": shot_seed(shot, chars),
        "duration_s": durations[shot["id"]],
        "num_frames": frames,
        "clip_s": round(frames / s["fps"], 3),
    }
    hashed = {k: entry[k] for k in ("keyframe_source", "prompt", "seed", "num_frames")}
    hashed.update({k: s[k] for k in ("model_id", "width", "height", "fps", "steps",
                                     "guidance_scale", "dtype", "negative_prompt")})
    entry["input_hash"] = input_hash(hashed)
    return entry


def clip_path(shot_id: str, entry_hash: str) -> Path:
    """outputs/shots/<shot_id>-<hash8>.mp4 (same layout as common.cache_path)."""
    path = common.OUTPUTS / STAGE / f"{shot_id}-{entry_hash}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def current_entries(board: dict) -> dict[str, dict]:
    durations = {r["id"]: r["duration_s"] for r in shot_timings(board, require_audio=False)}
    return {s["id"]: shot_entry(board, s, durations)
            for s in board["shots"] if s.get("render") == "video"}


def shot_clip_path(board: dict, shot: dict) -> Path | None:
    """For assemble: the current clip for a video shot, or None (-> Ken Burns fallback)."""
    if shot.get("render") != "video":
        return None
    entry = current_entries(board).get(shot["id"])
    path = clip_path(shot["id"], entry["input_hash"]) if entry else None
    return path if path and path.exists() else None


# --------------------------------------------------------------------- export

def cmd_export(board: dict, include_done: bool) -> int:
    entries = current_entries(board)
    out_dir = common.OUTPUTS / STAGE / KAGGLE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    job_shots, missing_kf, done = [], [], []
    for sid, e in entries.items():
        kf = common.OUTPUTS / "keyframes" / e["keyframe_source"]
        if not kf.exists():
            missing_kf.append(sid)
        elif clip_path(sid, e["input_hash"]).exists() and not include_done:
            done.append(sid)
        else:
            job_shots.append(e)

    if missing_kf:
        print(f"  skipped (no keyframe yet, run `make keyframes`): {', '.join(missing_kf)}",
              file=sys.stderr)
    if done:
        print(f"  skipped (clip already imported; --all to re-render): {', '.join(done)}")
    if not job_shots:
        print("Nothing to export.")
        return 0 if not missing_kf else 1

    job = {
        "version": 1,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "settings": SETTINGS,
        "shots": job_shots,
    }
    job_file = out_dir / JOB_NAME
    job_file.write_text(json.dumps(job, indent=2, ensure_ascii=False), encoding="utf-8")
    zip_file = out_dir / "shots_job.zip"
    with zipfile.ZipFile(zip_file, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(job_file, JOB_NAME)
        for e in job_shots:
            z.write(common.OUTPUTS / "keyframes" / e["keyframe_source"], e["keyframe"])

    frames = sum(e["num_frames"] for e in job_shots)
    print(f"Exported {len(job_shots)} shot(s): {', '.join(e['shot_id'] for e in job_shots)}")
    print(f"  {rel(job_file)}\n  {rel(zip_file)} ({zip_file.stat().st_size // 1024} KB)")
    print(f"  {frames} frames at {SETTINGS['width']}x{SETTINGS['height']}, {SETTINGS['steps']} steps. "
          "Next: upload the zip to Kaggle (docs/kaggle.md).")
    return 0


# --------------------------------------------------------------------- import

def _probe_seconds(path: Path) -> float | None:
    res = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def _logged_keys() -> set[tuple]:
    """(run_id, worker, shot_id, phase) already in runs.jsonl, so re-importing a zip
    doesn't duplicate log lines."""
    keys = set()
    if common.RUNS_LOG.exists():
        for line in common.RUNS_LOG.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("run_id"):
                keys.add((r["run_id"], r.get("worker"), r.get("shot_id"),
                          (r.get("params") or {}).get("phase")))
    return keys


def cmd_import(board: dict, zip_path: Path) -> int:
    if not zip_path.exists():
        sys.exit(f"{zip_path} not found")
    entries = current_entries(board)
    with zipfile.ZipFile(zip_path) as z:
        names = {Path(n).name: n for n in z.namelist() if not n.endswith("/")}
        if "manifest.jsonl" not in names:
            sys.exit(f"{zip_path.name} has no manifest.jsonl; is this the notebook's output zip?")
        manifest = [json.loads(l) for l in z.read(names["manifest.jsonl"]).decode("utf-8").splitlines()
                    if l.strip()]

        imported, stale, failed, already = [], [], [], []
        for rec in manifest:
            sid = rec.get("shot_id")
            if not sid or rec.get("cache_hit"):
                continue  # load/encode lines, or a clip the notebook skipped
            if rec.get("status") != "ok":
                failed.append(f"{sid} ({(rec.get('error') or '')[:80]})")
                continue
            cur = entries.get(sid)
            if cur is None or cur["input_hash"] != rec.get("input_hash"):
                why = "no longer render=video" if cur is None else "inputs changed since export"
                stale.append(f"{sid} ({why})")
                continue
            member = names.get(f"{sid}.mp4")
            if member is None:
                failed.append(f"{sid} (clip missing from zip)")
                continue
            dest = clip_path(sid, cur["input_hash"])
            if dest.exists():
                already.append(sid)
                continue
            tmp = dest.with_suffix(".mp4.part")
            with z.open(member) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(dest)
            secs = _probe_seconds(dest)
            imported.append(f"{sid} -> {dest.name}" + (f" ({secs:.2f}s)" if secs else ""))

    # Append every manifest line (clips, model load, prompt encoding) to runs.jsonl once.
    seen, appended = _logged_keys(), 0
    for rec in manifest:
        key = (rec.get("run_id"), rec.get("worker"), rec.get("shot_id"),
               (rec.get("params") or {}).get("phase"))
        if key in seen:
            continue
        fields = {k: rec.get(k) for k in ("shot_id", "model", "params", "seed", "latency_s",
                                          "status", "cache_hit", "error")}
        extra = {k: v for k, v in rec.items()
                 if k not in fields and k not in ("timestamp", "stage", "cost_usd")}
        fields.update(params=fields["params"] or {}, cache_hit=bool(fields["cache_hit"]))
        log_run(stage=STAGE, cost_usd=rec.get("cost_usd") or 0.0, source="kaggle",
                remote_timestamp=rec.get("timestamp"), **fields, **extra)
        seen.add(key)
        appended += 1

    for label, items in (("imported", imported), ("already present", already),
                         ("STALE, not imported", stale), ("failed on Kaggle", failed)):
        if items:
            print(f"{label}:\n  " + "\n  ".join(items))
    gpu_min = sum(r.get("gpu_minutes") or 0 for r in manifest)
    print(f"runs.jsonl: +{appended} line(s) ({len(manifest) - appended} already logged); "
          f"GPU time in this zip: {gpu_min:.1f} GPU-minutes")
    if stale:
        print("Re-run `make shots-export` and render the stale shots again.", file=sys.stderr)
    return 1 if (stale or failed) else 0


# --------------------------------------------------------------------- status

def cmd_status(board: dict) -> int:
    entries = current_entries(board)
    print(f"{len(entries)} video shot(s); missing clips fall back to Ken Burns in assemble.")
    for sid, e in entries.items():
        kf = (common.OUTPUTS / "keyframes" / e["keyframe_source"]).exists()
        clip = clip_path(sid, e["input_hash"])
        state = "clip ok" if clip.exists() else ("needs render" if kf else "needs keyframe")
        print(f"  {sid}  {state:<14} {e['num_frames']:>3} frames ({e['clip_s']:.2f}s of "
              f"{e['duration_s']:.2f}s)  {clip.name if clip.exists() else ''}")
    return 0


def main(argv: list[str]) -> int:
    load_env()
    board = load_storyboard()
    cmd = argv[0] if argv else "status"
    if cmd == "export":
        return cmd_export(board, include_done="--all" in argv[1:])
    if cmd == "import":
        if len(argv) < 2:
            sys.exit("usage: python pipeline/shots.py import <wan22_clips.zip>")
        return cmd_import(board, Path(argv[1]))
    if cmd == "status":
        return cmd_status(board)
    sys.exit(f"unknown command {cmd!r}; use export | import <zip> | status")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
