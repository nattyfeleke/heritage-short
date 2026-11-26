"""Radio cut: the narration alone, over a quiet placeholder tone, on black.

Timed to the fitted shot durations from narration.shot_timings() plus the end card,
so it runs exactly as long as the film will. Used for the first user test
(story and pacing before any images exist). Output: outputs/radio_cut.mp4 (9:16).
"""

from __future__ import annotations

import subprocess
import sys

import common
from common import ffmpeg_exe, load_env, load_storyboard
from narration import shot_timings

WIDTH, HEIGHT, FPS = 1080, 1920, 30
SAMPLE_RATE = 48000
TONE_HZ = 220
TONE_VOLUME = 0.02  # about -34 dB: audible as a bed, well under the voice
FADE_S = 1.5


def build_command(timeline: list[dict], end_card_s: float, out: str) -> list[str]:
    total = sum(r["duration_s"] for r in timeline) + end_card_s
    clips = [r for r in timeline if r["clip"]]

    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", f"color=c=black:s={WIDTH}x{HEIGHT}:r={FPS}:d={total:.3f}",
           "-f", "lavfi", "-i", f"sine=frequency={TONE_HZ}:sample_rate={SAMPLE_RATE}:duration={total:.3f}"]
    for r in clips:
        cmd += ["-i", str(common.ROOT / r["clip"])]

    fmt = f"aformat=sample_rates={SAMPLE_RATE}:channel_layouts=stereo"
    filters = [
        f"[1:a]volume={TONE_VOLUME},afade=t=in:d={FADE_S},"
        f"afade=t=out:st={max(total - FADE_S, 0):.3f}:d={FADE_S},{fmt}[tone]"
    ]
    labels = ["[tone]"]
    for k, r in enumerate(clips):
        delay_ms = int(round((r["start_s"] + r["clip_offset_s"]) * 1000))
        filters.append(f"[{k + 2}:a]aresample={SAMPLE_RATE},{fmt},adelay={delay_ms}:all=1[n{k}]")
        labels.append(f"[n{k}]")
    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first[aout]")

    cmd += ["-filter_complex", ";".join(filters),
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k",
            "-t", f"{total:.3f}", "-movflags", "+faststart", out]
    return cmd


def main() -> int:
    load_env()
    board = load_storyboard()
    timeline = shot_timings(board, require_audio=True)
    end_card_s = float(board["end_card"]["duration_s"])
    out = common.OUTPUTS / "radio_cut.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(build_command(timeline, end_card_s, str(out)),
                            capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"ffmpeg failed:\n{result.stderr}")

    total = sum(r["duration_s"] for r in timeline) + end_card_s
    print(f"Radio cut: {common.rel(out)}  ({total:.1f}s, "
          f"{sum(1 for r in timeline if r['clip'])} narration clips)")
    for r in timeline:
        flag = "  (extended)" if r["extended"] else ""
        print(f"  {r['id']}  {r['start_s']:6.2f}s  +{r['duration_s']:.2f}s{flag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
