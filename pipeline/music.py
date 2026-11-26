"""Stage: music. ACE-Step 1.5 candidates rendered on Colab (T4), imported here.

    notebooks/acestep_music.ipynb  (Colab)  -> acestep_music.zip
    python pipeline/music.py import <zip>   -> outputs/music/candidate_<n>-<hash8>.wav + runs.jsonl
    python pipeline/music.py status         -> imported candidates + which one is chosen (default)

Hash = the settings the notebook actually used (prompt, bpm, duration, models, steps,
shift, seed, instrumental, LM thinking), read from its manifest, so two runs with
different settings never overwrite each other.

Choosing: listen to the candidates, then set storyboard.json -> music.chosen_candidate
to the file stem, e.g. "candidate_2-1a2b3c4d". Assemble uses exactly that file
(music_path), so the storyboard stays the only contract between stages.
"""

from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

import common
from common import append_remote_manifest, input_hash, load_env, load_storyboard, media_seconds, rel

STAGE = "music"
HASHED_PARAMS = ("prompt", "bpm", "duration_s", "dit_model", "lm_model", "thinking",
                 "inference_steps", "shift", "instrumental")


def candidate_hash(rec: dict) -> str:
    params = rec.get("params") or {}
    return input_hash({**{k: params.get(k) for k in HASHED_PARAMS}, "seed": rec.get("seed")})


def music_dir() -> Path:
    path = common.OUTPUTS / STAGE
    path.mkdir(parents=True, exist_ok=True)
    return path


def music_path(board: dict) -> Path | None:
    """For assemble: the chosen candidate's file, or None if nothing valid is chosen."""
    chosen = ((board.get("music") or {}).get("chosen_candidate") or "").strip()
    if not chosen or chosen.upper().startswith("TODO"):
        return None
    path = music_dir() / (chosen if chosen.endswith(".wav") else f"{chosen}.wav")
    return path if path.exists() else None


# --------------------------------------------------------------------- import

def cmd_import(board: dict, zip_path: Path) -> int:
    if not zip_path.exists():
        sys.exit(f"{zip_path} not found")
    music = board.get("music") or {}
    with zipfile.ZipFile(zip_path) as z:
        names = {Path(n).name: n for n in z.namelist() if not n.endswith("/")}
        if "manifest.jsonl" not in names:
            sys.exit(f"{zip_path.name} has no manifest.jsonl; is this the notebook's output zip?")
        manifest = [json.loads(l) for l in z.read(names["manifest.jsonl"]).decode("utf-8").splitlines()
                    if l.strip()]

        imported, already, failed, notes = [], [], [], set()
        for rec in manifest:
            cid = rec.get("shot_id")  # "candidate_1" .. (shot_id is the generic per-item field)
            if not cid:
                continue  # model-load line
            if rec.get("status") != "ok":
                failed.append(f"{cid} ({(rec.get('error') or '')[:100]})")
                continue
            params = rec.get("params") or {}
            if params.get("prompt") != music.get("prompt"):
                notes.add("prompt differs from storyboard.music.prompt")
            if music.get("bpm") and params.get("bpm") != music.get("bpm"):
                notes.add("bpm differs from storyboard.music.bpm")
            member = names.get(rec.get("file") or f"{cid}.wav")
            if member is None:
                failed.append(f"{cid} (file missing from zip)")
                continue
            dest = music_dir() / f"{cid}-{candidate_hash(rec)}.wav"
            if dest.exists():
                already.append(dest.stem)
                continue
            tmp = dest.with_suffix(".wav.part")
            with z.open(member) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(dest)
            secs = media_seconds(dest)
            imported.append(f"{dest.stem}  seed {rec.get('seed')}  "
                            f"{secs:.1f}s" if secs else dest.stem)

    appended, skipped = append_remote_manifest(manifest, STAGE, source="colab")

    for label, items in (("imported", imported), ("already present", already),
                         ("failed on Colab", failed)):
        if items:
            print(f"{label}:\n  " + "\n  ".join(items))
    for n in sorted(notes):
        print(f"  note: {n} (generated from different settings than the current storyboard)",
              file=sys.stderr)
    gpu_min = sum(r.get("gpu_minutes") or 0 for r in manifest)
    print(f"runs.jsonl: +{appended} line(s) ({skipped} already logged); "
          f"GPU time in this zip: {gpu_min:.1f} GPU-minutes")
    if imported or already:
        example = (imported or already)[0].split()[0]
        print(f'Listen in {rel(music_dir())}, then set storyboard.json -> music.chosen_candidate, '
              f'e.g. "{example}"')
    return 1 if failed else 0


# --------------------------------------------------------------------- status

def cmd_status(board: dict) -> int:
    files = sorted(music_dir().glob("candidate_*.wav"))
    chosen = (board.get("music") or {}).get("chosen_candidate", "")
    print(f"{len(files)} candidate(s) in {rel(music_dir())}")
    for f in files:
        secs = media_seconds(f)
        mark = "  <- chosen" if f.stem == chosen or f.name == chosen else ""
        print(f"  {f.stem}  {secs:.1f}s{mark}" if secs else f"  {f.stem}{mark}")
    if music_path(board):
        print(f"chosen: {chosen}")
    elif not chosen or chosen.upper().startswith("TODO"):
        print("chosen: none yet (set storyboard.json -> music.chosen_candidate); "
              "assemble will run without music")
    else:
        print(f"chosen: {chosen!r} NOT FOUND in {rel(music_dir())}; assemble will run without music",
              file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    load_env()
    board = load_storyboard()
    cmd = argv[0] if argv else "status"
    if cmd == "import":
        if len(argv) < 2:
            sys.exit("usage: python pipeline/music.py import <acestep_music.zip>")
        return cmd_import(board, Path(argv[1]))
    if cmd == "status":
        return cmd_status(board)
    sys.exit(f"unknown command {cmd!r}; use import <zip> | status")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
