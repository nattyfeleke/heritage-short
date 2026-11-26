"""Smoke test: one call each to Gemini text, Gemini TTS and Cloudflare FLUX.

Always hits the network (force=True) so the latency numbers are real.
Outputs go to outputs/smoke/, every call is logged to runs.jsonl.
Prompts are generic on purpose: no real names, photos or locations.

    python pipeline/smoke.py            # all three
    python pipeline/smoke.py text tts   # a subset
"""

from __future__ import annotations

import base64
import os
import sys

from common import (
    FatalError, cache_path, gemini_first_part, gemini_generate, gemini_tts, load_env,
    load_storyboard, post_json, require_env, run_model, tts_prompt, wav_duration,
)

STAGE = "smoke"


def smoke_text() -> dict:
    model = os.environ.get("GEMINI_TEXT_MODEL", "gemini-3.8-flash")
    prompt = "In one short sentence, describe a warm family kitchen on a birthday morning."
    params = {"prompt": prompt, "temperature": 0.7, "max_output_tokens": 80}

    def call() -> bytes:
        body = gemini_generate(model, {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": 80},
        })
        return gemini_first_part(body).get("text", "").strip().encode("utf-8")

    out = cache_path(STAGE, "text", {"model": model, **params}, "txt")
    path, rec = run_model(call, stage=STAGE, shot_id="text", model=model, params=params,
                          out_path=out, force=True)
    print(f"  text -> {path.read_text(encoding='utf-8')!r}")
    return rec


def smoke_tts(board: dict) -> dict:
    model = os.environ.get("GEMINI_TTS_MODEL", board["voice"]["model"])
    voice = os.environ.get("GEMINI_TTS_VOICE", "Kore")
    # Short generic Amharic line ("Hello, this is a voice test.") to check am support.
    text = "ሰላም፣ ይህ የድምፅ ሙከራ ነው።"
    style = board["voice"].get("style_instruction", "")
    params = {"text": text, "voice": voice, "style_instruction": style}

    def call() -> bytes:
        return gemini_tts(model, voice, tts_prompt(style, text))

    out = cache_path(STAGE, "tts", {"model": model, **params}, "wav")
    path, rec = run_model(call, stage=STAGE, shot_id="tts", model=model, params=params,
                          out_path=out, force=True)
    print(f"  tts  -> {path.relative_to(path.parents[2])} ({wav_duration(path):.2f}s)")
    return rec


def smoke_flux(board: dict) -> dict:
    account = require_env("CLOUDFLARE_ACCOUNT_ID")
    token = require_env("CLOUDFLARE_API_TOKEN")
    model = os.environ.get("CLOUDFLARE_FLUX_MODEL", "@cf/black-forest-labs/flux-1-schnell")
    seed = 1101
    prompt = f"a cup of tea on a wooden table by a window, morning light, {board['style_block']}"
    params = {"prompt": prompt, "steps": 4}

    def call() -> bytes:
        resp = post_json(
            f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
            headers={"Authorization": f"Bearer {token}"},
            payload={**params, "seed": seed},
        )
        body = resp.json()
        image = (body.get("result") or {}).get("image")
        if not image:
            raise FatalError(f"No image in Cloudflare response: {str(body)[:400]}")
        return base64.b64decode(image)

    out = cache_path(STAGE, "flux", {"model": model, "seed": seed, **params}, "jpg")
    path, rec = run_model(call, stage=STAGE, shot_id="flux", model=model, params=params,
                          seed=seed, out_path=out, force=True)
    print(f"  flux -> {path.relative_to(path.parents[2])} ({path.stat().st_size // 1024} KB)")
    return rec


def main(argv: list[str]) -> int:
    load_env()
    board = load_storyboard()
    checks = {
        "text": smoke_text,
        "tts": lambda: smoke_tts(board),
        "flux": lambda: smoke_flux(board),
    }
    wanted = argv or list(checks)
    unknown = set(wanted) - set(checks)
    if unknown:
        sys.exit(f"Unknown check(s): {', '.join(sorted(unknown))}. Choose from {list(checks)}.")

    results: dict[str, str] = {}
    for name in wanted:
        print(f"[{name}]")
        try:
            rec = checks[name]()
            results[name] = f"ok    {rec['latency_s']:>7.2f}s  {rec['model']}"
        except Exception as exc:
            print(f"  FAILED: {exc}", file=sys.stderr)
            results[name] = f"FAIL  {type(exc).__name__}: {str(exc)[:120]}"

    print("\nSummary (also in runs.jsonl):")
    for name, line in results.items():
        print(f"  {name:<5} {line}")
    return 0 if all(v.startswith("ok") for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
