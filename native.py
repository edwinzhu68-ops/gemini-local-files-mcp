"""Chrome native messaging. One signed-in Chrome profile per installation."""

import hashlib
import json
import msvcrt
import os
import re
import struct
import sys
import threading
import time
import winreg
from pathlib import Path

from jobs import BASE, DIR, declined, get, save

NAME = "org.geminichat.bridge"
KEY = r"Software\Google\Chrome\NativeMessagingHosts" + "\\" + NAME
ORIGIN = "chrome-extension://fbhkfgjeebkegidcaehnmpnidgnndiol/"
MANIFEST = DIR / "host.json"
LIVE = DIR / "connected.json"
OUTPUT_LOCK = threading.Lock()


def register(remove=False):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            existing = winreg.QueryValueEx(key, "")[0]
        if Path(existing) != MANIFEST:
            raise SystemExit("Another installation is registered. Unregister it there first.")
    except FileNotFoundError:
        if remove:
            return
    if remove:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        return
    save(
        MANIFEST,
        dict(
            name=NAME,
            description="Gemini Chat MCP",
            type="stdio",
            path=str(BASE / "host.cmd"),
            allowed_origins=[ORIGIN],
        ),
    )
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(MANIFEST))


def read_messages(active):
    try:
        stream = sys.stdin.buffer
        while header := stream.read(4):
            (size,) = struct.unpack("<I", header)
            if not 0 < size <= 4000000:
                break
            msg = json.loads(stream.read(size))
            token = msg["job_id"]
            if token not in active:
                continue
            save(DIR / f"response-{token}.json", msg)
            if msg["state"] == "finished":
                # Only a durable reply can retire its originating tab.
                post({"action": "stored", "job_id": token,
                      "close": not declined(msg.get("answer", ""))})
            if msg["state"] in ("finished", "error", "uncertain"):
                active.discard(token)
    finally:
        os._exit(0)


def extension_version():
    folder = BASE / "extension"
    try:
        manifest = (folder / "manifest.json").read_bytes()
        json.loads(manifest)
        files = [manifest, (folder / "worker.js").read_bytes(), (folder / "page.js").read_bytes()]
        if all(data.strip() for data in files):
            return hashlib.sha256(b"\0".join(files)).hexdigest()
    except (OSError, ValueError):
        pass
    return None


def post(data):
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    with OUTPUT_LOCK:
        sys.stdout.buffer.write(struct.pack("<I", len(payload)) + payload)
        sys.stdout.buffer.flush()


def serve():
    for stream in (sys.stdin, sys.stdout):
        msvcrt.setmode(stream.fileno(), os.O_BINARY)
    with (DIR / "host.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        active = set()
        threading.Thread(target=read_messages, args=(active,), daemon=True).start()
        loaded = previous = extension_version()
        save(LIVE, {"pid": os.getpid(), "extension": loaded})
        next_check = time.monotonic() + 5
        while True:
            os.utime(LIVE)
            for path in DIR.glob("request-*.json"):
                if not re.fullmatch(r"request-[0-9a-f]{24}", path.stem):
                    continue
                try:
                    data = get(path)
                    if time.time() >= data["expires"]:
                        path.unlink(missing_ok=True)
                        save(DIR / f"response-{path.stem[8:]}.json",
                             {"state": "error", "message": "扩展未及时接收请求，未发送。"})
                        continue
                    path.rename(path.with_suffix(".claimed"))
                except FileNotFoundError:
                    continue
                path.with_suffix(".claimed").unlink()
                active.add(data["job_id"])
                post(data)
            if time.monotonic() >= next_check:
                # Wait for a stable local update and an empty job queue.
                current = extension_version()
                if current and current == previous and current != loaded and not active:
                    save(LIVE, {"pid": os.getpid(), "reloading": True})
                    post({"action": "reload"})
                    # The reader thread is blocked on Chrome's stdin. The message is
                    # already flushed. Do not finalize a buffered stream in use.
                    os._exit(0)
                previous = current
                next_check = time.monotonic() + 5
            time.sleep(0.6)


if __name__ == "__main__":
    if sys.argv[1:2] in (["install"], ["remove"]):
        register(sys.argv[1] == "remove")
    elif sys.argv[1:2] == [ORIGIN]:
        serve()
