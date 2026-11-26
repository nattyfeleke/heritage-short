"""Stage: assemble. Shots + narration + music + subtitles + end card -> final films.

Per shot (timing from narration.shot_timings: planned duration, extended to fit narration):
  - render "video" with an imported Wan clip -> the clip, slowed down up to 1.5x and then
    holding its last frame to fill the shot;
  - otherwise -> Ken Burns zoom on the keyframe (zoom in/out from motion_prompt, else alternating);
  - no keyframe yet -> a labelled placeholder card (with a warning), so the film still builds.
Shots are joined with short crossfades whose offsets keep every shot starting exactly
where the narration expects it. The end card (Noto Sans Ethiopic, ffmpeg drawtext) follows.

Audio: narration on top; the chosen music candidate (storyboard.music.chosen_candidate)
underneath, ducked by the voice with sidechaincompress; two-pass loudnorm to -14 LUFS.

Subtitles: English, one cue per narration clip, timed to the clip. Written as
outputs/final/film.en.srt and burned in from an ASS file made from the same cues, with
PlayRes = the frame size, so font size and safe margins are exact pixels on each format.

Outputs: outputs/final/film_9x16.mp4 (1080x1920), film_16x9.mp4 (1920x1080).
Every intermediate is cached by a hash of its inputs (outputs/assemble/); a final film is
rebuilt only when the hash of everything that goes into it changes.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import common
from common import (
    DEFAULT_CROP_FOCUS_Y, ffmpeg_exe, input_hash, landscape_crop_box, load_env, load_storyboard, rel,
)
from keyframes import keyframe_path
from music import music_path
from narration import shot_timings
from shots import SETTINGS as WAN, shot_clip_path

STAGE = "assemble"
REBUILT: list[str] = []  # segments encoded in this run (for the summary line)
VERSION = 1  # bump to force a rebuild after changing the code below

FORMATS = {"9x16": (1080, 1920), "16x9": (1920, 1080)}
FPS = 24              # Wan's native rate; no 24->30 judder
XFADE_S = 0.4         # crossfade between shots
FADE_OUT_S = 0.8      # fade to black at the very end
KB_ZOOM = 0.10        # Ken Burns: 10% zoom over the shot
MAX_SLOWDOWN = 1.5    # Wan clips: stretch at most this much, then hold the last frame

FONT_DIR = common.ROOT / "assets" / "fonts"
END_FONT = FONT_DIR / "NotoSansEthiopic.ttf"   # covers Ethiopic + Latin
SUB_FONT = FONT_DIR / "NotoSans.ttf"
SUB_FONT_NAME = "Noto Sans"
END_BG = "0x1b1410"   # warm near-black, matches the gouache palette

# Subtitles, in output pixels. 9:16 keeps clear of the bottom ~13% where phone apps put UI.
SUBS = {
    "9x16": {"size": 72, "margin_v": 260, "margin_h": 80, "outline": 5, "shadow": 2},
    "16x9": {"size": 58, "margin_v": 70, "margin_h": 200, "outline": 4, "shadow": 2},
}
END_CARD = {  # first paragraph large, the rest small
    "9x16": {"big": 76, "small": 42, "width": 0.84},
    "16x9": {"big": 68, "small": 36, "width": 0.70},
}

# TP is set 2 dB below the -1.5 dBTP delivery target because the AAC encode adds 1.9-2.7 dB of
# true peak (E-011): -3.5 on the WAV mix measures -1.8 dBTP in the final .mp4.
LOUDNESS = {"I": -14.0, "TP": -3.5, "LRA": 11.0}
MUSIC_BED_DB = -8.0   # music level before ducking
DUCK = "threshold=0.02:ratio=8:attack=20:release=450:makeup=1"


def _rel_posix(target: Path, start: Path) -> str:
    """Relative POSIX path, so filtergraph strings never contain 'C:' (':' is a separator there)."""
    return Path(os.path.relpath(target, start)).as_posix()


def work_fonts() -> Path:
    """Copy the fonts next to the working files. drawtext mis-renders (wrong glyphs) when
    fontfile is a long relative path, so filters only ever use short paths like ../fonts."""
    d = work_dir("fonts")
    for f in (END_FONT, SUB_FONT):
        dst = d / f.name
        if not dst.exists() or dst.stat().st_size != f.stat().st_size:
            shutil.copyfile(f, dst)
    return d


def work_dir(*parts: str) -> Path:
    path = common.OUTPUTS / STAGE / Path(*parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def final_dir() -> Path:
    path = common.OUTPUTS / "final"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ffmpeg(args: list[str], cwd: Path | None = None, what: str = "") -> str:
    """Run ffmpeg; return stderr (where it reports stats). Exit loudly on failure."""
    res = subprocess.run([ffmpeg_exe(), "-hide_banner", "-y", *args], cwd=cwd,
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        sys.exit(f"ffmpeg failed ({what}):\n{res.stderr[-3000:]}")
    return res.stderr


# ----------------------------------------------------------------------- plan

def plan(board: dict) -> dict:
    """What goes where: one item per shot plus the end card, with timeline positions."""
    timeline = {r["id"]: r for r in shot_timings(board, require_audio=True)}
    items, missing = [], []
    for i, shot in enumerate(board["shots"]):
        t = timeline[shot["id"]]
        clip = shot_clip_path(board, shot)
        kf = keyframe_path(board, shot)
        if clip is not None:
            kind, src = "video", clip
        elif kf.exists():
            kind, src = "still", kf
        else:
            kind, src = "placeholder", None
            missing.append(shot["id"])
        items.append({
            "id": shot["id"], "kind": kind, "src": src, "start": t["start_s"],
            "duration": t["duration_s"], "seg_len": t["duration_s"] + XFADE_S,  # overlap for xfade
            "zoom": _zoom_direction(shot, i), "focus_y": float(shot.get("crop_focus_y", DEFAULT_CROP_FOCUS_Y)),
            "narration": t["clip"], "clip_s": t["clip_s"], "clip_offset": t["clip_offset_s"],
            "text_en": shot.get("narration_en", "").strip(),
        })
    shots_total = sum(it["duration"] for it in items)
    end_s = float(board["end_card"]["duration_s"])
    return {"items": items, "missing": missing, "shots_total": shots_total, "end_s": end_s,
            "total": shots_total + end_s}


def _zoom_direction(shot: dict, index: int) -> str:
    m = shot.get("motion_prompt", "").lower()
    if any(k in m for k in ("pull back", "pull out", "zoom out", "pulls back")):
        return "out"
    if any(k in m for k in ("push in", "zoom in", "pushes in", "move closer")):
        return "in"
    return "in" if index % 2 == 0 else "out"


# ------------------------------------------------------------------ segments

def _cover_box(w: int, h: int, aspect: float) -> tuple[int, int, int, int]:
    """Largest centred box of the given aspect (w/h) inside a w x h frame."""
    if w / h > aspect:
        cw, ch = round(h * aspect), h
    else:
        cw, ch = w, round(w / aspect)
    cw, ch = cw - cw % 2, ch - ch % 2
    return (w - cw) // 2, (h - ch) // 2, cw, ch


def _crop_for(fmt: str, src_w: int, src_h: int, focus_y: float) -> str:
    W, H = FORMATS[fmt]
    if fmt == "16x9":
        x, y, cw, ch = landscape_crop_box(src_w, src_h, focus_y)  # same box as keyframes_16x9
    else:
        x, y, cw, ch = _cover_box(src_w, src_h, W / H)
    return f"crop={cw}:{ch}:{x}:{y}"


def _placeholder_png(shot_id: str) -> Path:
    path = work_dir("cards") / f"placeholder-{shot_id}.png"
    if not path.exists():
        img = Image.new("RGB", (704, 1280), (40, 34, 30))
        d = ImageDraw.Draw(img)
        d.text((352, 600), shot_id, font=ImageFont.truetype(str(SUB_FONT), 96), fill=(220, 200, 170), anchor="mm")
        d.text((352, 700), "keyframe missing", font=ImageFont.truetype(str(SUB_FONT), 40),
               fill=(150, 135, 120), anchor="mm")
        img.save(path)
    return path


def shot_segment(fmt: str, it: dict) -> Path:
    W, H = FORMATS[fmt]
    L = it["seg_len"]
    if it["kind"] == "video":
        src = it["src"]
        sw, sh = WAN["width"], WAN["height"]
        clip_s = (common.media_seconds(src) or L)
        slow = min(L / clip_s, MAX_SLOWDOWN) if L > clip_s else 1.0
        vf = (f"{_crop_for(fmt, sw, sh, it['focus_y'])},scale={W}:{H}:flags=lanczos,"
              f"setpts={slow:.4f}*PTS,fps={FPS},tpad=stop_mode=clone:stop_duration={L:.3f},"
              f"trim=duration={L:.3f},setpts=PTS-STARTPTS,format=yuv420p")
        inputs = ["-i", str(src)]
    else:
        src = it["src"] if it["kind"] == "still" else _placeholder_png(it["id"])
        with Image.open(src) as im:
            sw, sh = im.size
        n = round(L * FPS)
        z = (f"1+{KB_ZOOM}*on/{n}" if it["zoom"] == "in" else f"{1 + KB_ZOOM}-{KB_ZOOM}*on/{n}")
        # Upscale 2x before zoompan: it moves in whole pixels, so a bigger source = less jitter.
        vf = (f"{_crop_for(fmt, sw, sh, it['focus_y'])},scale={2 * W}:{2 * H}:flags=lanczos,"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},"
              f"trim=duration={L:.3f},setpts=PTS-STARTPTS,format=yuv420p")
        inputs = ["-i", str(src)]
    key = {"v": VERSION, "fmt": fmt, "kind": it["kind"], "src": Path(src).name, "vf": vf}
    out = work_dir("segments") / f"{it['id']}-{fmt}-{input_hash(key)}.mp4"
    if not out.exists():
        tmp = out.with_suffix(".part.mp4")
        ffmpeg([*inputs, "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                "-pix_fmt", "yuv420p", "-r", str(FPS), str(tmp)], what=f"segment {it['id']} {fmt}")
        tmp.replace(out)
        REBUILT.append(f"{it['id']}-{fmt}")
    return out


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and font.getlength(trial) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


def end_card_segment(fmt: str, board: dict, length: float) -> Path:
    """Static card: drawtext with Noto Sans Ethiopic, lines wrapped by measuring the same font."""
    W, H = FORMATS[fmt]
    spec = END_CARD[fmt]
    paragraphs = [p.strip() for p in board["end_card"]["text"].split("\n") if p.strip()]
    lines = []  # (text, size, color)
    for i, para in enumerate(paragraphs):
        size = spec["big"] if i == 0 else spec["small"]
        font = ImageFont.truetype(str(END_FONT), size)
        color = "0xF3E6D0" if i == 0 else "0xB8A890"
        max_w = W * spec["width"]
        # Too long for one line and has " — " (e.g. "Amharic — English")? Break there and drop
        # the dash instead of leaving it dangling at a line end.
        parts = para.split(" — ") if font.getlength(para) > max_w and " — " in para else [para]
        lines += [(t, size, color) for part in parts for t in _wrap(part, font, max_w)]
        if i == 0:
            lines.append(("", spec["small"], color))  # gap after the main line

    key = {"v": VERSION, "card": 3, "fmt": fmt, "lines": lines, "len": length, "font": END_FONT.name}
    h = input_hash(key)
    out = work_dir("segments") / f"endcard-{fmt}-{h}.mp4"
    if out.exists():
        return out
    txt_dir = work_dir("cards", f"endcard-{fmt}-{h}")
    heights = [round(size * 1.45) for _, size, _ in lines]
    y = (H - sum(heights)) // 2
    font_rel = _rel_posix(work_fonts() / END_FONT.name, txt_dir)  # "../../fonts/...": short, no "C:"
    filters = []
    for k, ((text, size, color), lh) in enumerate(zip(lines, heights)):
        if text:
            (txt_dir / f"line{k}.txt").write_text(text, encoding="utf-8")
            filters.append(f"drawtext=fontfile={font_rel}:textfile=line{k}.txt:expansion=none:"
                           f"fontsize={size}:fontcolor={color}:x=(w-text_w)/2:y={y + (lh - size) // 2}")
        y += lh
    vf = ",".join(filters + ["format=yuv420p"])
    ffmpeg(["-f", "lavfi", "-i", f"color=c={END_BG}:s={W}x{H}:r={FPS}:d={length:.3f}", "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
            str(out.resolve())], cwd=txt_dir, what=f"end card {fmt}")
    REBUILT.append(f"endcard-{fmt}")
    return out


# --------------------------------------------------------------------- audio

def _loudnorm_measure(path: Path) -> dict:
    err = ffmpeg(["-i", str(path), "-af",
                  f"loudnorm=I={LOUDNESS['I']}:TP={LOUDNESS['TP']}:LRA={LOUDNESS['LRA']}:print_format=json",
                  "-f", "null", "-"], what="loudnorm measure")
    m = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", err)
    if not m:
        sys.exit("loudnorm: could not parse measurement")
    return json.loads(m[-1])


def audio_mix(p: dict, music: Path | None) -> tuple[Path, dict]:
    """Narration + ducked music, normalised to -14 LUFS. Returns (wav, loudness stats)."""
    T = p["total"]
    clips = [it for it in p["items"] if it["narration"]]
    key = {"v": VERSION, "T": T, "music": music.name if music else None, "bed": MUSIC_BED_DB,
           "duck": DUCK, "loud": LOUDNESS,
           "clips": [(Path(it["narration"]).name, it["start"] + it["clip_offset"]) for it in clips]}
    h = input_hash(key)
    out = work_dir("audio") / f"mix-{h}.wav"
    stats_file = out.with_suffix(".json")
    if out.exists() and stats_file.exists():
        return out, {**json.loads(stats_file.read_text()), "cached": True}

    inputs, filters = [], []
    for k, it in enumerate(clips):
        inputs += ["-i", str(common.ROOT / it["narration"])]
        ms = round((it["start"] + it["clip_offset"]) * 1000)
        filters.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}:all=1[n{k}]")
    nar = "".join(f"[n{k}]" for k in range(len(clips)))
    filters.append(f"{nar}amix=inputs={len(clips)}:normalize=0:duration=longest,"
                   f"apad=whole_dur={T:.3f},atrim=0:{T:.3f}[voice]")
    if music:
        m = len(clips)
        inputs += ["-i", str(music)]
        filters += [
            "[voice]asplit=2[voice_mix][voice_sc]",
            f"[{m}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{T:.3f},asetpts=PTS-STARTPTS,"
            f"apad=whole_dur={T:.3f},volume={MUSIC_BED_DB}dB,afade=t=in:d=1.5,"
            f"afade=t=out:st={max(T - 3, 0):.3f}:d=3[bed]",
            f"[bed][voice_sc]sidechaincompress={DUCK}[ducked]",
            "[voice_mix][ducked]amix=inputs=2:normalize=0:duration=first[mix]",
        ]
    else:
        filters.append("[voice]anull[mix]")
    premix = work_dir("audio") / f"premix-{h}.wav"
    ffmpeg([*inputs, "-filter_complex", ";".join(filters), "-map", "[mix]", "-c:a", "pcm_s16le",
            "-ar", "48000", str(premix)], what="audio premix")

    meas = _loudnorm_measure(premix)
    ln = (f"loudnorm=I={LOUDNESS['I']}:TP={LOUDNESS['TP']}:LRA={LOUDNESS['LRA']}:"
          f"measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:measured_LRA={meas['input_lra']}:"
          f"measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
    tmp = out.with_suffix(".part.wav")
    ffmpeg(["-i", str(premix), "-af", f"{ln},aresample=48000,afade=t=out:st={max(T - FADE_OUT_S, 0):.3f}:d={FADE_OUT_S}",
            "-c:a", "pcm_s16le", str(tmp)], what="audio loudnorm")
    tmp.replace(out)
    premix.unlink(missing_ok=True)
    after = _loudnorm_measure(out)
    stats = {"before_lufs": float(meas["input_i"]), "after_lufs": float(after["input_i"]),
             "after_tp": float(after["input_tp"]), "music": music.name if music else None}
    stats_file.write_text(json.dumps(stats, indent=2))
    stats = {**stats, "cached": False}
    return out, stats


# ----------------------------------------------------------------- subtitles

def cues(p: dict) -> list[tuple[float, float, str]]:
    out = []
    for it in p["items"]:
        if it["narration"] and it["text_en"]:
            start = it["start"] + it["clip_offset"]
            out.append((start, start + max(it["clip_s"], 1.2), it["text_en"]))
    return out


def _ts(t: float, sep: str, places: int) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    whole = int(s)
    frac = round((s - whole) * 10 ** places)
    if frac == 10 ** places:
        whole, frac = whole + 1, 0
    return f"{int(h):d}:{int(m):02d}:{whole:02d}{sep}{frac:0{places}d}" if places == 2 else \
        f"{int(h):02d}:{int(m):02d}:{whole:02d}{sep}{frac:0{places}d}"


def write_srt(cs: list[tuple[float, float, str]]) -> Path:
    path = final_dir() / "film.en.srt"
    blocks = [f"{i}\n{_ts(a, ',', 3)} --> {_ts(b, ',', 3)}\n{text}\n" for i, (a, b, text) in enumerate(cs, 1)]
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def write_ass(fmt: str, cs: list[tuple[float, float, str]]) -> Path:
    W, H = FORMATS[fmt]
    s = SUBS[fmt]
    # Colours are &HAABBGGRR. White text, black outline, 60% black shadow, bold, bottom-centre.
    style = (f"Style: Default,{SUB_FONT_NAME},{s['size']},&H00FFFFFF,&H000000FF,&H00000000,&H99000000,"
             f"-1,0,0,0,100,100,0,0,1,{s['outline']},{s['shadow']},2,{s['margin_h']},{s['margin_h']},"
             f"{s['margin_v']},1")
    events = [f"Dialogue: 0,{_ts(a, '.', 2)},{_ts(b, '.', 2)},Default,,0,0,0,,"
              f"{text.replace('{', '(').replace('}', ')')}" for a, b, text in cs]
    body = "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style, "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, "",
    ])
    path = work_dir("subs") / f"subs-{fmt}.ass"
    path.write_text(body, encoding="utf-8")
    return path


# --------------------------------------------------------------------- final

def build_film(fmt: str, board: dict, p: dict, mix: Path, ass: Path) -> tuple[Path, bool]:
    segs = [shot_segment(fmt, it) for it in p["items"]]
    segs.append(end_card_segment(fmt, board, p["end_s"]))
    T = p["total"]
    out = final_dir() / f"film_{fmt}.mp4"
    stamp = work_dir("stamps") / f"film_{fmt}.json"
    key = {"v": VERSION, "segs": [s.name for s in segs], "mix": mix.name,
           "ass": input_hash(ass.read_text(encoding="utf-8")), "xf": XFADE_S, "T": T}
    h = input_hash(key)
    if out.exists() and stamp.exists() and json.loads(stamp.read_text()).get("hash") == h:
        return out, False

    inputs = []
    for s in segs:
        inputs += ["-i", str(s.resolve())]
    inputs += ["-i", str(mix.resolve())]
    norm = [f"[{i}:v]settb=AVTB,fps={FPS},format=yuv420p[s{i}]" for i in range(len(segs))]
    chain, prev, offset = [], "[s0]", 0.0
    for i in range(1, len(segs)):
        offset += p["items"][i - 1]["duration"]  # next shot (or end card) starts exactly here
        label = f"[x{i}]"
        chain.append(f"{prev}[s{i}]xfade=transition=fade:duration={XFADE_S}:offset={offset:.3f}{label}")
        prev = label
    fonts_rel = _rel_posix(work_fonts(), ass.parent)  # "../fonts"; ffmpeg runs in the subs dir
    chain.append(f"{prev}ass={ass.name}:fontsdir={fonts_rel},"
                 f"fade=t=out:st={T - FADE_OUT_S:.3f}:d={FADE_OUT_S},format=yuv420p[vout]")
    tmp = out.with_suffix(".part.mp4")
    ffmpeg([*inputs, "-filter_complex", ";".join(norm + chain),
            "-map", "[vout]", "-map", f"{len(segs)}:a",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
            "-t", f"{T:.3f}", "-movflags", "+faststart", str(tmp.resolve())],
           cwd=ass.parent, what=f"final {fmt}")
    tmp.replace(out)
    stamp.write_text(json.dumps({"hash": h, "inputs": key}, indent=2))
    return out, True


def main(argv: list[str]) -> int:
    load_env()
    board = load_storyboard()
    for f in (END_FONT, SUB_FONT):
        if not f.exists():
            sys.exit(f"Missing font {rel(f)}. Run `make fonts`.")
    formats = [a for a in argv if a in FORMATS] or list(FORMATS)

    p = plan(board)
    kinds = {k: [it["id"] for it in p["items"] if it["kind"] == k] for k in ("video", "still", "placeholder")}
    print(f"Assemble: {len(p['items'])} shots + end card = {p['total']:.1f}s | "
          f"Wan clips: {len(kinds['video'])}, Ken Burns: {len(kinds['still'])}, "
          f"placeholders: {len(kinds['placeholder'])}")
    if p["missing"]:
        print(f"  warning: no keyframe for {', '.join(p['missing'])}; using placeholder cards "
              "(run `make keyframes`)", file=sys.stderr)
    music = music_path(board)
    if music is None:
        print("  warning: no music chosen (storyboard.music.chosen_candidate); narration only",
              file=sys.stderr)

    mix, loud = audio_mix(p, music)
    print(f"  {'cached' if loud['cached'] else 'REBUILT'} audio mix {rel(mix)}  {loud['before_lufs']:.1f} -> {loud['after_lufs']:.1f} LUFS, "
          f"true peak {loud['after_tp']:.1f} dBTP" + (f", music {loud['music']}" if music else ""))
    cs = cues(p)
    srt = write_srt(cs)
    print(f"  subtitles: {rel(srt)} ({len(cs)} cues)")

    for fmt in formats:
        out, built = build_film(fmt, board, p, mix, write_ass(fmt, cs))
        secs = common.media_seconds(out)
        print(f"  {'REBUILT' if built else 'cached'} {rel(out)}  {FORMATS[fmt][0]}x{FORMATS[fmt][1]}  "
              f"{secs:.1f}s  {out.stat().st_size / 1e6:.1f} MB")
    n_segs = len(formats) * (len(p["items"]) + 1)
    print(f"  segments: {len(REBUILT)} REBUILT" + (f" ({', '.join(REBUILT)})" if REBUILT else "")
          + f", {n_segs - len(REBUILT)} cached")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
