# Reels Creator (free version)

Type a tech concept, review the script, and get a finished 60-90 second vertical reel
(1080x1920) with AI video, AI pictures, voiceover, music, headings and captions.

Everything runs on your own laptop with open-source models. **No account, no API key, no
Google Cloud, no cost** apart from the download and electricity.

## Install and run (Windows)

1. Put this folder somewhere simple, such as `C:\ReelsCreator`. Not in OneDrive.
2. Update your graphics driver from https://www.nvidia.com/drivers.
3. Double-click **Start Reels Creator.bat**.

The first start downloads about 30 GB, so use a good connection and keep 40 GB free. If it is
interrupted, start it again and it carries on. After that, the page opens at
http://localhost:8090.

Windows may warn about an unknown publisher the first time: choose **More info**, then
**Run anyway**.

If Windows says a file such as `VCRUNTIME140.dll` is missing, install
https://aka.ms/vs/17/release/vc_redist.x64.exe.

## While it works

- Keep the laptop plugged in and the app window open. The page can be closed.
- Close games, browsers with many tabs and other heavy programs first.
- Reels take a long time on a 4 GB graphics card. The page shows the time left once it has
  timed each step on your laptop. Starting one before bed works well.
- **Stop** is safe. Finished pieces are kept, and **Make reel** carries on from there.

Each reel gets its own folder in `reels`: `reel.mp4`, `cover.jpg`, `caption.txt` (post text
and hashtags) and `script.json`. A copy of each video, and nothing else, goes in `dreels`.

## What it uses

| Job | Model or tool | Licence |
| --- | --- | --- |
| Ideas and script | Gemma 4 12B, run by llama.cpp | Apache 2.0, MIT |
| Background reading | Wikipedia (needs internet) | text not reused |
| Pictures | Z-Image Turbo 6B, run by stable-diffusion.cpp | Apache 2.0, MIT |
| Video clips | Wan 2.2 5B Turbo and the TAEHV decoder, animating those pictures | Apache 2.0, MIT |
| Voice | Kokoro 82M | Apache 2.0 |
| Music | 4 tracks in `music`, made with ACE-Step 1.5 | MIT |
| Editing | ffmpeg | GPL |

Check facts in the script before you build. A model that fits on a laptop makes more mistakes
than a large cloud model.

## Changing things

Models, voices, picture size and scene count are in `reelmaker/config.py`. Kokoro's other
Hindi voices are `hf_alpha`, `hf_beta` (female) and `hm_psi` (male).

To uninstall, delete the folder. Nothing is installed outside it.

## Problems

- Details of any failure are in `data\app.log` and `data\logs`.
- If the graphics card runs out of memory on a clip, the app makes shorter clips and
  remembers that in `data\video-length.json`. Delete that file to try full length again.
- Tests, which use no models: `tools\uv\uv.exe run python -m unittest -v test_app`
