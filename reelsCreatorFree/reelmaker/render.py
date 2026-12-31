"""Local editing with ffmpeg: voice timing, moving images, captions, final mix."""
import array
import json
import logging
import math
import os
import subprocess
import sys
import wave
from pathlib import Path

from . import config, engines

log = logging.getLogger(__name__)
RATE = 48000
GAP = 0.3          # pause after each scene's narration
TAIL = 1.0         # extra hold on the last scene
CROSSFADE = 0.3
LOW, HIGH = config.MIN_SECONDS + 2, config.MAX_SECONDS - 2


class LengthError(Exception):
    """Narration can't be fitted into 60-90 seconds. Message is user-facing."""


def _ffmpeg(args, cwd=None):
    cmd = [engines.tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
           *map(str, args)]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, encoding="utf-8",
                       errors="replace", timeout=3600)
    if r.returncode:
        log.error("ffmpeg failed: %s\n%s", " ".join(cmd), r.stderr[-3000:])
        raise RuntimeError("ffmpeg failed")


def probe(path):
    r = subprocess.run(
        [engines.tool("ffprobe"), "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,width,height", "-of", "json", str(path)],
        capture_output=True, encoding="utf-8", timeout=60, check=True)
    data = json.loads(r.stdout)
    return float(data["format"]["duration"]), data["streams"]


# ---------- voice ----------

def _read_speech(src: Path, work: Path, speed=1.0):
    """48 kHz mono samples without silence at the ends, and the seconds cut off the start."""
    tmp = work / f"{src.stem}.48k.wav"
    af = ["-af", f"atempo={speed:.4f}"] if abs(speed - 1) > 0.005 else []
    _ffmpeg(["-i", src, *af, "-ac", 1, "-ar", RATE, "-c:a", "pcm_s16le", tmp])
    with wave.open(str(tmp)) as w:
        samples = array.array("h", w.readframes(w.getnframes()))
    if sys.byteorder == "big":
        samples.byteswap()
    tmp.unlink()
    step = RATE // 100
    loud = [i for i in range(0, len(samples), step)
            if max(map(abs, samples[i:i + step])) > 350]
    if not loud:
        raise RuntimeError(f"narration {src.name} is silent")
    start = max(0, loud[0] - 3 * step)
    end = min(len(samples), loud[-1] + 8 * step)
    return samples[start:end], start / RATE


def build_narration(clips, work: Path):
    """Joins scene narrations, nudging the pace so the reel runs 60-90 seconds.

    Returns (wav path, scenes). Each scene has start, speech, frames and sounds: the
    time each sound ends, counted from the start of the scene."""
    speech = [_read_speech(c, work) for c in clips]
    spoken = sum(len(s) for s, _ in speech) / RATE
    fixed = GAP * len(clips) + TAIL
    target = min(max(spoken + fixed, LOW), HIGH) - fixed
    speed = spoken / target
    if not 0.88 <= speed <= 1.2:
        fix = "Shorten" if speed > 1 else "Lengthen"
        raise LengthError(
            f"The narration would run about {round(spoken + fixed)} seconds. "
            f"{fix} it so the reel fits 60 to 90 seconds, then build again.")
    if abs(speed - 1) <= 0.005:
        speed = 1.0
    else:
        speech = [_read_speech(c, work, speed) for c in clips]

    scenes, track, frame = [], array.array("h"), 0
    per_frame = RATE // config.FPS
    for i, (samples, cut) in enumerate(speech):
        hold = GAP + (TAIL if i == len(speech) - 1 else 0)
        frames = math.ceil((len(samples) / RATE + hold) * config.FPS)
        track.extend(samples)
        track.extend(array.array("h", bytes(2 * (frames * per_frame - len(samples)))))
        ends = json.loads(clips[i].with_suffix(".json").read_text(encoding="utf-8"))
        length = len(samples) / RATE
        scenes.append({"start": frame / config.FPS, "speech": length, "frames": frames,
                       "sounds": [min(max(e / speed - cut, 0), length) for e in ends]})
        frame += frames
    out = work / "narration.wav"
    if sys.byteorder == "big":
        track.byteswap()
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(track.tobytes())
    return out, scenes


# ---------- scenes ----------

FILL = "scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
ENCODE = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", 16,
          "-pix_fmt", "yuv420p"]


def segment_frames(scenes, i):
    """Every scene but the last overlaps the next one by the crossfade."""
    extra = round(CROSSFADE * config.FPS) if i < len(scenes) - 1 else 0
    return scenes[i]["frames"] + extra


def image_segment(src, out, frames, index):
    p = f"on/{frames}"
    zoom, x, y = [
        (f"1+0.12*{p}", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),
        (f"1.12-0.12*{p}", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),
        ("1.1", f"(iw-iw/zoom)*{p}", "(ih-ih/zoom)/2"),
        ("1.1", "(iw-iw/zoom)/2", f"(ih-ih/zoom)*(1-{p})"),
    ][index % 4]
    # Zooming a double-size copy keeps slow moves from shaking.
    fill = FILL.format(w=config.WIDTH * 2, h=config.HEIGHT * 2)
    _ffmpeg(["-i", src, "-vf",
             f"{fill},zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}"
             f":s={config.WIDTH}x{config.HEIGHT}:fps={config.FPS},setsar=1",
             "-frames:v", frames, *ENCODE, out])


def video_segment(src, out, frames):
    seconds = frames / config.FPS
    length, _ = probe(src)
    slow = min(1.35, max(1.0, seconds / length))
    fill = FILL.format(w=config.WIDTH, h=config.HEIGHT).replace(
        ":force_original", ":flags=lanczos:force_original")
    # The model makes 16 frames a second; the missing ones are filled in along the motion.
    _ffmpeg(["-i", src, "-vf",
             f"setpts={slow:.4f}*PTS,minterpolate=fps={config.FPS}:mi_mode=mci:"
             f"mc_mode=aobmc:vsbmc=1,{fill},unsharp=5:5:0.5,"
             f"tpad=stop_mode=clone:stop_duration={seconds:.3f},setsar=1",
             "-frames:v", frames, *ENCODE, out])


# ---------- text ----------

def caption_chunks(text, max_words=4, max_chars=24):
    chunks, current = [], []
    for word in text.split():
        if current and (len(current) >= max_words
                        or len(" ".join([*current, word])) > max_chars):
            chunks.append(" ".join(current))
            current = []
        current.append(word)
        if word[-1] in ".?!।,;:":
            chunks.append(" ".join(current))
            current = []
    if current:
        chunks.append(" ".join(current))
    return chunks


def chunk_times(chunks, timing):
    """Finds each caption in the recording from its share of the sounds spoken so far."""
    sounds = timing["sounds"]
    total, seen, last, times = sum(map(len, chunks)), 0, 0.0, []
    for i, chunk in enumerate(chunks):
        seen += len(chunk)
        if i == len(chunks) - 1 or not sounds:
            end = timing["speech"] * seen / total
        else:
            end = sounds[min(round(seen / total * len(sounds)), len(sounds)) - 1]
        end = max(end, last)
        times.append((last, end))
        last = end
    return times


def _ass_time(t):
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_text(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_captions(script_scenes, scenes, font, out: Path):
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {config.WIDTH}
PlayResY: {config.HEIGHT}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},84,&H00FFFFFF,&H00FFFFFF,&H00140A05,&H80000000,0,0,0,0,100,100,0,0,1,7,2,2,90,130,470,1
Style: Heading,{font},74,&H0017D4FF,&H0017D4FF,&H30140A05,&H30140A05,0,0,0,0,100,100,0,0,3,22,0,8,110,110,230,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []

    def add(start, end, style, text, effect):
        lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},{style},,0,0,0,,"
                     f"{{{effect}}}{_ass_text(text)}")

    for s, timing in zip(script_scenes, scenes):
        start = timing["start"]
        end = start + timing["frames"] / config.FPS
        if s["on_screen_text"]:
            add(start + 0.15, end - 0.05, "Heading", s["on_screen_text"], r"\fad(200,120)")
        chunks = caption_chunks(s["narration"])
        for chunk, (a, b) in zip(chunks, chunk_times(chunks, timing)):
            add(start + a, start + b, "Caption", chunk,
                r"\fscx92\fscy92\t(0,90,\fscx100\fscy100)")
    out.write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


# ---------- final mix ----------

def assemble(segments, scenes, narration, music, captions: Path, out: Path):
    total = sum(s["frames"] for s in scenes) / config.FPS
    args = []
    for s in segments:
        args += ["-i", s]
    args += ["-i", narration]
    if music:
        args += ["-stream_loop", -1, "-i", music]

    graph, last = [], "0:v"
    for i in range(1, len(segments)):
        graph.append(f"[{last}][{i}:v]xfade=transition=fade:duration={CROSSFADE}"
                     f":offset={scenes[i]['start']:.4f}[x{i}]")
        last = f"x{i}"
    # Relative, because ffmpeg filters can't take a Windows drive letter.
    fonts = Path(os.path.relpath(config.FONTS_DIR, captions.parent)).as_posix()
    graph.append(f"[{last}]ass={captions.name}:fontsdir={fonts}[v]")

    n = len(segments)
    level = f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample={RATE}[a]"
    if music:
        graph += [
            f"[{n}:a]aformat=channel_layouts=stereo,asplit=2[voice][key]",
            f"[{n + 1}:a]aresample={RATE},aformat=channel_layouts=stereo,"
            f"atrim=0:{total:.3f},volume=0.30,afade=t=in:d=0.5,"
            f"afade=t=out:st={total - 2:.3f}:d=2[bed]",
            "[bed][key]sidechaincompress=threshold=0.03:ratio=5:attack=20:release=350[duck]",
            f"[voice][duck]amix=inputs=2:duration=first:normalize=0,{level}",
        ]
    else:
        graph.append(f"[{n}:a]aformat=channel_layouts=stereo,{level}")

    _ffmpeg([*args, "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
             "-t", f"{total:.3f}", "-r", config.FPS, "-c:v", "libx264",
             "-preset", "fast", "-crf", 19, "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out],
            cwd=captions.parent)

    seconds, streams = probe(out)
    kinds = {s["codec_type"] for s in streams}
    if not {"video", "audio"} <= kinds or not (
            config.MIN_SECONDS <= seconds <= config.MAX_SECONDS):
        raise RuntimeError(f"final check failed: {seconds:.1f}s, streams {kinds}")
    return seconds


def cover(reel, out):
    _ffmpeg(["-ss", 1.5, "-i", reel, "-frames:v", 1, "-q:v", 3, out])
