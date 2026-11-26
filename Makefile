# Requires: GNU make and uv (https://docs.astral.sh/uv/). ffmpeg comes from PATH,
# FFMPEG_BIN, or the imageio-ffmpeg wheel (installed by setup).
# On Windows run from Git Bash.

ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
else
PY := .venv/bin/python
endif

STAGES := narration keyframes shots music assemble

.PHONY: setup smoke validate $(STAGES) radio report film clean-cache

setup: .venv/.installed

.venv/.installed: requirements.txt
	uv venv --python 3.11 .venv
	uv pip install --python $(PY) -r requirements.txt
	@touch $@

validate: setup
	$(PY) pipeline/validate.py

smoke: validate
	$(PY) pipeline/smoke.py

narration keyframes music: validate
	$(PY) pipeline/$@.py

# Narration over a quiet tone on black, timed to the shots -> outputs/radio_cut.mp4
radio: narration
	$(PY) pipeline/radio.py

# shots = Wan 2.2 image-to-video from keyframes (GPU, optional).
shots: keyframes
	$(PY) pipeline/shots.py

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
