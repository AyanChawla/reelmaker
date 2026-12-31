"""Downloads and checks everything the app needs. Safe to run again: it resumes.

Every file is pinned to one version and checked against its SHA-256 fingerprint."""
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from reelmaker import config

HERE = config.ROOT
GB = 1e9


class SetupError(Exception):
    pass


def say(text=""):
    print(text, flush=True)


def nvidia_card():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version",
                            "--format=csv,noheader"], capture_output=True, text=True,
                           timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else None


def wanted(kind):
    items = json.loads((HERE / "downloads.json").read_text(encoding="utf-8"))
    return [i for i in items if kind in i["for"]]


def installed(item):
    if item["dest"] == "models":
        path = config.MODELS_DIR / item["name"]
        return path.is_file() and path.stat().st_size == item["size"]
    return (config.TOOLS_DIR / item["dest"] / f".{item['sha256'][:16]}").is_file()


def download(item, part: Path):
    """Fetches one file, carrying on from where an earlier attempt stopped."""
    failures = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have > item["size"]:
            part.unlink()
            have = 0
        if have == item["size"]:
            break
        req = urllib.request.Request(item["url"], headers={
            "User-Agent": "ReelsCreator/1.0", "Range": f"bytes={have}-"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:
                    have = 0  # the server ignored the resume request
                with part.open("ab" if have else "wb") as f:
                    shown = 0.0
                    while block := r.read(1 << 20):
                        f.write(block)
                        have += len(block)
                        if time.monotonic() - shown > 1:
                            shown = time.monotonic()
                            print(f"\r    {have / GB:.2f} of {item['size'] / GB:.2f} GB "
                                  f"({100 * have // item['size']}%)   ", end="", flush=True)
            print("\r" + " " * 50 + "\r", end="")
            failures = 0 if have else failures + 1
        except (OSError, urllib.error.URLError) as e:
            failures += 1
            if failures >= 8:
                raise SetupError(f"Couldn't download {item['name']}: {e}\nCheck your internet "
                                 "connection and start the app again. It will carry on from "
                                 "here.") from e
            print(f"\r    Connection problem, trying again in {5 * failures} seconds")
            time.sleep(5 * failures)
    digest = hashlib.sha256()
    with part.open("rb") as f:
        while block := f.read(1 << 22):
            digest.update(block)
    if digest.hexdigest() != item["sha256"]:
        part.unlink()
        raise SetupError(f"{item['name']} was damaged during download. Start the app again "
                         "to download it once more.")


def unpack(archive: Path, folder: Path):
    root = folder.resolve()
    if archive.name.endswith(".tar.gz"):
        with tarfile.open(archive) as t:
            t.extractall(folder, filter="data")
        return
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not (folder / name).resolve().is_relative_to(root):
                raise SetupError(f"{archive.name} contains an unsafe path.")
        z.extractall(folder)
    if not config.WINDOWS:
        for f in folder.rglob("sd-cli"):
            f.chmod(0o755)


def install(kind):
    items = [i for i in wanted(kind) if not installed(i)]
    if not items:
        return False
    size = sum(i["size"] for i in items)
    parts = sum(p.stat().st_size for p in HERE.glob("downloads/*.part"))
    room = size - parts + 2.5 * sum(i["size"] for i in items if i["dest"] != "models")
    free = shutil.disk_usage(HERE).free
    if free < room + 5 * GB:
        raise SetupError(f"This needs about {(room + 5 * GB) / GB:.0f} GB of free space, and "
                         f"this drive has {free / GB:.0f} GB. Free some space, or move this "
                         "folder to another drive.")
    say(f"Downloading {size / GB:.1f} GB in {len(items)} files. This happens once. You can "
        "close this\nwindow at any time and start again later; it carries on where it stopped.\n")
    (HERE / "downloads").mkdir(exist_ok=True)
    for n, item in enumerate(items, 1):
        say(f"[{n} of {len(items)}] {item['what']} ({item['size'] / GB:.2f} GB)")
        part = HERE / "downloads" / f"{item['name']}.part"
        download(item, part)
        if item["dest"] == "models":
            config.MODELS_DIR.mkdir(exist_ok=True)
            part.replace(config.MODELS_DIR / item["name"])
            continue
        archive = part.with_suffix("")
        part.replace(archive)
        folder = config.TOOLS_DIR / item["dest"]
        folder.mkdir(parents=True, exist_ok=True)
        unpack(archive, folder)
        (folder / f".{item['sha256'][:16]}").touch()
        archive.unlink()
    shutil.rmtree(HERE / "downloads", ignore_errors=True)
    return True


def check_engines(card):
    from reelmaker import engines
    for name in ("sd-cli", "llama-server"):
        exe = engines.tool(name)
        try:
            r = subprocess.run([exe, "--list-devices"], capture_output=True, text=True,
                               errors="replace", timeout=120, cwd=Path(exe).parent)
        except (OSError, subprocess.SubprocessError) as e:
            raise SetupError(f"{name} couldn't run on this computer: {e}") from e
        if r.returncode:
            raise SetupError(
                f"{name} couldn't start (code {r.returncode}). This is usually a missing "
                "Microsoft component.\nInstall it from "
                "https://aka.ms/vs/17/release/vc_redist.x64.exe and start the app again.")
        if card and "cuda" not in (r.stdout + r.stderr).lower():
            raise SetupError(
                f"{name} can't use your graphics card ({card}).\nUpdate the NVIDIA driver "
                "from https://www.nvidia.com/drivers, restart the laptop and start the app "
                "again.")


def main():
    if config.WINDOWS:
        if not str(HERE).isascii() or "onedrive" in str(HERE).lower():
            raise SetupError("Move this folder somewhere simple such as C:\\ReelsCreator and "
                             "start it from there.\nThe models are about 30 GB, so they "
                             "shouldn't be in OneDrive, and the engines need a\nfolder name "
                             "with only plain English letters.")
        card = nvidia_card()
        kind = "windows-nvidia" if card else "windows-cpu"
    else:
        card, kind = None, "linux"
    if card:
        say(f"Graphics card: {card}")
    elif config.WINDOWS:
        say("No NVIDIA graphics card was found, so everything will run on the processor.\n"
            "That works but is very slow. If this laptop has an NVIDIA card, install its "
            "driver from\nhttps://www.nvidia.com/drivers first.")
    marker = config.DATA_DIR / "engines-checked"
    if install(kind) or not marker.exists():
        check_engines(card)
        config.DATA_DIR.mkdir(exist_ok=True)
        marker.touch()
        say("Setup is complete.\n")


if __name__ == "__main__":
    try:
        main()
    except SetupError as e:
        say(f"\n{e}")
        sys.exit(1)
    except KeyboardInterrupt:
        say("\nStopped. Start the app again to carry on.")
        sys.exit(1)
