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
PROMPT_LIMIT = 32000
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
    for attempt in range(8):
        try:
            return json.loads(path.read_text(encoding="utf8"))
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.025)


def settled(info):
    # A read-only recheck exits normally when a card needs a human decision.
    return info["state"] in ("finished", "error", "uncertain") or (
        info["state"] == "approval_required" and info.get("monitoring") is False)


def result(job_id, wait_seconds=0):
    end = None if wait_seconds is None else time.monotonic() + max(wait_seconds, 0)
    path = file("job", job_id)
    while True:
        info = get(path)
        if settled(info):
            return classified(info)
        if info.get("pid") and not psutil.pid_exists(info["pid"]):
            final = get(path)
            if settled(final):
                return classified(final)
            return dict(
                final, state="uncertain", message="Worker closed. Check Gemini before resending."
            )
        if info["state"] in ("approval_required", "stalled"):
            return info
        if end is not None and time.monotonic() >= end:
            return info
        time.sleep(0.5)


def start(
    client, prompt, chat_id="", model="carbon", effort="current", wait_seconds=None, transport="auto",
    *, source_mode="auto", source_files=None
):
    if not prompt.strip() or len(prompt) > PROMPT_LIMIT or "\x00" in prompt:
        raise ValueError(f"Message must contain 1–{PROMPT_LIMIT} text characters.")
    if transport not in ("auto", "chrome", "headless"):
        raise ValueError("Unknown transport")
    if model not in ("current", "auto", "hydrogen", "neon", "carbon"):
        raise ValueError("Unknown model")
    if effort not in ("current", "low", "medium", "high"):
        raise ValueError("Unknown effort")
    account = account_for(chat_id, transport)
    if source_mode not in ("auto","reader","local"):
        raise ValueError("Invalid source mode")
    if source_mode=="local" or source_files is not None:
        import source_bundle
        match = re.match(r"^@ProjectReader 请只查项目 ([\w-]{1,40})，",prompt)
        if not match or match[1] not in source_bundle.allowed(account) or source_mode=="reader":
            raise ValueError("本机附件需要授权项目和 headless 账号，不能用于 reader 模式。")
        if source_files is not None and (not isinstance(source_files,list) or not 1<=len(source_files)<=source_bundle.MAX_FILES
                             or not all(isinstance(x,str) for x in source_files)):
            raise ValueError("请指定最多 32 个相对文件路径。")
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
    save(path, dict(job_id=job, state="queued", client=client, chat_id=chat_id, pid=proc.pid,
                    account=account,source_mode=source_mode))
    with proc.stdin:
        proc.stdin.write(
            json.dumps([prompt, model, effort, transport,source_files], ensure_ascii=False).encode()
        )
    return result(job, wait_seconds)


@contextmanager
def exclusive(name):
    with (DIR / (name + ".lock")).open("a+b") as guard:
        guard.seek(0)
        while True:
            try:
                msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except PermissionError:
                time.sleep(0.5)
        yield


HOME = "https://gemini.google.com/app"


def reader_grant(account, project):
    """Local opt-in only. Never send roots, credentials or the tunnel URL to the page."""
    try:
        policy = get(DIR / "reader-consent.json")
        if not (account in policy["accounts"] if account else policy.get("extension") is True):
            return None
        if not project or project not in policy["projects"]:
            return None
        pointer = DIR / "reader-path.txt"
        folder = Path(pointer.read_text(encoding="utf8").strip()) if pointer.exists() else BASE / "reader"
        cfg = get(folder / "local.json")[project]
        return dict(project=project, folders=cfg.get("folders", {}), files=cfg.get("files", []),
                    preferAlways=bool(account) and policy.get("prefer_always") is True,
                    git=cfg.get("git_access", True) and not cfg.get("worktree_repo"))
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        return None


def account_for(chat_id, transport):
    import accounts
    if chat_id:
        previous = get(file("chat", chat_id))
        if previous.get("transport") == "headless":
            name = previous["account"]
            accounts.profile(name)
            return name
        return ""
    if transport == "chrome":
        return ""
    name = accounts.selected()
    return name or ("default" if transport == "headless" else "")


def connected():
    try:
        live = DIR / "connected.json"
        state = get(live)
        return (not state.get("reloading") and time.time() - live.stat().st_mtime < 8
                and psutil.pid_exists(state["pid"]))
    except (OSError, ValueError, KeyError):
        return False


def valid_url(url):
    return bool(re.fullmatch(r"https://gemini\.google\.com/app/[a-f0-9]{8,64}", url))


READER_MISSING = "Gemini 报告无法使用读文件工具，本轮不能当作已读源码的复审。"
READER_OFFLINE = "Gemini 报告读文件服务连接失败。请先检查 ProjectReader 和 HTTPS 隧道，本轮不可用。"


def classified(info):
    """Reclassify historical receipts in memory, without rewriting the original evidence."""
    reply = info.get("answer", "")
    if info["state"] == "error" and "Gemini 正在请求 ProjectReader 授权" in info.get("message", ""):
        return dict(info, state="approval_required", monitoring=False)
    if info["state"] != "finished" or not reply:
        return info
    if re.search(r'Let Gemini use .{1,150} from ProjectReader', reply, re.I) and re.search(
            r'(拒绝|Deny|Reject|Decline)\s+(允许|Allow)( once)?\s*$', reply, re.I):
        row = dict(info, state="approval_required", monitoring=False,
                   message="旧任务只取到了授权卡片，原页面已停止收答。请本人核对原会话，不要重发。")
        row.pop("answer", None)
        row.pop("possible_refusal", None)
        return row
    row = dict(info, **answer_fields(reply))
    if row.get("reader_warning") == READER_MISSING and any(
            item.get("allowed") for item in row.get("reader_decisions", [])):
        row["reader_warning"] = "网页已记录允许 ProjectReader 请求，但回答报告无法读取。未证实文件内容已返回，不能当作已完成复审。"
    return row


def reader_warning(reply):
    if re.search(r"HTTP(?:/\d(?:\.\d)?)?\s*[:：]?\s*502\b|502 Bad Gateway", reply, re.I):
        return READER_OFFLINE
    if re.search(r"DEADLINE_EXCEEDED|(?:读取|调用|请求|搜索|检索|MCP 工具).{0,48}超时.{0,32}(?:无|未)返回", reply, re.I):
        return "Gemini 报告工具调用超时，请核对本轮实际读到的文件。"
    if re.search(r"(?:HTTP(?:/\d(?:\.\d)?)?\s*[:：]?\s*530\b|530 Unknown Status|"
                 r"Cloudflare Tunnel.{0,16}源站不可达)", reply, re.I):
        return READER_OFFLINE
    if re.search(
        r"(?:未挂载|未接入|未连接|没有挂载|无法调用|未提供|没有可用的?|未启用|未加载|缺少).{0,32}"
        r"(?:ProjectReader|本地文件|read_file|读取工具|读取.{0,16}文件的工具)|工具调用配额为\s*0"
        r"|(?:未能|未)(?:实际)?读取到(?:任何)?文件内容|(?:无法|未能)实际读取.{0,12}(?:本地|仓库|项目)文件"
        r"|ProjectReader.{0,36}(?:不可用|未挂载|无法调用|未启用|未加载)"
        r"|实际读过的文件清单[：:\s]*无|无\s*read_file\s*接口", reply, re.I
    ):
        return READER_MISSING
    if re.search(r"(?:实际(?:成功)?读取(?:的)?文件数(?:为|[：:])\s*0(?!\d)|"
                 r"(?:实际读到|实际读取|已读)(?:的)?(?:文件|结果)[：:]\s*无|未(?:成功)?读取到任何文件)", reply):
        return "Gemini 报告未读取到文件，本轮不能作为复审结果。"
    if re.search(r"(?:远端服务|服务端|HTTP).{0,18}503|工具调用次数(?:已?达(?:到)?(?:了)?|已超出)?上限|未能继续读取", reply, re.I):
        return "Gemini 报告读取受限，请核对实际读过的文件和未覆盖范围。"
    return ""


def answer_fields(reply):
    reply = re.sub(r"https://[a-z0-9-]+\.trycloudflare\.com(?:/[^\s'\")\]）】。，]*)?",
                   "[已隐藏临时隧道地址]", reply, flags=re.I)
    warning = reader_warning(reply)
    fields = dict(answer=reply, possible_refusal=declined(reply))
    if warning:
        fields["reader_warning"] = warning
    if warning or fields["possible_refusal"]:
        fields["review_blocked"] = True
    return fields


def declined(reply):
    if re.fullmatch(r"\s*身为一个语言模型[，, ]+我(?:没办法|无法|不能)提供这方面的帮助[。！!\s]*", reply):
        return True
    if re.fullmatch(r"\s*我只会生成文本[，, ]+你提出的问题超出了我的程序逻辑范畴[。！!\s]*", reply):
        return True
    if re.fullmatch(r"\s*(?:抱歉[，,。 ]*)?(?:由于|受)程序代码的局限[，, ]*我(?:没法|无法|不能)(?:办到|做到)[。！!\s]*", reply):
        return True
    if reader_warning(reply) == READER_MISSING:
        return True
    return any(
        fragment in reply
        for fragment in (
            "我只是一个语言模型",
            "未挂载本地文件系统读取工具",
            "未挂载 @ProjectReader",
            "未接入 @ProjectReader",
            "工具调用配额为 0",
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


def needs_reader_followup(row):
    if row["state"] != "finished" or not row.get("reader_selected") or not row.get("review_blocked"):
        return False
    answer = row.get("answer", "")
    return (reader_warning(answer) == READER_MISSING
            and not re.search(r"HTTP\s*429|请求过于频繁|人机验证|too many requests", answer, re.I))


def work(job):
    path = file("job", job)
    args = json.loads(sys.stdin.buffer.read().decode())
    files = args.pop() if len(args)==5 else None
    initial = get(path)
    chat_id = initial["chat_id"] or secrets.token_hex(12)
    match = re.match(r"^@ProjectReader 请只查项目 ([\w-]{1,40})，", args[0])
    with exclusive("web-" + chat_id):
        if not match:
            return run_turn(job, chat_id, args)

        import source_bundle
        project = match[1]
        mode = initial.get("source_mode","auto")
        body = args[0].partition("。任务：")[2] or args[0][match.end():]
        specs = files if files is not None else source_bundle.infer(body)
        enabled = project in source_bundle.allowed(initial.get("account")) and mode!="reader"

        def local_turn(target, **extra):
            prompt = source_bundle.local_prompt(body)
            if not enabled or not specs or len(prompt)>PROMPT_LIMIT:
                save(path,dict(initial,**extra,state="error",message="未授权附件、没有可识别路径或题目超长，未发送。"))
                return
            save(path,dict(initial,**extra,state="opening",phase="local_attachment",
                           source_used="local",reader_followup_enabled=False))
            return run_turn(job,target,[prompt,args[1],args[2],"headless"],
                            attachment=dict(project=project,specs=specs,explicit=bool(files)))

        if mode=="local":
            return local_turn(chat_id)

        # Never expose a transient finished state to concurrent gemini_result readers.
        # The same conversation lock covers both turns, including older MCP clients.
        first = secrets.token_hex(12)
        first_path = file("job", first)
        save(first_path, dict(initial, job_id=first, parent_job_id=job))
        last = None

        def publish(row):
            nonlocal last
            snapshot = dict(row, job_id=job, turn_id=first, reader_followup_enabled=True)
            snapshot.pop("parent_job_id", None)
            if snapshot != last:
                save(path, snapshot)
                last = snapshot

        publish(get(first_path))
        run_turn(first, chat_id, args, publish)
        row = get(first_path)
        # Only a definite reader failure can start a second, tool-free turn.
        # Never take file names from model output or retry an uncertain send.
        failed = (row["state"]=="finished" and row.get("reader_selected") and row.get("review_blocked")
                  and not re.search(r"HTTP\s*429|请求过于频繁|人机验证|too many requests",row.get("answer",""),re.I))
        missing = row["state"]=="error" and any(s in row.get("message","") for s in
                   ("没有找到唯一的 ProjectReader","未能确认 ProjectReader 工具标签","未打开工具菜单"))
        if enabled and specs and (failed or missing):
            target = chat_id if initial.get("chat_id") else secrets.token_hex(12)
            return local_turn(target,first_job_id=first,attachment_fallback=True,
                              first_chat_id=row.get("chat_id",""))
        if not needs_reader_followup(row):
            publish(row)
            if settled(row):
                first_path.unlink(missing_ok=True)
            return

        project = match[1]
        _, model, effort, _ = args
        followup = (f"@ProjectReader 请只查项目 {project}，上一轮你报告无法读取文件。"
                    "请现在再调用一次 ProjectReader 读取上一题指定的文件，按上一题原有要求回答。"
                    "开头列出实际读到的文件路径、行号范围和每段第一行原文。缺关键证据的推断只列为待核实，不定级。读不到的部分在结尾列出。")
        save(path, dict(initial, state="waiting", phase="reader_followup", chat_id=chat_id,
                        url=row["url"], transport=row["transport"], reader_followup_enabled=True,
                        first_job_id=first, reader_followup_count=1))
        run_turn(job, chat_id, [followup, model, effort, row["transport"]])


def run_turn(job, chat_id, args, progress=None, attachment=None):
    path = file("job", job)
    request = file("request", job)
    response = file("response", job)
    prompt, model, effort, transport = args
    state = get(path)
    chatpath = file("chat", chat_id)
    pending = False

    def update(**fields):
        state.update(fields)
        save(path, state)
        if progress and not settled(state):
            progress(state)

    try:
        name = state.get("account")
        if name is None:
            name = account_for(state["chat_id"], transport)
        match = re.match(r"^@ProjectReader 请只查项目 ([\w-]{1,40})，", prompt)
        grant = reader_grant(name, match[1]) if match else None
        if name:
            import headless
            url = get(chatpath)["url"] if state["chat_id"] else HOME
            if state["chat_id"] and not valid_url(url):
                raise ValueError("会话地址无效")
            update(state="opening", transport="headless", account=name)
            headless.submit(name, job, chat_id, dict(
                marker=f"[{state['client']}-{job[:10]}]", prompt=prompt,
                url=url, model=model, effort=effort, readerGrant=grant,
                **({"attachment":attachment} if attachment else {})), progress=progress)
            return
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
        host_pid = get(DIR / "connected.json")["pid"]
        expires = time.time() + 15
        save(
            request,
            dict(
                job_id=job,
                marker=marker,
                prompt=prompt,
                url=url,
                model=model,
                effort=effort,
                expires=expires,
                readerGrant=grant,
            ),
        )
        pending = True
        while True:
            if response.exists():
                info = get(response)
                stage = info["state"]
                if stage in ("error", "uncertain"):
                    link = info.get("url")
                    if link and valid_url(link) and url in (HOME, link):
                        save(chatpath, dict(url=link, transport="chrome"))
                        state.update(chat_id=chat_id, url=link,
                                     window_id=info.get("windowId"), tab_id=info.get("tabId"))
                    update(state=stage, message=info["message"])
                    return
                if stage != state["state"] or (stage == "approval_required" and info.get("url") and not state.get("url")):
                    fields = {k: info[k] for k in ("model", "effort", "levels")}
                    fields.update({k: info[k] for k in ("reader_selected", "reader_decisions") if k in info})
                    fields.update(window_id=info.get("windowId"), tab_id=info.get("tabId"))
                    if stage == "approval_required":
                        fields.update(message=info["message"], monitoring=True)
                    else:
                        state.pop("message", None)
                        state.pop("monitoring", None)
                    if stage in ("waiting", "finished") or (stage == "approval_required" and info.get("url")):
                        link = info["url"]
                        if not valid_url(link) or (url != HOME and url != link):
                            raise ValueError("返回会话地址不符")
                        url = link
                        save(chatpath, dict(url=link, transport="chrome"))
                        fields.update(chat_id=chat_id, url=link)
                    if stage == "finished":
                        fields.update(answer_fields(info["answer"]))
                    update(state=stage, **fields)
                    if stage == "finished":
                        return
            if request.exists():
                # An idle reload may have started just before this request arrived.
                if time.time() > expires:
                    raise RuntimeError("扩展未接收请求。")
                if connected():
                    host_pid = get(DIR / "connected.json")["pid"]
            elif not connected() or get(DIR / "connected.json")["pid"] != host_pid:
                raise RuntimeError("Chrome 扩展连接已断开，请核对原标签页。")
            time.sleep(0.5)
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
