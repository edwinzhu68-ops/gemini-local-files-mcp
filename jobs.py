"""One serial queue per Gemini conversation, shared by all MCP clients."""

from contextlib import contextmanager
from pathlib import Path
import json
import os
import msvcrt
import re
import secrets
import subprocess
import sys
import time
import psutil

BASE = Path(__file__).resolve().parent
DIR = BASE / ".runtime"
DIR.mkdir(exist_ok=True)


def file(kind, token):
    if not re.fullmatch(r"[a-f0-9]{24}", token):
        raise ValueError("Invalid ID")
    return DIR / f"{kind}-{token}.json"


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    # Windows readers can briefly hold the destination without delete sharing.
    for attempt in range(10):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.025)


def get(path):
    return json.loads(path.read_text(encoding="utf8"))


def result(job_id, wait_seconds=0):
    end = time.monotonic() + min(max(wait_seconds, 0), 50)
    path = file("job", job_id)
    while True:
        info = get(path)
        if info["state"] in ("finished", "error", "uncertain"):
            return info
        if info.get("pid") and not psutil.pid_exists(info["pid"]):
            final = get(path)
            if final["state"] in ("finished", "error", "uncertain"):
                return final
            return dict(
                final, state="uncertain", message="Worker closed. Check Gemini before resending."
            )
        if time.monotonic() >= end:
            return info
        time.sleep(0.5)


def start(
    client, prompt, chat_id="", model="carbon", effort="current", wait_seconds=35, transport="auto"
):
    if not prompt.strip() or len(prompt) > 24000 or "\x00" in prompt:
        raise ValueError("Message must contain 1–24000 text characters.")
    if chat_id:
        get(file("chat", chat_id))
    if transport not in ("auto", "chrome"):
        raise ValueError("Unknown transport")
    if model not in ("current", "auto", "hydrogen", "neon", "carbon"):
        raise ValueError("Unknown model")
    if effort not in ("current", "low", "medium", "high"):
        raise ValueError("Unknown effort")
    job = secrets.token_hex(12)
    path = file("job", job)
    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), job],
        cwd=BASE,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    save(path, dict(job_id=job, state="queued", client=client, chat_id=chat_id, pid=proc.pid))
    with proc.stdin:
        proc.stdin.write(
            json.dumps([prompt, model, effort, transport], ensure_ascii=False).encode()
        )
    return result(job, wait_seconds)


@contextmanager
def exclusive(name):
    deadline = time.monotonic() + 300
    with (DIR / (name + ".lock")).open("a+b") as guard:
        guard.seek(0)
        while True:
            try:
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise RuntimeError("会话正忙，排队已超时，未发送。")
                time.sleep(0.5)
        yield


HOME = "https://gemini.google.com/app"


def connected():
    try:
        live = DIR / "connected.json"
        return time.time() - live.stat().st_mtime < 8 and psutil.pid_exists(get(live)["pid"])
    except (OSError, ValueError, KeyError):
        return False


def valid_url(url):
    return bool(re.fullmatch(r"https://gemini\.google\.com/app/[a-f0-9]{8,64}", url))


def declined(reply):
    return any(
        fragment in reply
        for fragment in (
            "我只是一个语言模型",
            "我只是一个文本 AI",
            "请恕我爱莫能助",
            "I seem to be encountering an error",
            "I'm having a hard time fulfilling",
            "我只是一个 AI",
            "我无法提供这方面的帮助",
            "我是一个文本 AI",
            "我是一个语言模型",
            "我只是一个文本模型",
            "超出了我的能力范围",
        )
    )


def work(job):
    path = file("job", job)
    request = file("request", job)
    response = file("response", job)
    prompt, model, effort, transport = json.loads(sys.stdin.buffer.read().decode())
    state = get(path)
    chat_id = state["chat_id"] or secrets.token_hex(12)
    chatpath = file("chat", chat_id)
    pending = False

    def update(**fields):
        state.update(fields)
        save(path, state)

    try:
        with exclusive("web-" + chat_id):
            update(state="opening", transport="chrome")
            if transport not in ("chrome", "auto"):
                raise ValueError("请使用 Chrome 网页版")
            if not connected() and (DIR / "connected.json").exists():
                reconnect_deadline = time.monotonic() + 18
                while not connected() and time.monotonic() < reconnect_deadline:
                    time.sleep(.5)
            if not connected():
                raise RuntimeError("请打开 Chrome，加载 Gemini Chat MCP 扩展并点击扩展图标连接。")
            url = HOME
            if state["chat_id"]:
                url = get(chatpath)["url"]
                if not valid_url(url):
                    raise ValueError("会话地址无效")
            marker = f"[{state['client']}-{job[:10]}]"
            save(
                request,
                dict(
                    job_id=job,
                    marker=marker,
                    prompt=prompt,
                    url=url,
                    model=model,
                    effort=effort,
                    expires=time.time() + 15,
                ),
            )
            pending = True
            # Allow for the extension's launch queue, page setup and generation.
            deadline = time.monotonic() + 915
            while time.monotonic() < deadline:
                if response.exists():
                    info = get(response)
                    stage = info["state"]
                    if stage in ("error", "uncertain"):
                        update(state=stage, message=info["message"])
                        return
                    if stage != state["state"]:
                        fields = {k: info[k] for k in ("model", "effort", "levels")}
                        fields.update(window_id=info.get("windowId"), tab_id=info.get("tabId"))
                        if stage in ("waiting", "finished"):
                            link = info["url"]
                            if not valid_url(link) or (url != HOME and url != link):
                                raise ValueError("返回会话地址不符")
                            url = link
                            save(chatpath, dict(url=link, transport="chrome"))
                            fields.update(chat_id=chat_id, url=link)
                        if stage == "finished":
                            fields.update(
                                answer=info["answer"], possible_refusal=declined(info["answer"])
                            )
                        update(state=stage, **fields)
                        if stage == "finished":
                            return
                if not connected():
                    raise RuntimeError("Chrome 扩展连接已断开，请核对原标签页。")
                time.sleep(0.5)
            raise RuntimeError("等待超时，请核对 Gemini 对话。")
    except Exception as exc:
        if pending:
            try:
                request.unlink()
                pending = False
            except FileNotFoundError:
                pass
        update(state="uncertain" if pending else "error", message=str(exc))
    finally:
        response.unlink(missing_ok=True)


if __name__ == "__main__":
    work(sys.argv[1])
