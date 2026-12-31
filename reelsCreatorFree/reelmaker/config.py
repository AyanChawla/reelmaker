"""Settings. Everything runs on this computer: no accounts, no keys, no bills."""
import sys
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8090
WINDOWS = sys.platform == "win32"

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
FONTS_DIR = ROOT / "fonts"
MUSIC_DIR = ROOT / "music"
MODELS_DIR = ROOT / "models"
TOOLS_DIR = ROOT / "tools"
OUTPUT_DIR = ROOT / "reels"      # finished reels land here
VIDEOS_DIR = ROOT / "dreels"     # a copy of every finished video, and nothing else
DATA_DIR = ROOT / "data"         # job state, reusable pieces and logs

WIDTH, HEIGHT, FPS = 1080, 1920, 30
MIN_SECONDS, MAX_SECONDS = 60, 90
SCENES = 11
MAX_VIDEO_SCENES_IN_MIX = 4

# Model files (downloaded by setup.py)
SCRIPT_MODEL = "gemma-4-12b-it-qat-q4_0.gguf"
IMAGE_MODEL = "z_image_turbo-Q6_K.gguf"
IMAGE_TEXT_MODEL = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
IMAGE_VAE = "ae.safetensors"
VIDEO_MODEL = "Wan2_2-TI2V-5B-Turbo-Q8_0.gguf"
VIDEO_TEXT_MODEL = "umt5-xxl-encoder-Q8_0.gguf"
VIDEO_DECODER = "taew2_2.safetensors"  # the full decoder needs 3.4 GB of video memory
VOICE_MODEL = "kokoro-v1.0.onnx"
VOICE_STYLES = "voices-v1.0.bin"

IMAGE_SIZE = (720, 1280)
IMAGE_STEPS = 8
# The video model was trained at this size. Smaller sizes give broken pictures, so a
# card that runs out of memory gets shorter clips instead, never smaller ones.
VIDEO_SIZE = (704, 1280)
VIDEO_FPS = 16
VIDEO_LENGTHS = [81, 61, 45, 33]  # frames, longest first; must be 4n + 1

LANGUAGES = {
    "en-IN": {
        "label": "English (Indian accent)",
        "write": "clear, conversational Indian English",
        "phonemes": "en-gb", "accent": "indian", "voice": "hm_omega",
        "font": "Roboto Black",
    },
    "en-US": {
        "label": "English (US accent)",
        "write": "clear, conversational English",
        "phonemes": "en-us", "accent": None, "voice": "am_michael",
        "font": "Roboto Black",
    },
    "hinglish": {
        "label": "Hinglish",
        "write": "Hinglish: everyday spoken Hindi mixed with English tech terms, "
                 "written entirely in Roman (Latin) script",
        "phonemes": "hi", "accent": "indian", "voice": "hm_omega",
        "font": "Roboto Black", "spoken": True,
    },
    "hi-IN": {
        "label": "Hindi",
        "write": "simple spoken Hindi in Devanagari script; keep common tech terms "
                 "that Indians say in English, also written in Devanagari",
        "phonemes": "hi", "accent": "indian", "voice": "hm_omega",
        "font": "Noto Sans Devanagari",
    },
}
