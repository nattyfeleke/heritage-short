# Requires: GNU make and uv (https://docs.astral.sh/uv/). ffmpeg comes from PATH,
# FFMPEG_BIN, or the imageio-ffmpeg wheel (installed by setup).
# On Windows run from Git Bash.

ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
else
PY := .venv/bin/python
endif

STAGES := narration keyframes shots music assemble

.PHONY: setup smoke validate $(STAGES) shots-export shots-import music-import radio report film clean-cache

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

# assemble falls back to Ken Burns for any missing clip, so it doesn't need shots.
assemble: narration keyframes music
	$(PY) pipeline/assemble.py

# Missing video never blocks the film: a failed shots run is ignored (leading '-').
film: narration keyframes music
	-$(MAKE) shots
	$(MAKE) assemble

# Per-stage summary of runs.jsonl (calls, cache hits, failures, latency)
report: setup
	$(PY) pipeline/report_runs.py --errors

clean-cache:
	rm -rf outputs
