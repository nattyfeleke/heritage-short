"""E-loudness: one-pass vs two-pass (linear) loudnorm on the film's raw voice track.
Rebuilds the voice premix from the narration clips at their shot start times (+0.25 s lead-in),
then normalises it both ways to -14 LUFS / -1.5 dBTP and measures each with ebur128.
The TP sweep (-1.5/-2.5/-3.5, each through AAC 192k) in EXPERIMENTS E-011 used the same raw.wav.

    .venv/Scripts/python.exe experiments/e011_loudnorm.py . outputs/experiments/e011
"""
import json, re, subprocess, sys
from pathlib import Path

REPO, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(REPO / "pipeline"))
import common
FF = common.ffmpeg_exe()
clips = {  # the clips in the current 9:16 film (built 14:48 UTC, before the E-004 text change)
    "s01": "s01-11ec58e9.wav", "s02": "s02-e15b3610.wav", "s03": "s03-8112ed0c.wav", "s04": "s04-fdadfd87.wav",
    "s05": "s05-23c90aea.wav", "s06": "s06-8545d745.wav", "s07": "s07-7be65d30.wav", "s08": "s08-a7f53dcb.wav",
    "s09": "s09-c2190044.wav", "s10": "s10-a134341f.wav", "s11": "s11-ef580d45.wav"}
starts = {t["id"]: t["start_s"] for t in json.loads((REPO / "outputs/narration/timing.json").read_text(encoding="utf-8"))}
T = 82.0

def run(args):
    return subprocess.run([FF, "-hide_banner", "-nostats", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")

ins, parts = [], []
for i, (sid, f) in enumerate(clips.items()):
    ins += ["-i", str(REPO / "outputs/narration" / f)]
    ms = int((starts[sid] + 0.25) * 1000)
    parts.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms}[a{i}]")
fg = ";".join(parts) + ";" + "".join(f"[a{i}]" for i in range(len(clips))) + \
     f"amix=inputs={len(clips)}:normalize=0,apad,atrim=0:{T}[out]"
raw = OUT / "raw.wav"
r = run(["-y", *ins, "-filter_complex", fg, "-map", "[out]", str(raw)]); assert r.returncode == 0, r.stderr[-800:]

def ebur(path):
    e = run(["-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr
    s = e[e.rfind("Summary:"):]
    g = lambda k: float(re.search(k + r":\s+(-?[\d.]+)", s).group(1))
    return {"I": g("I"), "LRA": g("LRA"), "TP": g("Peak")}

TARGET = "I=-14:TP=-1.5:LRA=11"
one = OUT / "one_pass.wav"
run(["-y", "-i", str(raw), "-af", f"loudnorm={TARGET},aresample=48000", str(one)])
meas = run(["-i", str(raw), "-af", f"loudnorm={TARGET}:print_format=json", "-f", "null", "-"]).stderr
m = json.loads(meas[meas.rfind("{"):meas.rfind("}") + 1])
two = OUT / "two_pass.wav"
run(["-y", "-i", str(raw), "-af",
     f"loudnorm={TARGET}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
     f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000", str(two)])
film = REPO / "outputs/final/film_9x16.mp4"
res = {"raw": ebur(raw), "one_pass": ebur(one), "two_pass": ebur(two), "film_9x16": ebur(film),
       "film_16x9": ebur(REPO / "outputs/final/film_16x9.mp4")}
print(json.dumps(res, indent=1))
