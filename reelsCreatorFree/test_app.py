"""Tests that fake every model, so they run in a few minutes on any computer.

python -m unittest -v test_app
"""
import array
import hashlib
import http.client
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import app
import setup
from reelmaker import config, engines, render, writer


def fake_script(language="en-IN"):
    line = "This is a short test line, and it has about seventeen words in it to read."
    scene = {"narration": line, "on_screen_text": "Heading {x}", "picture": "A cube.",
             "motion": "It turns."}
    if config.LANGUAGES[language].get("spoken"):
        scene["spoken"] = line
    return {"title": "How a Bloom filter works", "look": "flat", "music": "curious",
            "caption": "Test.", "hashtags": ["#tech"],
            "scenes": [{**scene, "visual_type": "video" if i % 2 == 0 else "image"}
                       for i in range(config.SCENES)]}


def fake_speech(seconds):
    def make(text, lang, out):
        rate = 24000
        quiet = [0] * (rate // 4)
        tone = [int(9000 * math.sin(i / 12)) for i in range(int(rate * seconds))]
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(array.array("h", quiet + tone + quiet).tobytes())
        out.with_suffix(".json").write_text(
            json.dumps([0.25 + seconds * i / 60 for i in range(1, 61)]))
    return make


def ff(*args):
    subprocess.run([engines.tool("ffmpeg"), "-loglevel", "error", "-y", "-f", "lavfi",
                    *map(str, args)], check=True)


def fake_image(prompt, seed, out):
    ff("-i", "testsrc=s=360x640", "-frames:v", 1, "-f", "image2", "-c:v", "png", out)


def fake_video(prompt, first_frame, seed, out):
    if fake_video.calls == 1:
        fake_video.calls += 1
        raise engines.EngineError("out of memory")
    fake_video.calls += 1
    ff("-i", "testsrc2=s=240x416:r=16:d=5", "-c:v", "mjpeg", out)


class AppTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=config.ROOT)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        fake_video.calls = 0
        for name, value in (("DATA_DIR", root / "data"), ("OUTPUT_DIR", root / "reels"),
                            ("VIDEOS_DIR", root / "dreels")):
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.fakes = {
            "speech": mock.Mock(side_effect=fake_speech(5.6)),
            "image": mock.Mock(side_effect=fake_image),
            "video": mock.Mock(side_effect=fake_video),
            "generate_json": mock.Mock(return_value=fake_script()),
            "_start": mock.Mock(side_effect=AssertionError("real model in a test")),
        }
        for name, fake in self.fakes.items():
            p = mock.patch.object(engines, name, fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(writer, "background", return_value=("", []))
        p.start()
        self.addCleanup(p.stop)
        self.server = app.make_server(0)
        self.token = self.server.RequestHandlerClass.token
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=60)
        h = {"X-Reels-Token": self.token, **(headers or {})}
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        is_json = r.getheader("Content-Type") == "application/json"
        return r.status, json.loads(data) if is_json else data

    def wait(self, job_id, *statuses):
        for _ in range(1200):
            job = self.call("GET", f"/api/jobs/{job_id}")[1]
            if job["status"] in statuses:
                return job
            time.sleep(0.5)
        self.fail(f"stuck at {job['status']}: {job['stage']}")

    def draft(self, **kw):
        status, job = self.call("POST", "/api/jobs", {
            "concept": "Bloom filters", "language": "en-IN", "visuals": "mix", **kw})
        self.assertEqual(status, 200)
        return self.wait(job["id"], "review", "failed")

    def test_full_reel(self):
        job = self.draft()
        kinds = [s["visual_type"] for s in job["script"]["scenes"]]
        self.assertEqual(kinds.count("video"), config.MAX_VIDEO_SCENES_IN_MIX)
        self.assertEqual(self.fakes["speech"].call_count, 0)  # nothing made before approval
        self.call("POST", f"/api/jobs/{job['id']}/build", {"script": job["script"]})
        job = self.wait(job["id"], "done", "review")
        self.assertEqual(job["status"], "done", job["error"])
        self.assertTrue(60 <= job["seconds"] <= 90)
        self.assertEqual(len(job["warnings"]), 1)
        self.assertIn("Scene 3", job["warnings"][0])
        folder = config.OUTPUT_DIR / job["folder"]
        self.assertEqual({p.name for p in folder.iterdir()},
                         {"reel.mp4", "cover.jpg", "caption.txt", "script.json"})
        self.assertTrue((config.VIDEOS_DIR / f"{folder.name}.mp4").is_file())
        _, streams = render.probe(folder / "reel.mp4")
        video = next(s for s in streams if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (1080, 1920))
        status, part = self.call("GET", f"/media/{job['id']}/reel.mp4",
                                 headers={"Range": "bytes=0-99"})
        self.assertEqual((status, len(part)), (206, 100))

    def test_wrong_length_stops_before_the_slow_steps(self):
        self.fakes["speech"].side_effect = fake_speech(14)
        job = self.draft()
        self.call("POST", f"/api/jobs/{job['id']}/build", {"script": job["script"]})
        job = self.wait(job["id"], "review", "done")
        self.assertIn("Shorten", job["error"])
        self.assertEqual(self.fakes["image"].call_count, 0)

    def test_stop_keeps_finished_pieces(self):
        def slow_image(prompt, seed, out):
            engines.check_stopped()
            fake_image(prompt, seed, out)
            time.sleep(0.3)
        self.fakes["image"].side_effect = slow_image
        job = self.draft(visuals="images")
        self.call("POST", f"/api/jobs/{job['id']}/build", {"script": job["script"]})
        while self.fakes["image"].call_count < 2:
            time.sleep(0.05)
        self.call("POST", f"/api/jobs/{job['id']}/stop", {})
        job = self.wait(job["id"], "review", "done")
        self.assertIn("Stopped", job["error"])
        self.assertTrue(list((config.DATA_DIR / "work" / job["id"]).glob("image-*.png")))

    def test_rejects_bad_requests(self):
        self.assertEqual(self.call("GET", "/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(
            self.call("POST", "/api/jobs", {}, headers={"X-Reels-Token": "no"})[0], 403)
        self.assertEqual(self.call("POST", "/api/jobs", {"concept": "x"})[0], 400)
        self.assertEqual(self.call("GET", "/media/../../app.py")[0], 404)
        job = self.draft()
        self.assertEqual(
            self.call("POST", f"/api/jobs/{job['id']}/build", {"script": {}})[0], 400)

    def test_ideas_are_made_once_a_day(self):
        self.fakes["generate_json"].return_value = {
            "ideas": [{"concept": "A", "domain": "B", "hook": "C"}]}
        for _ in range(50):
            data = self.call("GET", "/api/ideas")[1]
            if data["ideas"]:
                break
            time.sleep(0.1)
        self.call("GET", "/api/ideas")
        self.assertEqual(data["ideas"][0]["concept"], "A")
        self.assertEqual(self.fakes["generate_json"].call_count, 1)

    def test_captions_keep_every_word_and_stay_in_order(self):
        text = "एक पासवर्ड चोरी हो सकता है। Passkeys can't be phished, because nothing is typed."
        chunks = render.caption_chunks(text)
        self.assertEqual(" ".join(chunks), text)
        times = render.chunk_times(chunks, {"sounds": [i / 10 for i in range(1, 61)],
                                            "speech": 6.0})
        self.assertEqual(times[0][0], 0)
        self.assertAlmostEqual(times[-1][1], 6.0)
        self.assertTrue(all(a <= b for a, b in times))

    def test_hinglish_needs_voice_text(self):
        script = fake_script("hinglish")
        writer.clean_script(script, "hinglish", "mix")
        del script["scenes"][0]["spoken"]
        with self.assertRaises(ValueError):
            writer.clean_script(script, "hinglish", "mix")


class VideoLengthTest(unittest.TestCase):
    def test_steps_down_and_remembers(self):
        tried = []

        def run(args, prompt, out, log_name):
            self.assertEqual(args[args.index("-W") + 1], config.VIDEO_SIZE[0])
            tried.append(args[args.index("--video-frames") + 1])
            if len(tried) == 1:
                raise engines.EngineError("no memory")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(config, "DATA_DIR", Path(tmp)), \
                mock.patch.object(engines, "model", lambda name: name), \
                mock.patch.object(engines, "_run_sd", run):
            engines.video("p", Path("a.png"), 1, Path("b.avi"))
            engines.video("p", Path("a.png"), 1, Path("c.avi"))
        self.assertEqual(tried, [81, 61, 61])


class DownloadTest(unittest.TestCase):
    def test_resumes_and_checks(self):
        data = os.urandom(3_000_000)
        ranges = []

        class Files(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                start = int(self.headers["Range"].split("=")[1].split("-")[0])
                ranges.append(start)
                self.send_response(206)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                # The first connection breaks part of the way through.
                self.wfile.write(data[start:start + 2_000_000] if start == 0 else data[start:])
                self.close_connection = True

        server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        item = {"name": "x", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "url": f"http://127.0.0.1:{server.server_port}/x"}
        try:
            with tempfile.TemporaryDirectory() as tmp, mock.patch("time.sleep"):
                part = Path(tmp) / "x.part"
                setup.download(item, part)
                self.assertEqual(part.read_bytes(), data)
                self.assertGreater(ranges[1], 0)
                part.unlink()
                with self.assertRaises(setup.SetupError):
                    setup.download({**item, "sha256": "0" * 64}, part)
                self.assertFalse(part.exists())
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    sys.exit(unittest.main())
