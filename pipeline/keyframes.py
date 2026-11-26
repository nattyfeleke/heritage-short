"""Stage: keyframes. Cloudflare Workers AI FLUX, one still per shot (9:16).

1. Reference sheets: one per character (front full body + head-and-shoulders
   portrait), from the character description + style_block, at the character's seed.
   -> outputs/keyframes/ref_<character>-<hash8>.png
2. Shot keyframes: framing + image_prompt + descriptions of the characters in the
   shot + style_block, at a fixed seed, with those characters' reference sheets
   attached as input images (FLUX.2 supports up to 4, each < 512x512).
   -> outputs/keyframes/<shot_id>-<hash8>.png

Seed per shot: shots[].seed if set, else the seed of the shot's first character,
else a stable number derived from the shot id. Hash = everything sent to the model
(prompt, seed, size, steps, model) plus the hashes of the attached reference sheets,
so regenerating a sheet re-renders only the shots that use it.

With a model other than FLUX.2 (e.g. flux-1-schnell) there are no reference images,
no seed/size control in the documented API: prompt + steps only.

    python pipeline/keyframes.py            # refs, then all shots
    python pipeline/keyframes.py refs       # reference sheets only
    python pipeline/keyframes.py s03 s10    # refs (cached) + these shots
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
from pathlib import Path

from PIL import Image

import common
from common import (
    cache_path, cloudflare_ai_url, cloudflare_headers, cloudflare_image, load_env,
    load_storyboard, post_json, post_multipart, run_model,
)

STAGE = "keyframes"
DEFAULT_MODEL = "@cf/black-forest-labs/flux-2-dev"
MAX_REFS = 4
REF_MAX_SIDE = 496  # FLUX.2 on Workers AI: input images must be smaller than 512x512


def settings() -> dict:
    model = os.environ.get("KEYFRAME_MODEL") or DEFAULT_MODEL
    return {
        "model": model,
        "supports_refs": "flux-2" in model,
        # 704x1280 = 9:16 and matches Wan 2.2 TI2V-5B's 720p input size.
        "width": int(os.environ.get("KEYFRAME_WIDTH", 704)),
        "height": int(os.environ.get("KEYFRAME_HEIGHT", 1280)),
        "ref_width": 1024,
        "ref_height": 768,
        "steps": int(os.environ.get("KEYFRAME_STEPS", 20 if "flux-2" in model else 4)),
    }


# ------------------------------------------------------------------- prompts

def ref_prompt(character: dict, style_block: str) -> str:
    return (
        f"character reference sheet of one person: {character['description']}. "
        "Left: full body, standing, front view, neutral relaxed pose. "
        "Right: head-and-shoulders portrait of the same person, facing camera. "
        f"Plain light neutral background, even lighting, same outfit in both views. {style_block}"
    )


def shot_prompt(shot: dict, chars: list[dict], style_block: str, with_refs: bool) -> str:
    parts = [f"{shot['framing'].replace('_', ' ')} shot, vertical 9:16 composition.",
             shot["image_prompt"].rstrip(".") + "."]
    for i, c in enumerate(chars):
        who = f"The {c['id']} is a {c['description']}"
        if with_refs and i < MAX_REFS:
            who += f"; keep their face, hair and clothing exactly as in image {i}"
        parts.append(who + ".")
    parts.append(style_block)
    return " ".join(parts)


def shot_seed(shot: dict, chars: list[dict]) -> int:
    if "seed" in shot:
        return int(shot["seed"])
    if chars:
        return int(chars[0]["seed"])
    return int(hashlib.sha256(shot["id"].encode()).hexdigest()[:8], 16) % 100_000


# --------------------------------------------------------------------- model

def _to_png(data: bytes) -> bytes:
    if data.startswith(b"\x89PNG"):
        return data
    buf = io.BytesIO()
    Image.open(io.BytesIO(data)).save(buf, format="PNG")
    return buf.getvalue()


def _ref_upload(path: Path) -> bytes:
    """Downscale a reference sheet below the 512x512 input limit."""
    img = Image.open(path).convert("RGB")
    img.thumbnail((REF_MAX_SIDE, REF_MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def flux_call(cfg: dict, prompt: str, seed: int, width: int, height: int,
              refs: list[Path]) -> bytes:
    url, headers = cloudflare_ai_url(cfg["model"]), cloudflare_headers()
    if cfg["supports_refs"]:
        files = {f"input_image_{i}": (p.name, _ref_upload(p), "image/png")
                 for i, p in enumerate(refs[:MAX_REFS])}
        resp = post_multipart(url, headers=headers, files=files, fields={
            "prompt": prompt, "seed": seed, "width": width, "height": height,
            "steps": cfg["steps"],
        })
    else:
        # flux-1-schnell: prompt + steps only (sending "seed" is rejected with HTTP 400).
        resp = post_json(url, headers=headers, payload={"prompt": prompt, "steps": cfg["steps"]})
    return _to_png(cloudflare_image(resp))


# ---------------------------------------------------------------------- jobs
# A job = everything one image call needs. The cache path is derived from it, so
# generation and later lookups (keyframe_path) always agree.

def ref_job(board: dict, c: dict, cfg: dict) -> dict:
    prompt = ref_prompt(c, board["style_block"])
    params = {"prompt": prompt, "width": cfg["ref_width"], "height": cfg["ref_height"],
              "steps": cfg["steps"]}
    name = f"ref_{c['id']}"
    return {"name": name, "prompt": prompt, "seed": int(c["seed"]), "params": params,
            "width": cfg["ref_width"], "height": cfg["ref_height"], "refs": [],
            "out": cache_path(STAGE, name, {"model": cfg["model"], "seed": c["seed"], **params}, "png")}


def shot_job(board: dict, shot: dict, cfg: dict) -> dict:
    by_id = {c["id"]: c for c in board["characters"]}
    chars = [by_id[cid] for cid in shot["characters"]]
    refs = [ref_job(board, c, cfg)["out"] for c in chars[:MAX_REFS]] if cfg["supports_refs"] else []
    prompt = shot_prompt(shot, chars, board["style_block"], bool(refs))
    seed = shot_seed(shot, chars)
    params = {"prompt": prompt, "width": cfg["width"], "height": cfg["height"],
              "steps": cfg["steps"], "refs": [p.name for p in refs]}
    return {"name": shot["id"], "prompt": prompt, "seed": seed, "params": params,
            "width": cfg["width"], "height": cfg["height"], "refs": refs,
            "n_chars": len(chars),
            "out": cache_path(STAGE, shot["id"], {"model": cfg["model"], "seed": seed, **params}, "png")}


def keyframe_path(board: dict, shot: dict) -> Path:
    """Expected keyframe file for a shot (used by shots/assemble)."""
    return shot_job(board, shot, settings())["out"]


def run_job(job: dict, cfg: dict) -> bool:
    try:
        path, rec = run_model(
            lambda: flux_call(cfg, job["prompt"], job["seed"], job["width"], job["height"], job["refs"]),
            stage=STAGE, shot_id=job["name"], model=cfg["model"], params=job["params"],
            seed=job["seed"], out_path=job["out"],
        )
    except Exception as exc:
        print(f"[{job['name']}] FAILED: {exc}", file=sys.stderr)
        return False
    _report(job["name"], path, rec)
    return True


# -------------------------------------------------------------------- stages

def generate_refs(board: dict, cfg: dict) -> list[str]:
    jobs = [ref_job(board, c, cfg) for c in board["characters"]]
    return [j["name"] for j in jobs if not run_job(j, cfg)]


def generate_shots(board: dict, cfg: dict, only: set[str] | None) -> list[str]:
    failed = []
    for shot in board["shots"]:
        if only and shot["id"] not in only:
            continue
        job = shot_job(board, shot, cfg)
        missing = [p.name for p in job["refs"] if not p.exists()]
        if missing:
            print(f"[{shot['id']}] skipped: missing reference sheet(s) {', '.join(missing)}",
                  file=sys.stderr)
            failed.append(shot["id"])
            continue
        if cfg["supports_refs"] and job["n_chars"] > MAX_REFS:
            print(f"  warning: {shot['id']} has {job['n_chars']} characters; only the first "
                  f"{MAX_REFS} get reference images", file=sys.stderr)
        if not run_job(job, cfg):
            failed.append(shot["id"])
    return failed


def _report(name: str, path: Path, rec: dict) -> None:
    tag = "cached" if rec["cache_hit"] else f"{rec['latency_s']:.1f}s"
    with Image.open(path) as im:
        print(f"[{name}] {path.name}  {im.width}x{im.height}  ({tag})")


def check_characters(board: dict) -> None:
    known = {c["id"] for c in board["characters"]}
    bad = {f"{s['id']}:{cid}" for s in board["shots"] for cid in s["characters"] if cid not in known}
    if bad:
        sys.exit(f"Shots reference unknown characters: {', '.join(sorted(bad))}")


def main(argv: list[str]) -> int:
    load_env()
    board = load_storyboard()
    check_characters(board)
    cfg = settings()

    refs_only = argv in (["refs"], ["ref"])
    only = None if refs_only else (set(argv) or None)
    ids = {s["id"] for s in board["shots"]}
    if only and only - ids:
        sys.exit(f"Unknown shot id(s): {', '.join(sorted(only - ids))}")

    print(f"Keyframes: model={cfg['model']} {cfg['width']}x{cfg['height']} steps={cfg['steps']} "
          f"refs={'yes' if cfg['supports_refs'] else 'no'}")
    failed = generate_refs(board, cfg)
    if not refs_only:
        failed += generate_shots(board, cfg, only)

    print(f"Outputs in {common.rel(common.OUTPUTS / STAGE)}")
    if failed:
        print(f"{len(failed)} failed: {', '.join(failed)}. Re-run to retry; finished images "
              "are cached.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
