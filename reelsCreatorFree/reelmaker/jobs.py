"""Reel jobs: draft -> your review -> build -> finished folder."""
import copy
import hashlib
import json
import logging
import re
import secrets
import shutil
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from . import config, engines, render, writer

log = logging.getLogger(__name__)
UNEXPECTED = "Something went wrong on this step. Details are in data/app.log. Try again."


def _save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for wait in (0.1, 0.3, 1, None):
        try:
            tmp.replace(path)
            return
        except PermissionError:  # Windows: antivirus or a reader has the file open
            if wait is None:
                raise
            time.sleep(wait)


def _slug(title):
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")[:50].strip("-")


def _keep_awake(on):
    """Stops Windows going to sleep during a long build."""
    if config.WINDOWS:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


class Busy(Exception):
    pass


class Pace:
    """Learns how long each step takes on this computer, for the time-left estimate."""

    def __init__(self):
        self._path = config.DATA_DIR / "pace.json"
        try:
            self._seconds = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._seconds = {}

    def add(self, kind, seconds):
        old = self._seconds.get(kind)
        self._seconds[kind] = seconds if old is None else 0.5 * old + 0.5 * seconds
        _save_json(self._path, self._seconds)

    def left(self, **steps):
        """Seconds for the remaining steps, or None if one was never timed here."""
        if any(n and k not in self._seconds for k, n in steps.items()):
            return None
        return round(sum(n * self._seconds.get(k, 0) for k, n in steps.items()))


class Jobs:
    def __init__(self):
        self._lock = threading.RLock()
        # One worker: every step wants the whole computer.
        self._work = ThreadPoolExecutor(1)
        self._dir = config.DATA_DIR / "jobs"
        self._jobs = {}
        self._ideas_state = {"loading": False, "error": None}
        self._pace = Pace()
        for path in sorted(self._dir.glob("*.json")):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                self._jobs[job["id"]] = job
            except (ValueError, KeyError):
                log.warning("skipping unreadable job file %s", path)
                continue
            if job["status"] == "building":
                self._update(job["id"], status="review",
                             error="The app was closed during this build. Press Make reel to "
                                   "carry on; finished pieces are reused.")
            elif job["status"] == "drafting":
                self._update(job["id"], status="failed",
                             error="The app was closed while writing this script.")

    # ----- state -----

    def _update(self, job_id, **changes):
        with self._lock:
            self._jobs[job_id].update(changes)
            _save_json(self._dir / f"{job_id}.json", self._jobs[job_id])

    def get(self, job_id):
        with self._lock:
            return copy.deepcopy(self._jobs.get(job_id))

    def all(self):
        with self._lock:
            return sorted(copy.deepcopy(list(self._jobs.values())),
                          key=lambda j: j["created"], reverse=True)

    def _busy(self):
        return any(j["status"] in ("drafting", "building") for j in self._jobs.values())

    # ----- ideas -----

    def _ideas_path(self):
        return config.DATA_DIR / "ideas" / f"{date.today().isoformat()}.json"

    def ideas(self, refresh=False):
        """Today's ideas. Made once a day, on the first visit or on refresh."""
        with self._lock:
            path = self._ideas_path()
            current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            state = self._ideas_state
            if refresh and self._busy():
                raise Busy("Wait for the current reel to finish, then ask for new ideas.")
            if not state["loading"] and not self._busy() and (
                    refresh or (not current and not state["error"])):
                state.update(loading=True, error=None)
                self._work.submit(self._make_ideas, path)
            return {"ideas": current, **state}

    def _make_ideas(self, path):
        error = None
        try:
            engines.allow()
            used = []
            for old in sorted(path.parent.glob("*.json")):
                used += [i["concept"] for i in json.loads(old.read_text(encoding="utf-8"))]
            used += [j["concept"][:150] for j in reversed(self.all())]
            _save_json(path, writer.suggest_ideas(used))
        except engines.EngineError as e:
            error = str(e)
        except Exception:
            log.exception("ideas failed")
            error = UNEXPECTED
        with self._lock:
            self._ideas_state.update(loading=False, error=error)

    # ----- draft -----

    def create(self, concept, language, visuals):
        with self._lock:
            if self._busy():
                raise Busy("One reel is already being worked on. Wait for it, or stop it.")
            job_id = secrets.token_hex(6)
            self._jobs[job_id] = {
                "id": job_id, "created": datetime.now().isoformat(timespec="seconds"),
                "concept": concept, "language": language, "visuals": visuals,
                "status": "drafting", "stage": "Writing the script",
                "progress": 0, "left": self._pace.left(script=1), "error": None,
                "warnings": [], "script": None, "sources": [], "folder": None,
                "seconds": None,
            }
            self._update(job_id)
        self._work.submit(self._draft, job_id)
        return self.get(job_id)

    def _draft(self, job_id):
        job = self.get(job_id)
        started = time.monotonic()
        try:
            engines.allow()
            script, sources = writer.write_script(
                job["concept"], job["language"], job["visuals"])
            self._pace.add("script", time.monotonic() - started)
            self._update(job_id, status="review", script=script, sources=sources)
        except engines.Stopped:
            self._update(job_id, status="failed", error="Stopped.")
        except (engines.EngineError, ValueError) as e:
            self._update(job_id, status="failed", error=str(e))
        except Exception:
            log.exception("draft %s failed", job_id)
            self._update(job_id, status="failed", error=UNEXPECTED)

    def stop(self, job_id):
        with self._lock:
            if self._jobs[job_id]["status"] in ("drafting", "building"):
                self._update(job_id, stage="Stopping", left=None)
                engines.stop()
        return self.get(job_id)

    # ----- build -----

    def build(self, job_id, raw_script):
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] not in ("review", "done"):
                raise Busy("This reel isn't waiting for approval.")
            if self._busy():
                raise Busy("Another reel is being worked on. Wait for it, or stop it.")
            script = writer.clean_script(raw_script, job["language"], job["visuals"])
            self._update(job_id, script=script, status="building", error=None,
                         warnings=[], stage="Starting", progress=0, left=None)
        self._work.submit(self._build, job_id)
        return self.get(job_id)

    def _build(self, job_id):
        try:
            engines.allow()
            _keep_awake(True)
            self._run_build(self.get(job_id))
        except engines.Stopped:
            self._update(job_id, status="review",
                         error="Stopped. Press Make reel to carry on; finished pieces "
                               "are reused.")
        except (engines.EngineError, render.LengthError) as e:
            self._update(job_id, status="review", error=str(e))
        except Exception:
            log.exception("build %s failed", job_id)
            self._update(job_id, status="review", error=UNEXPECTED)
        finally:
            _keep_awake(False)

    def _run_build(self, job):
        job_id, script = job["id"], job["script"]
        lang = config.LANGUAGES[job["language"]]
        scenes_in = script["scenes"]
        work = config.DATA_DIR / "work" / job_id
        work.mkdir(parents=True, exist_ok=True)

        def made(kind, ext, make, *key):
            """Results are stored by their inputs, so a rebuild reuses them."""
            digest = hashlib.sha256(json.dumps([kind, *key]).encode()).hexdigest()[:16]
            path = work / f"{kind}-{digest}.{ext}"
            if not path.exists():
                started = time.monotonic()
                make(path)
                self._pace.add(kind, time.monotonic() - started)
            return path

        count = len(scenes_in)
        n_videos = sum(s["visual_type"] == "video" for s in scenes_in)
        steps = 2 * count + 5 * n_videos + 4  # rough weights for the progress bar
        done = 0

        def tell(stage, images=0, videos=0, voice=0):
            engines.check_stopped()
            self._update(job_id, stage=stage, progress=round(100 * done / steps),
                         left=self._pace.left(voice=voice, image=images, video=videos,
                                              edit=1))

        # Voice first: it is quick and tells us whether the length works.
        clips = []
        for i, s in enumerate(scenes_in):
            tell(f"Recording the voiceover ({i + 1} of {count})", count, n_videos, count - i)
            text = s.get("spoken") or s["narration"]
            clips.append(made("voice", "wav", lambda p, t=text: engines.speech(t, lang, p),
                              config.VOICE_MODEL, lang, text))
            done += 0.2
        narration, scenes = render.build_narration(clips, work)

        # All pictures, then all videos, so each model is loaded from disk as little
        # as possible.
        pictures, prompts = [], []
        for i, s in enumerate(scenes_in):
            tell(f"Drawing pictures ({i + 1} of {count})", count - i, n_videos)
            prompt = (f"{s['picture']} {script['look']}. Vertical composition with the main "
                      "subject in the middle and plain space at the top and bottom.")
            seed = int(hashlib.sha256(f"{job_id}{i}".encode()).hexdigest()[:7], 16)
            pictures.append(made("image", "png",
                                 lambda p, t=prompt, r=seed: engines.image(t, r, p),
                                 config.IMAGE_MODEL, prompt, seed, config.IMAGE_SIZE))
            prompts.append((prompt, seed))
            done += 1.8

        movies, warnings = {}, []
        for i, s in enumerate(scenes_in):
            if s["visual_type"] != "video":
                continue
            tell(f"Animating ({len(movies) + 1} of {n_videos})", 0, n_videos - len(movies))
            prompt = f"{s['motion']} {s['picture']} {script['look']}."
            try:
                movies[i] = made("video", "avi",
                                 lambda p, t=prompt, k=i: engines.video(
                                     t, pictures[k], prompts[k][1], p),
                                 config.VIDEO_MODEL, prompt, prompts[i])
            except engines.EngineError as e:
                log.warning("scene %s: %s", i + 1, e)
                movies[i] = None
                warnings.append(f"Scene {i + 1}: the video clip couldn't be made, so the "
                                "picture was used instead.")
            done += 5

        tell("Adding captions and mixing")
        started = time.monotonic()
        segments = []
        for i in range(count):
            engines.check_stopped()
            out = work / f"segment-{i:02d}.mp4"
            frames = render.segment_frames(scenes, i)
            if movies.get(i):
                render.video_segment(movies[i], out, frames)
            else:
                render.image_segment(pictures[i], out, frames, i)
            segments.append(out)
        captions = work / "captions.ass"
        render.write_captions(scenes_in, scenes, lang["font"], captions)
        temp_reel = work / "reel.mp4"
        track = config.MUSIC_DIR / writer.MUSIC[script["music"]]["file"]
        seconds = render.assemble(segments, scenes, narration, track, captions, temp_reel)
        self._pace.add("edit", time.monotonic() - started)

        name = f"{date.today().isoformat()}-{_slug(script['title']) or 'reel'}"
        folder, version = config.OUTPUT_DIR / name, 1
        # Checking dreels too means a new reel never overwrites an older video there.
        while folder.exists() or (config.VIDEOS_DIR / f"{folder.name}.mp4").exists():
            version += 1
            folder = config.OUTPUT_DIR / f"{name}-v{version}"
        folder.mkdir(parents=True)
        shutil.move(temp_reel, folder / "reel.mp4")
        render.cover(folder / "reel.mp4", folder / "cover.jpg")
        (folder / "caption.txt").write_text(
            f"{script['caption']}\n\n{' '.join(script['hashtags'])}\n", encoding="utf-8")
        _save_json(folder / "script.json", {**script, "concept": job["concept"],
                                            "sources": job["sources"]})
        try:
            config.VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folder / "reel.mp4", config.VIDEOS_DIR / f"{folder.name}.mp4")
        except OSError:
            log.exception("copy to dreels failed")
            warnings.append("The video couldn't be copied to the dreels folder. "
                            "It is still saved in the reels folder.")
        for s in segments:
            s.unlink(missing_ok=True)
        self._update(job_id, status="done", stage="Finished", progress=100, left=None,
                     folder=folder.name, seconds=round(seconds, 1), warnings=warnings)
