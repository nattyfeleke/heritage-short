# Requires: GNU make and uv (https://docs.astral.sh/uv/). ffmpeg comes from PATH,
# FFMPEG_BIN, or the imageio-ffmpeg wheel (installed by setup).
# On Windows run from Git Bash.

ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
else
PY := .venv/bin/python
endif

STAGES := narration keyframes shots music assemble

.PHONY: setup smoke validate $(STAGES) shots-export shots-import music-import radio report costs loudness fonts keyframes-soft film-mark last-run film clean-cache

setup: .venv/.installed

.venv/.installed: requirements.txt
	uv venv --python 3.11 .venv
	uv pip install --python $(PY) -r requirements.txt
	@touch $@

validate: setup
	$(PY) pipeline/validate.py

smoke: validate
	$(PY) pipeline/smoke.py

narration keyframes: validate
	$(PY) pipeline/$@.py

# music = ACE-Step 1.5 on Colab (notebooks/acestep_music.ipynb). `make music` only reports
# imported candidates and the chosen one; it never fails (no music -> film without music).
music: validate
	$(PY) pipeline/music.py status

# make music-import ZIP=~/Downloads/acestep_music.zip
music-import: validate
	@test -n "$(ZIP)" || (echo "usage: make music-import ZIP=path/to/acestep_music.zip" && exit 1)
	$(PY) pipeline/music.py import "$(ZIP)"

# Narration over a quiet tone on black, timed to the shots -> outputs/radio_cut.mp4
radio: narration
	$(PY) pipeline/radio.py

# shots = Wan 2.2 image-to-video, rendered on Kaggle (docs/kaggle.md). `make shots` only
# reports which clips exist; it never fails, missing clips become Ken Burns in assemble.
shots: validate
	$(PY) pipeline/shots.py status

# Job file + keyframes zip for the Kaggle notebook -> outputs/shots/kaggle/shots_job.zip
shots-export: keyframes
	$(PY) pipeline/shots.py export

# make shots-import ZIP=~/Downloads/wan22_clips.zip
shots-import: validate
	@test -n "$(ZIP)" || (echo "usage: make shots-import ZIP=path/to/wan22_clips.zip" && exit 1)
	$(PY) pipeline/shots.py import "$(ZIP)"

FONTS_URL := https://raw.githubusercontent.com/google/fonts/main/ofl
FONTS := assets/fonts/NotoSansEthiopic.ttf assets/fonts/NotoSans.ttf

# Fonts are committed (OFL); this only re-downloads them if they're missing.
fonts: $(FONTS)
assets/fonts/NotoSansEthiopic.ttf:
	curl -fsSL -o $@ "$(FONTS_URL)/notosansethiopic/NotoSansEthiopic%5Bwdth%2Cwght%5D.ttf"
assets/fonts/NotoSans.ttf:
	curl -fsSL -o $@ "$(FONTS_URL)/notosans/NotoSans%5Bwdth%2Cwght%5D.ttf"

# Final films from whatever exists: Wan clip > Ken Burns keyframe > placeholder card;
# music only if chosen. Cached: only rebuilds what changed.
assemble: validate fonts
	$(PY) pipeline/assemble.py

# Every stage in order (serial make builds prerequisites left to right). Keyframes may fail
# (e.g. Cloudflare daily quota): that never blocks the film, assemble uses placeholders.
# Narration failing does stop it. No recursive $(MAKE), so it works with any make on Windows.
film: setup fonts film-mark validate narration keyframes-soft shots music assemble
	@$(PY) pipeline/report_runs.py --since-mark
	-@$(PY) pipeline/check_loudness.py
	@echo "Film: outputs/final/film_9x16.mp4 + film_16x9.mp4"

# Re-print the summary of the last `make film` (no model calls)
last-run: setup
	@$(PY) pipeline/report_runs.py --since-mark

# Remember where runs.jsonl ends, so the summary at the end of `make film` covers only this run.
film-mark: setup
	@$(PY) pipeline/report_runs.py --mark

keyframes-soft: validate
	-$(PY) pipeline/keyframes.py

# Per-stage summary of runs.jsonl (calls, cache hits, failures, latency)
report: setup
	$(PY) pipeline/report_runs.py --errors

# COSTS.md from runs.jsonl + pricing.json (latency, GPU-minutes, list-price equivalents)
costs: setup
	$(PY) pipeline/report_runs.py --costs-md COSTS.md

# Loudness of the delivered films (after AAC): -14 LUFS +-1, true peak <= -1.5 dBTP
loudness: setup
	$(PY) pipeline/check_loudness.py

clean-cache:
	rm -rf outputs
