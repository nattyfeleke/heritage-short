# Requires: GNU make, uv (https://docs.astral.sh/uv/), ffmpeg on PATH (assemble stage).
# On Windows run from Git Bash.

ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
else
PY := .venv/bin/python
endif

STAGES := narration keyframes shots music assemble

.PHONY: setup smoke validate $(STAGES) film clean-cache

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

clean-cache:
	rm -rf outputs
