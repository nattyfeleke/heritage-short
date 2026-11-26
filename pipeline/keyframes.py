"""Stage: keyframes. Cloudflare Workers AI FLUX, one still per shot (9:16).

1. Reference sheets: one front-facing portrait per character in storyboard.characters,
   from the character description + style_block, at the character's seed.
   -> outputs/refs/<character>-<hash8>.png
2. Shot keyframes: framing + image_prompt + descriptions of the characters in the
   shot + style_block, at the character's seed, with those characters' reference
   portraits attached as input images (FLUX.2 supports up to 4, each < 512x512).
   -> outputs/keyframes/<shot_id>-<hash8>.png
3. Contact sheet: reference portraits on top, all shots below, labelled.
   -> outputs/keyframes/contact_sheet.jpg (rebuilt every run; missing shots shown grey)
4. 16:9 frames for the landscape export, cropped from the 9:16 keyframe (no extra
   model calls; see ARCHITECTURE.md for the tradeoff). Full-width crop centred on
   shots[].crop_focus_y (default 0.4), upscaled to 1920x1080.
   -> outputs/keyframes_16x9/<shot_id>-<hash8>.png + contact_sheet_16x9.jpg

Seed per shot: shots[].seed if set, else the seed of the shot's first character,
else a stable number derived from the shot id. Hash = everything sent to the model
(prompt, seed, size, steps, model) plus the names (= hashes) of the attached reference
portraits, so regenerating a portrait re-renders only the shots that use it.
Every call (and every cache hit) is logged to runs.jsonl by common.run_model.

With a model other than FLUX.2 (e.g. flux-1-schnell) there are no reference images,
no seed/size control in the documented API: prompt + steps only.

    python pipeline/keyframes.py            # refs, then all shots
    python pipeline/keyframes.py refs       # reference sheets only
    python pipeline/keyframes.py s03 s10    # refs (cached) + these shots
    python pipeline/keyframes.py sheet      # rebuild 16:9 crops + contact sheets only (no calls)
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import common
from common import (
    cache_path, cloudflare_ai_url, cloudflare_headers, cloudflare_image, load_env,
    DEFAULT_CROP_FOCUS_Y, LANDSCAPE_SIZE, QuotaExhausted, landscape_crop_box, load_storyboard,
    post_json, post_multipart, run_model, write_atomic,
)

STAGE = "keyframes"
REFS_DIR = "refs"  # outputs/refs/
LANDSCAPE_DIR = "keyframes_16x9"  # outputs/keyframes_16x9/ (derived locally, no model calls)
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
        "ref_width": 768,   # 3:4 portrait; uploaded downscaled to 372x496
        "ref_height": 1024,
        "steps": int(os.environ.get("KEYFRAME_STEPS", 20 if "flux-2" in model else 4)),
    }


# ------------------------------------------------------------------- prompts

def ref_prompt(character: dict, style_block: str) -> str:
    return (
        f"character reference portrait of one person: {character['description']}. "
        "Front-facing, looking straight at the camera, head and shoulders, centered, "
        "neutral relaxed expression, plain light neutral background, soft even lighting. "
        f"{style_block}"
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
            "out": cache_path(REFS_DIR, c["id"], {"model": cfg["model"], "seed": c["seed"], **params}, "png")}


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
    except QuotaExhausted:
        raise  # stop the whole stage: every remaining call would fail the same way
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


# ------------------------------------------------------------- contact sheet

CELL_W, CELL_H, LABEL_H, PAD, COLS = 240, 427, 30, 12, 6  # cells are 9:16
BG, CELL_BG, TEXT, DIM = (24, 24, 24), (60, 60, 60), (235, 235, 235), (150, 150, 150)


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _cell(path: Path | None, label: str, sub: str) -> Image.Image:
    cell = Image.new("RGB", (CELL_W, CELL_H + LABEL_H), BG)
    draw = ImageDraw.Draw(cell)
    if path is not None and path.exists():
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((CELL_W, CELL_H))  # fit, keep aspect
            cell.paste(im, ((CELL_W - im.width) // 2, CELL_H - im.height))  # sit on the label
    else:
        draw.rectangle([0, 0, CELL_W - 1, CELL_H - 1], fill=CELL_BG)
        draw.text((CELL_W // 2, CELL_H // 2), "missing", fill=DIM, font=_font(20), anchor="mm")
    draw.text((4, CELL_H + 4), label, fill=TEXT, font=_font(16))
    draw.text((CELL_W - 4, CELL_H + 6), sub, fill=DIM, font=_font(12), anchor="ra")
    return cell


def write_contact_sheet(board: dict, cfg: dict) -> Path:
    """Reference portraits in the first row, then every shot in storyboard order."""
    rows: list[list[Image.Image]] = [[
        _cell(ref_job(board, c, cfg)["out"], f"ref: {c['id']}", f"seed {c['seed']}")
        for c in board["characters"]
    ]]
    shot_cells = []
    for shot in board["shots"]:
        job = shot_job(board, shot, cfg)
        who = ", ".join(shot["characters"]) or "no characters"
        shot_cells.append(_cell(job["out"], shot["id"], f"{who} | seed {job['seed']}"))
    rows += [shot_cells[i:i + COLS] for i in range(0, len(shot_cells), COLS)]

    cols = max(len(r) for r in rows)
    w = PAD + cols * (CELL_W + PAD)
    h = PAD + len(rows) * (CELL_H + LABEL_H + PAD)
    sheet = Image.new("RGB", (w, h), BG)
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            sheet.paste(cell, (PAD + c * (CELL_W + PAD), PAD + r * (CELL_H + LABEL_H + PAD)))

    out = common.OUTPUTS / STAGE / "contact_sheet.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return out


# ------------------------------------------------------------ 16:9 crops

def landscape_path(board: dict, shot: dict, cfg: dict | None = None) -> Path:
    """16:9 frame for a shot; hash = source keyframe (its name is its hash) + crop params."""
    src = shot_job(board, shot, cfg or settings())["out"]
    focus = float(shot.get("crop_focus_y", DEFAULT_CROP_FOCUS_Y))
    return cache_path(LANDSCAPE_DIR, shot["id"],
                      {"source": src.name, "focus_y": focus, "size": list(LANDSCAPE_SIZE)}, "png")


def derive_landscape(board: dict, cfg: dict) -> tuple[int, int]:
    """Crop every existing 9:16 keyframe to 16:9. Local Pillow work, not a model call,
    so nothing goes to runs.jsonl. Returns (created, missing_source)."""
    created = missing = 0
    for shot in board["shots"]:
        src = shot_job(board, shot, cfg)["out"]
        out = landscape_path(board, shot, cfg)
        if out.exists():
            continue
        if not src.exists():
            missing += 1
            continue
        with Image.open(src) as im:
            im = im.convert("RGB")
            x, y, w, h = landscape_crop_box(im.width, im.height,
                                            float(shot.get("crop_focus_y", DEFAULT_CROP_FOCUS_Y)))
            frame = im.crop((x, y, x + w, y + h)).resize(LANDSCAPE_SIZE, Image.LANCZOS)
        buf = io.BytesIO()
        frame.save(buf, format="PNG")
        write_atomic(out, buf.getvalue())
        created += 1
    return created, missing


def write_landscape_sheet(board: dict, cfg: dict, cols: int = 3) -> Path:
    """All 16:9 frames in a grid, labelled with shot id and crop focus."""
    cw, ch, lh = 480, 270, 26
    n = len(board["shots"])
    rows = (n + cols - 1) // cols
    sheet = Image.new("RGB", (PAD + cols * (cw + PAD), PAD + rows * (ch + lh + PAD)), BG)
    draw = ImageDraw.Draw(sheet)
    for i, shot in enumerate(board["shots"]):
        x = PAD + (i % cols) * (cw + PAD)
        y = PAD + (i // cols) * (ch + lh + PAD)
        path = landscape_path(board, shot, cfg)
        if path.exists():
            with Image.open(path) as im:
                sheet.paste(im.convert("RGB").resize((cw, ch), Image.LANCZOS), (x, y))
        else:
            draw.rectangle([x, y, x + cw - 1, y + ch - 1], fill=CELL_BG)
            draw.text((x + cw // 2, y + ch // 2), "missing", fill=DIM, font=_font(20), anchor="mm")
        focus = float(shot.get("crop_focus_y", DEFAULT_CROP_FOCUS_Y))
        draw.text((x + 4, y + ch + 4), shot["id"], fill=TEXT, font=_font(16))
        draw.text((x + cw - 4, y + ch + 6), f"{shot['framing']} | focus_y {focus:.2f}",
                  fill=DIM, font=_font(12), anchor="ra")
    out = common.OUTPUTS / STAGE / "contact_sheet_16x9.jpg"
    sheet.save(out, quality=88)
    return out


def write_review_outputs(board: dict, cfg: dict) -> None:
    sheet = write_contact_sheet(board, cfg)
    created, missing = derive_landscape(board, cfg)
    sheet16 = write_landscape_sheet(board, cfg)
    print(f"Contact sheets: {common.rel(sheet)}, {common.rel(sheet16)} "
          f"(16:9 crops: {created} new, {missing} waiting for a keyframe)")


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

    if argv == ["sheet"]:  # 16:9 crops + contact sheets only, no model calls
        write_review_outputs(board, cfg)
        return 0

    refs_only = argv in (["refs"], ["ref"])
    only = None if refs_only else (set(argv) or None)
    ids = {s["id"] for s in board["shots"]}
    if only and only - ids:
        sys.exit(f"Unknown shot id(s): {', '.join(sorted(only - ids))}")

    print(f"Keyframes: model={cfg['model']} {cfg['width']}x{cfg['height']} steps={cfg['steps']} "
          f"refs={'yes' if cfg['supports_refs'] else 'no'}")
    try:
        failed = generate_refs(board, cfg)
        if not refs_only:
            failed += generate_shots(board, cfg, only)
    except QuotaExhausted as exc:
        print(f"STOPPED: {exc}\nCloudflare's free allocation resets daily at 00:00 UTC; "
              "re-run then (finished images are cached).", file=sys.stderr)
        failed = ["quota"]

    print(f"Refs in {common.rel(common.OUTPUTS / REFS_DIR)}, keyframes in "
          f"{common.rel(common.OUTPUTS / STAGE)}")
    write_review_outputs(board, cfg)
    if failed:
        print(f"{len(failed)} failed: {', '.join(failed)}. Re-run to retry; finished images "
              "are cached.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
