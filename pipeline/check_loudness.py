"""Measure the delivered films (after the AAC encode) against the loudness targets.

    python pipeline/check_loudness.py          # make loudness
Exit 1 if a film's integrated loudness is more than 1 LU off -14 LUFS or its true peak is
above -1.5 dBTP (see EXPERIMENTS E-011: the AAC encode adds ~2 dB of true peak)."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

TARGET_I, TOL_I, MAX_TP = -14.0, 1.0, -1.5


def measure(path: Path) -> tuple[float, float]:
    err = subprocess.run([common.ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(path),
                          "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    summary = err[err.rfind("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+)", summary).group(1))
    tp = float(re.search(r"Peak:\s+(-?[\d.]+)", summary).group(1))
    return i, tp


def main() -> int:
    films = sorted((common.OUTPUTS / "final").glob("film_*.mp4"))
    if not films:
        print("No films in outputs/final/ yet: run make assemble.")
        return 1
    bad = 0
    for f in films:
        i, tp = measure(f)
        ok = abs(i - TARGET_I) <= TOL_I and tp <= MAX_TP
        bad += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {f.name}: {i:.1f} LUFS (target {TARGET_I:.0f} +/-{TOL_I:.0f}), "
              f"true peak {tp:+.1f} dBTP (max {MAX_TP})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
