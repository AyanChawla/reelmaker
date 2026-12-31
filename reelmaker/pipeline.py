import os, re, json, time, asyncio, subprocess
from pathlib import Path
import requests, edge_tts, imageio_ffmpeg
from dotenv import load_dotenv
from mutagen.mp3 import MP3
from PIL import Image, ImageDraw, ImageFont

load_dotenv()
ROOT = Path(__file__).parent
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
W, H = 1080, 1920
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
VOICE = os.getenv("VOICE", "hi-IN-MadhurNeural")
_sd = None

PROMPT = """You write Instagram reels about tech for Indian viewers.
Concept: {concept}
Think about the hook, the story and accuracy first. No invented statistics or news.
Return JSON only:
{{"title": str, "post_caption": str, "scenes": [
 {{"voice": str, "caption": str, "visual": "ai"|"text", "query": str}}]}}
Rules: 12-14 scenes, 160-190 spoken words in total.
voice: natural Hinglish for a Hindi TTS voice: Hindi words in Devanagari, English tech words in Latin script.
caption: the same line in Roman-script Hinglish.
visual: ai for a picture (query = concrete English image prompt under 30 words showing
a physical object or metaphor, no text in image), text for definitions, steps or code
(query = max 12 words to show on screen).
Explain the mechanism step by step with one concrete example.
First scene is a strong hook. Last scene is a short call to follow."""

PROVIDERS = {
    "Gemini": ("GEMINI_API_KEY", [MODEL, "gemini-flash-lite-latest"]),
    "Groq Qwen": ("GROQ_API_KEY", ["qwen/qwen3.8-27b"]),
    "Groq GPT-OSS": ("GROQ_API_KEY", ["openai/gpt-oss-120b"]),
    "Z.ai GLM": ("ZAI_API_KEY", ["glm-4.7-flash"]),
}
last_used = ""
STYLE = "bold flat vector illustration, dark navy background, neon accents"

def call_model(provider, model, key, prompt):
    if provider == "Gemini":
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key}, timeout=(10, 90),
            json={"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"responseMimeType": "application/json"}})
    else:
        url = "https://api.groq.com/openai/v1/chat/completions"
        body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        if provider == "Z.ai GLM":
            url = "https://api.z.ai/api/paas/v4/chat/completions"
            body["thinking"] = {"type": "disabled"}
        else:
            body["reasoning_effort"] = "none" if "qwen" in model else "low"
        r = requests.post(url, headers={"Authorization": f"Bearer {key}"},
                          timeout=(10, 90), json=body)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
    if provider == "Gemini":
        parts = r.json()["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    else:
        text = r.json()["choices"][0]["message"]["content"]
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start = re.search(r"[\[{]", text).start()
    return json.JSONDecoder().raw_decode(text[start:])[0]

def ask_ai(prompt, provider="Gemini"):
    global last_used
    errors = []
    for name in [provider] + [n for n in PROVIDERS if n != provider]:
        env, models = PROVIDERS[name]
        key = os.getenv(env)
        if not key:
            errors.append(f"{name}: no {env} in .env")
            continue
        for model in models:
            try:
                print(f"Asking {name} ({model})")
                result = call_model(name, model, key, prompt)
                last_used = f"{name} ({model})"
                return result
            except Exception as e:
                print(f"{model} failed: {e}")
                errors.append(f"{model}: {str(e)[:80]}")
    raise RuntimeError("No model worked. " + " | ".join(errors))

def write_script(concept, provider="Gemini"):
    return ask_ai(PROMPT.format(concept=concept), provider)

IDEAS = ROOT / "ideas_v2.json"
DEFAULT_IDEAS = [
    "How does the CAP theorem limit database choices?",
    "How does branch prediction speed up a CPU?",
    "How does speculative decoding work?",
    "Why does a database index make reads faster but writes slower?",
    "How does HTTPS agree on a secret key over a public network?",
]

def load_ideas():
    if IDEAS.exists():
        return json.loads(IDEAS.read_text("utf-8"))
    return {"current": DEFAULT_IDEAS, "history": list(DEFAULT_IDEAS)}

def norm(text):
    return re.sub(r"[^a-z0-9]+", "", text.lower())

def new_ideas(provider="Gemini"):
    data = load_ideas()
    seen = {norm(i) for i in data["history"]}
    fresh = []
    for _ in range(3):
        used = "\n".join(data["history"] + fresh)
        result = ask_ai(
            "Suggest 5 reel topics for curious software engineers. Each is one precise "
            "question about HOW or WHY a specific mechanism works, in systems, databases, "
            "CPU architecture, networking, ML internals or security. Good examples: "
            "How does the CAP theorem limit database choices? "
            "How does branch prediction speed up a CPU? How does speculative decoding work? "
            "Bad: broad tips, lifestyle advice, 'X explained', news or hype. "
            "Name the exact technique and use 5 different areas. "
            "Do not repeat or rephrase the topic of any of these:\n"
f"{used}\nReturn only a JSON array of strings.", provider)
        for idea in result:
            if norm(idea) not in seen and len(fresh) < 5:
                seen.add(norm(idea))
                fresh.append(idea)
        if len(fresh) == 5:
            break
    if not fresh:
        raise RuntimeError("No new ideas came back, try again.")
    data = {"current": fresh, "history": data["history"] + fresh}
    IDEAS.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return fresh

def edge_say(text, path, rate):
    for attempt in range(3):
        try:
            asyncio.run(edge_tts.Communicate(text, VOICE, rate=f"{rate:+d}%").save(str(path)))
            return True
        except Exception as e:
            print(f"Edge voice failed (attempt {attempt + 1}): {e}")
            time.sleep(3 * (attempt + 1))
    return False

def google_say(text, path, rate):
    from gtts import gTTS
    raw = path.with_suffix(".raw.mp3")
    gTTS(text, lang="hi", tld="co.in").save(str(raw))
    speed = 1.1 * (1 + rate / 100)
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(raw),
                    "-filter:a", f"atempo={speed:.2f}", str(path)], check=True)

def speak(scenes, folder, rate):
    paths = [folder / f"voice{i}.mp3" for i in range(len(scenes))]
    if not all(edge_say(s["voice"], p, rate) for s, p in zip(scenes, paths)):
        print("Using the Google backup voice for the whole reel")
        for s, p in zip(scenes, paths):
            google_say(s["voice"], p, rate)
    return paths, [MP3(p).info.length for p in paths]

def font(size):
    for f in ("C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default(size)

def draw_text(img, text, size, center_y, color):
    d, f = ImageDraw.Draw(img), font(size)
    lines = [""]
    for word in text.split():
        trial = f"{lines[-1]} {word}".strip()
        if d.textlength(trial, font=f) > W - 160 and lines[-1]:
            lines.append(word)
        else:
            lines[-1] = trial
    y = center_y - len(lines) * size * 0.65
    for line in lines:
        d.text((W / 2, y), line, font=f, fill=color, anchor="ma",
               stroke_width=6, stroke_fill="black")
        y += size * 1.3

def ai_image(prompt, path):
    global _sd
    try:
        import torch
        from diffusers import AutoPipelineForText2Image
        if not torch.cuda.is_available():
            return False
        if _sd is None:
            _sd = AutoPipelineForText2Image.from_pretrained(
                "stabilityai/sd-turbo", torch_dtype=torch.float16, variant="fp16")
            _sd.enable_model_cpu_offload()
        _sd(prompt, num_inference_steps=2, guidance_scale=0.0,
            width=512, height=896).images[0].save(path)
        return True
    except Exception as e:
        print("AI image skipped:", e)
        return False

def make_visual(scene, i, folder):
    path = folder / f"v{i}.png"
    q = scene.get("query", "")
    if scene.get("visual") != "text" and ai_image(f"{q}, {STYLE}", path):
        return path
    img = Image.new("RGB", (W, H), (16, 32, 64))
    draw_text(img, q if scene.get("visual") == "text" else scene["caption"], 90, 760, "#7FFFD4")
    img.save(path)
    return path

def encoder():
    args = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23"]
    test = subprocess.run([FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i",
        "color=s=1080x1920:d=0.2", *args, "-f", "null", "-"], capture_output=True)
    return args if test.returncode == 0 else ["-c:v", "libx264", "-preset", "veryfast"]

def render_scene(scene, i, visual, audio, dur, folder, fast, codec):
    words = scene["caption"].split()
    chunks = [" ".join(words[j:j+4]) for j in range(0, len(words), 4)] or [""]
    src = ["-loop", "1", "-framerate", "30", "-i", str(visual)]
    base = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if not fast:
        base += (f",zoompan=z='min(1+0.0006*on,1.15)':x='iw/2-iw/zoom/2':"
                 f"y='ih/2-ih/zoom/2':d=1:s={W}x{H}:fps=30")
    if scene.get("visual") != "text":
        # second half is a closer crop of the same image
        graph = [f"[0:v]{base},split[wide][z]",
                 f"[z]crop=iw/1.25:ih/1.25,scale={W}:{H}[near]",
                 f"[wide][near]overlay=enable='gte(t,{dur/2:.2f})'[b0]"]
    else:
        graph = [f"[0:v]{base}[b0]"]
    inputs, last = [], "b0"
    total = sum(len(c) for c in chunks) or 1
    start = 0.0
    for k, chunk in enumerate(chunks):
        png = folder / f"c{i}_{k}.png"
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw_text(img, chunk, 72, 1350, "#FFE14D")
        img.save(png)
        end = start + dur * len(chunk) / total
        inputs += ["-i", str(png)]
        graph.append(f"[{last}][{k+2}:v]overlay=enable='between(t,{start:.2f},{end:.2f})'[b{k+1}]")
        last, start = f"b{k+1}", end
    out = folder / f"scene{i}.mp4"
    cmd = [FFMPEG, "-y", "-loglevel", "error", *src, "-i", str(audio), *inputs,
           "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "1:a",
           "-t", f"{dur:.3f}", "-r", "30", *codec,
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-500:])
    return out

def make_images(script, progress):
    slug = re.sub(r"[^a-z0-9]+", "-", script["title"].lower()).strip("-")[:40]
    folder = ROOT / "reels" / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug or 'reel'}"
    folder.mkdir(parents=True)
    images = []
    for i, s in enumerate(script["scenes"]):
        progress(i / len(script["scenes"]), f"Image {i+1}")
        images.append(str(make_visual(s, i, folder)))
    return str(folder), images

def build_reel(script, folder, fast, progress):
    folder, scenes = Path(folder), script["scenes"]
    visuals = [folder / f"v{i}.png" for i in range(len(scenes))]
    if not all(v.exists() for v in visuals):
        raise RuntimeError("Scene count changed. Click 'Make images' again.")
    (folder / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), "utf-8")
    (folder / "caption.txt").write_text(script.get("post_caption", ""), "utf-8")
    t0 = time.time()
    progress(0.05, "Recording voiceover")
    audio, durs = speak(scenes, folder, 0)
    if not 60 <= sum(durs) <= 90:
        rate = max(-20, min(35, round((sum(durs) / 75 - 1) * 100)))
        audio, durs = speak(scenes, folder, rate)
    t1 = time.time()
    codec, clips = encoder(), []
    for i, s in enumerate(scenes):
        progress(0.2 + 0.75 * i / len(scenes), f"Rendering {i+1} of {len(scenes)}")
        clips.append(render_scene(s, i, visuals[i], audio[i], durs[i], folder, fast, codec))
    listing = folder / "list.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips))
    final = folder / "reel.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(listing), "-c", "copy", str(final)], check=True)
    note = (f"Length {sum(durs):.0f}s. Voice took {t1-t0:.0f}s, "
            f"rendering {time.time()-t1:.0f}s ({codec[1]}).")
    return str(final), str(folder), note
