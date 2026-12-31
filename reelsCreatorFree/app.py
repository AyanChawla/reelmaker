"""Reels Creator web app. Started by "Start Reels Creator.bat"."""
import json
import logging
import re
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from urllib.parse import urlsplit

from reelmaker import config
from reelmaker.jobs import Busy, Jobs

log = logging.getLogger("reels")
STATIC = {"/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}
MEDIA = {"reel.mp4": "video/mp4", "cover.jpg": "image/jpeg"}
MAX_BODY = 200_000


class Handler(BaseHTTPRequestHandler):
    # TODO(security): there is no sign-in, because the server only listens on
    # 127.0.0.1. Add authentication and rate limits before exposing it any wider.
    protocol_version = "HTTP/1.1"
    server_version = "Reels"
    sys_version = ""
    jobs: Jobs
    token: str

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    # ----- replies -----

    def _headers(self, status, ctype, length, extra=()):
        self.send_response(status)
        for k, v in (
            ("Content-Type", ctype), ("Content-Length", str(length)),
            ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "SAMEORIGIN"),
            ("Referrer-Policy", "no-referrer"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
            ("Content-Security-Policy",
             "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
             "media-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; "
             "frame-ancestors 'self'"),
            *extra,
        ):
            self.send_header(k, v)
        self.end_headers()

    def _bytes(self, body, ctype, status=200):
        self._headers(status, ctype, len(body), [("Cache-Control", "no-store")])
        self.wfile.write(body)

    def _json(self, data, status=200):
        self._bytes(json.dumps(data).encode(), "application/json", status)

    def _error(self, status, message):
        self.close_connection = True
        self._json({"error": message}, status)

    def _host_ok(self):
        # Stops other websites reaching this server through DNS rebinding.
        host = self.headers.get("Host", "")
        return re.fullmatch(r"(localhost|127\.0\.0\.1)(:\d{1,5})?", host) is not None

    # ----- routes -----

    def do_GET(self):
        if not self._host_ok():
            return self._error(403, "Open this app at http://localhost.")
        path = urlsplit(self.path).path
        if path == "/":
            page = (config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
            return self._bytes(page.replace("__TOKEN__", self.token).encode(),
                               "text/html; charset=utf-8")
        if path in STATIC:
            name, ctype = STATIC[path]
            return self._bytes((config.STATIC_DIR / name).read_bytes(), ctype)
        if path == "/api/ideas":
            return self._json(self.jobs.ideas())
        if path == "/api/jobs":
            return self._json(self.jobs.all())
        if m := re.fullmatch(r"/api/jobs/([0-9a-f]{12})", path):
            job = self.jobs.get(m[1])
            return self._json(job) if job else self._error(404, "Reel not found.")
        if m := re.fullmatch(r"/media/([0-9a-f]{12})/(reel\.mp4|cover\.jpg)", path):
            return self._media(m[1], m[2])
        return self._error(404, "Not found.")

    def _media(self, job_id, name):
        job = self.jobs.get(job_id)
        if not job or not job["folder"]:
            return self._error(404, "Reel not found.")
        root = config.OUTPUT_DIR.resolve()
        path = (root / job["folder"] / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return self._error(404, "This reel's file has been moved or deleted.")
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        if m := re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "")):
            if m[1]:
                start = int(m[1])
                end = min(int(m[2]), size - 1) if m[2] else size - 1
            elif m[2]:
                start = max(0, size - int(m[2]))
            if start > end:
                return self._headers(416, "text/plain", 0,
                                     [("Content-Range", f"bytes */{size}")])
            status = 206
        extra = [("Accept-Ranges", "bytes"), ("Cache-Control", "private, max-age=60")]
        if status == 206:
            extra.append(("Content-Range", f"bytes {start}-{end}/{size}"))
        self._headers(status, MEDIA[name], end - start + 1, extra)
        left = end - start + 1
        try:
            with path.open("rb") as f:
                f.seek(start)
                while left > 0 and (block := f.read(min(left, 1 << 18))):
                    self.wfile.write(block)
                    left -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the player stopped or seeked

    def do_POST(self):
        if not self._host_ok():
            return self._error(403, "Open this app at http://localhost.")
        if not secrets.compare_digest(
                self.headers.get("X-Reels-Token", "").encode(), self.token.encode()):
            return self._error(403, "This page is out of date. Reload it.")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._error(411, "Missing length.")
        if not 0 <= length <= MAX_BODY:
            return self._error(413, "That request is too large.")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("Expected an object.")
        except ValueError:
            return self._error(400, "That request could not be read.")
        path = urlsplit(self.path).path
        try:
            if path == "/api/ideas/refresh":
                return self._json(self.jobs.ideas(refresh=True))
            if path == "/api/jobs":
                return self._create(body)
            if m := re.fullmatch(r"/api/jobs/([0-9a-f]{12})/stop", path):
                if not self.jobs.get(m[1]):
                    return self._error(404, "Reel not found.")
                return self._json(self.jobs.stop(m[1]))
            if m := re.fullmatch(r"/api/jobs/([0-9a-f]{12})/build", path):
                if not self.jobs.get(m[1]):
                    return self._error(404, "Reel not found.")
                return self._json(self.jobs.build(m[1], body.get("script")))
        except ValueError as e:
            return self._error(400, str(e))
        except Busy as e:
            return self._error(409, str(e))
        except Exception:
            log.exception("request failed: %s", path)
            return self._error(500, "Something went wrong. Details are in data/app.log.")
        return self._error(404, "Not found.")

    def _create(self, body):
        concept = body.get("concept")
        concept = " ".join(concept.split()) if isinstance(concept, str) else ""
        if not 3 <= len(concept) <= 1000:
            raise ValueError("Describe the concept in 3 to 1000 characters.")
        language, visuals = body.get("language"), body.get("visuals")
        if (language not in list(config.LANGUAGES)
                or visuals not in ("mix", "video", "images")):
            raise ValueError("Choose a language and visual style from the lists.")
        self._json(self.jobs.create(concept, language, visuals))


def make_server(port=config.PORT):
    handler = type("BoundHandler", (Handler,),
                   {"jobs": Jobs(), "token": secrets.token_urlsafe(32)})
    return ThreadingHTTPServer((config.HOST, port), handler)


def main():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[RotatingFileHandler(config.DATA_DIR / "app.log", maxBytes=2_000_000,
                                      backupCount=2, encoding="utf-8")])
    url = f"http://localhost:{config.PORT}"
    try:
        server = make_server()
    except OSError:
        print(f"Port {config.PORT} is already in use. Reels Creator may already be "
              f"running: open {url}")
        sys.exit(1)
    print(f"Reels Creator is running at {url}\n"
          "Keep this window open. Close it to stop the app.", flush=True)
    if "--no-browser" not in sys.argv:
        threading.Timer(1, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
