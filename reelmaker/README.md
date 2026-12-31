# Reel Maker (Windows) | Quickstart
1. Install Python 3.12 from python.org and tick "Add to PATH".
2. Open `.env` in Notepad and paste both keys.
3. Double-click `setup.bat` once, then `run.bat`.

- Reels are saved in `reels/<date-title>/reel.mp4` with the script and post - caption.
- The first AI image downloads the SD-Turbo model (a few GB). Voice needs internet.
- Female voice: set VOICE=hi-IN-SwaraNeural

# Reel Maker | Details
 
Makes 60–90 second vertical Hinglish tech reels on Windows: script, images, voiceover and captions.
 
## Requirements
- Windows laptop. An NVIDIA GPU (such as an RTX 3050 4 GB) is needed for AI images; without it, scenes become text cards.
- Python 3.12 from https://www.python.org/downloads/ (tick **Add to PATH**)
- Internet, and a few GB of free disk space
 
## Files
| File | Purpose |
|---|---|
| `app.py` | The web UI |
| `pipeline.py` | Script, images, voice and video |
| `.env` | Your API keys |
| `requirements.txt` | Python packages |
| `setup.bat` / `run.bat` | Install once / start the app |
 
## API keys
You need **at least one** script model key. Groq is recommended.
Free limits change often, so check your account page.
 
### Groq (covers "Groq Qwen" and "Groq GPT-OSS")
1. Go to https://console.groq.com/keys and sign in.
2. Click **Create API Key**.
3. Copy it immediately into `GROQ_API_KEY`.
 
### Google Gemini
1. Go to https://aistudio.google.com/api-keys and sign in with Google.
2. Click **Create API key** (pick or create a project if asked).
3. Copy it into `GEMINI_API_KEY`.
 
Google may use free-tier content to improve its products.
 
### Z.ai (GLM)
1. Sign up at https://z.ai
2. Open the API Keys page from your account or the developer platform.
3. Create a key and copy it into `ZAI_API_KEY`.

### Pixabay key
1. Sign up at https://pixabay.com/api/docs/
2. Create a key and copy it into `PIXABAY_API_KEY`.
 
### No key needed
Edge TTS (voice), gTTS (backup voice), SD-Turbo (images), FFmpeg (video).
 
### The `.env` file
Open it in Notepad. No quotes, no spaces around `=`.
 
    GROQ_API_KEY=your_key
    GEMINI_API_KEY=your_key
    ZAI_API_KEY=your_key
    GEMINI_MODEL=gemini-3.8-flash
    VOICE=hi-IN-MadhurNeural
 
For a female voice use `VOICE=hi-IN-SwaraNeural`.
Never share this file or upload it to GitHub.
 
## Install and run
1. Double-click `setup.bat` once (large download).
2. Double-click `run.bat`. The UI opens in your browser. Keep the black window open.
 
Already installed an older version? Run this in Command Prompt, inside the app folder:
 
    venv\Scripts\activate
    pip install -U edge-tts gtts
 
## Using it
1. Pick an AI model. If it fails, the app tries the others you have keys for.
2. Type a concept, or pick one from **Suggest ideas**.
3. **Write script**, then check the facts and edit if needed.
4. **Make images**, then replace any weak ones.
5. **Build reel**. Tick **Fast mode** to skip the zoom.
 
If you change the number of scenes, make the images again.
 
Output is in `reels\<date-title>\`: `reel.mp4`, `script.json`, `caption.txt`.
Idea history is in `ideas_v2.json`; delete it to reset.
 
## Troubleshooting
| Problem | What to do |
|---|---|
| 503 or timeout | The model is busy. Pick another in the dropdown. |
| 401 or 403 | Check the key in `.env`, then restart. |
| 404 model not found | The model was renamed. For Gemini change `GEMINI_MODEL`; for others edit `PROVIDERS` in `pipeline.py`. |
| 429 | Free limit reached. Wait or switch model. |
| Edge voice failed | The backup voice is used automatically. Turn off any VPN or try another network. |
| Only text cards | Read the "AI image skipped" line in the black window. |
| First image is very slow | SD-Turbo is downloading. |
 
Check each model's and service's terms before monetising reels.
 