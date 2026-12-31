"""Runs the open-source models on this computer, one at a time.

Script: llama.cpp. Images and video: stable-diffusion.cpp. Voice: Kokoro."""
import atexit
import functools
import json
import logging
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from . import config

log = logging.getLogger(__name__)


class EngineError(Exception):
    """Message is safe to show in the UI."""


class Stopped(Exception):
    """You pressed Stop."""


_gpu = threading.Lock()          # the card only has room for one model at a time
_state = threading.Lock()
_process = None
_stop = threading.Event()


def stop():
    _stop.set()
    _kill()


def allow():
    _stop.clear()


def check_stopped():
    if _stop.is_set():
        raise Stopped


def _kill():
    with _state:
        if _process and _process.poll() is None:
            _process.kill()


atexit.register(_kill)


def tool(name):
    exe = name + (".exe" if config.WINDOWS else "")
    found = next((p for p in sorted(config.TOOLS_DIR.rglob(exe)) if p.is_file()), None)
    if not found and not config.WINDOWS:
        found = shutil.which(name)
    if not found:
        raise EngineError(f"{exe} is missing. Close the app and start it again to "
                          "repair the installation.")
    return str(found)


def model(name):
    path = config.MODELS_DIR / name
    if not path.is_file():
        raise EngineError(f"The model file {name} is missing. Close the app and start "
                          "it again to download it.")
    return str(path)


def _start(cmd, log_path):
    global _process
    check_stopped()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    out = open(log_path, "w", encoding="utf-8", errors="replace")
    try:
        with _state:
            _process = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL,
                                        cwd=Path(cmd[0]).parent)
            return _process
    finally:
        out.close()  # the child keeps its own copy


@functools.lru_cache(maxsize=1)
def has_nvidia():
    """True when the image engine can really use an NVIDIA card."""
    try:
        r = subprocess.run([tool("sd-cli"), "--list-devices"], capture_output=True,
                           text=True, errors="replace", timeout=60,
                           cwd=Path(tool("sd-cli")).parent)
        return "cuda" in (r.stdout + r.stderr).lower()
    except (OSError, subprocess.SubprocessError, EngineError):
        return False


# ---------- script ----------

def generate_json(prompt, schema, think=False, max_tokens=9000):
    with _gpu:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        key = secrets.token_hex(16)
        log_path = config.DATA_DIR / "logs" / "script.log"
        p = _start([tool("llama-server"), "-m", model(config.SCRIPT_MODEL),
                    "--host", "127.0.0.1", "--port", str(port), "--api-key", key,
                    "-c", "16384", "-np", "1"], log_path)
        try:
            _wait_ready(p, port)
            body = {
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7, "max_tokens": max_tokens,
                "chat_template_kwargs": {"enable_thinking": think},
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "reply", "schema": schema}},
            }
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                json.dumps(body).encode(),
                {"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
            try:
                with urllib.request.urlopen(req, timeout=3600) as r:
                    text = json.load(r)["choices"][0]["message"]["content"]
            except (OSError, KeyError, ValueError) as e:
                check_stopped()
                log.warning("script model: %s", e)
                raise EngineError("The script model stopped unexpectedly. Close other "
                                  "large programs and try again.") from e
        finally:
            _kill()
            p.wait()
    try:
        return json.loads(text)
    except (ValueError, TypeError) as e:
        log.warning("bad JSON: %s", str(text)[:1000])
        raise EngineError("The script came back incomplete. Try again.") from e


def _wait_ready(p, port):
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        check_stopped()
        if p.poll() is not None:
            raise EngineError("The script model couldn't start. Close other large "
                              "programs to free memory, then try again. Details are in "
                              "data/logs/script.log.")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5):
                return
        except OSError:
            time.sleep(1)
    raise EngineError("The script model took more than 10 minutes to load.")


# ---------- images and video ----------

def _run_sd(args, prompt, out: Path, log_name):
    log_path = config.DATA_DIR / "logs" / log_name
    prompt_file = out.with_suffix(".prompt.txt")
    prompt_file.write_text(prompt, encoding="utf-8")
    raw = out.with_name(f"making-{out.name}")
    try:
        with _gpu:
            p = _start([tool("sd-cli"), *map(str, args), "--prompt-file", str(prompt_file),
                        "--offload-to-cpu", "--attn-type", "off,diffusion=flash",
                        "--vae-tiling", "-o", str(raw), "-v"], log_path)
            code = p.wait()
        check_stopped()
        if code or not raw.is_file():
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
            log.warning("%s exited with %s\n%s", log_name, code, tail)
            raise EngineError(f"This step failed. Details are in data/logs/{log_name}.")
        raw.replace(out)
    finally:
        prompt_file.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)


def image(prompt, seed, out: Path):
    w, h = config.IMAGE_SIZE
    _run_sd(["--diffusion-model", model(config.IMAGE_MODEL),
             "--llm", model(config.IMAGE_TEXT_MODEL), "--vae", model(config.IMAGE_VAE),
             "--cfg-scale", 1, "--steps", config.IMAGE_STEPS, "-W", w, "-H", h,
             "-s", seed], prompt, out, "image.log")


def _length_file():
    return config.DATA_DIR / "video-length.json"


def video_length_index():
    try:
        saved = int(json.loads(_length_file().read_text(encoding="utf-8")))
        return min(max(saved, 0), len(config.VIDEO_LENGTHS) - 1)
    except (OSError, ValueError, TypeError):
        return 0


def video(prompt, first_frame: Path, seed, out: Path):
    """Animates a picture. Makes a shorter clip if the graphics card runs out of memory."""
    w, h = config.VIDEO_SIZE
    for i in range(video_length_index(), len(config.VIDEO_LENGTHS)):
        try:
            _run_sd(["-M", "vid_gen", "--diffusion-model", model(config.VIDEO_MODEL),
                     "--t5xxl", model(config.VIDEO_TEXT_MODEL),
                     "--tae", model(config.VIDEO_DECODER), "--vae-tile-size", "192x192",
                     "-i", first_frame.resolve(),
                     "--sampling-method", "euler", "--steps", 4, "--cfg-scale", 1,
                     "--sigmas", "1,0.9375,0.8333,0.625,0", "-W", w, "-H", h,
                     "--video-frames", config.VIDEO_LENGTHS[i], "--fps", config.VIDEO_FPS,
                     "-s", seed], prompt, out, "video.log")
        except EngineError:
            log.warning("video with %s frames failed", config.VIDEO_LENGTHS[i])
            continue
        _length_file().write_text(str(i), encoding="utf-8")
        return
    raise EngineError("This computer couldn't make the video clip. Details are in "
                      "data/logs/video.log.")


# ---------- voice ----------

# Moves British phonemes towards Indian English: dental th and plain long vowels. Changing
# t, d, v or w as well sounds stronger, but then a speech recogniser misheard some words.
_INDIAN = [("θ", "t"), ("ð", "d"), ("əʊ", "oː"), ("eɪ", "eː")]


def _indian(text):
    for old, new in _INDIAN:
        text = text.replace(old, new)
    return text


@functools.lru_cache(maxsize=1)
def _kokoro():
    from kokoro_onnx import Kokoro
    return Kokoro(model(config.VOICE_MODEL), model(config.VOICE_STYLES))


def phonemes(text, lang):
    """Phonemes for the voice model, with any English words inside Hindi marked up."""
    raw = _kokoro().tokenizer.phonemize(text, lang["phonemes"])
    if lang["phonemes"] == "hi":
        # espeak marks language switches as "(en)...(hi)"; the tags must not be spoken.
        parts = re.split(r"\((en|hi)[^)]*\)", "(hi)" + raw)
        text = "".join(_indian(body) if code == "en" else body
                       for code, body in zip(parts[1::2], parts[2::2])).strip()
        # espeak writes the flapped r in "thoda" as "r.", which the voice reads as a full stop.
        return re.sub(r"r\.(?=\S)", "ɽ", text)
    return _indian(raw) if lang["accent"] == "indian" else raw


def speech(text, lang, out: Path):
    """Writes the narration and, next to it, when each sound is spoken."""
    check_stopped()
    sounds = phonemes(text, lang)
    audio, rate, spoken = _kokoro().create_timed(sounds, voice=lang["voice"],
                                                 is_phonemes=True)
    ends = [float(t.end) for t in spoken]
    out.with_suffix(".json").write_text(json.dumps(ends), encoding="utf-8")
    tmp = out.with_suffix(".part")
    samples = (audio.clip(-1, 1) * 32767).astype("<i2")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    tmp.replace(out)
