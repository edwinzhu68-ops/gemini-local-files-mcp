"""One Chrome context per local account. Only the login window is visible."""
import asyncio
import time
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, Error as BrowserError, TimeoutError as BrowserTimeout

import accounts
import jobs

ECO_AFTER = 30
ECO_PAUSE = 60
BLANK_CHECK_AFTER = 120


class Progress:
    """Report an unchanged page without cancelling an expensive model response."""
    def __init__(self):
        self.signature = None
        self.changed = 0

    def check(self, result, now):
        signature = (result.get("url"), result.get("phase"), result.get("answer_chars"),
                     result.get("activity"))
        if signature != self.signature:
            self.signature, self.changed = signature, now
            return None
        phase = result.get("phase")
        if phase == "approval_required":
            return None
        if now - self.changed >= (180 if not result.get("url") else 600):
            reason = "未取得会话网址" if not result.get("url") else "原会话没有可见进展"
            return f"{reason}，网页状态已连续 {int(now-self.changed)} 秒不变。后台继续收答，请用原 job_id 查询，不要重发。"
        return None


class GoogleVerification(RuntimeError):
    pass


def check_access(url, response=None):
    parts = urlsplit(url)
    if parts.hostname in ("google.com", "www.google.com") and parts.path.startswith("/sorry/"):
        raise GoogleVerification("Google 要求人机验证，未发送。请本人运行 login.cmd 在专用窗口完成验证，不要重复提交。")
    if response is not None and response.status == 429:
        raise RuntimeError("Google 暂时限制请求（HTTP 429），未发送。请暂停发题，等待限制解除。")


async def signed_in(page):
    response = await page.goto(jobs.HOME, wait_until="domcontentloaded")
    check_access(page.url, response)
    if urlsplit(page.url).hostname == "accounts.google.com":
        return False
    if urlsplit(page.url).hostname != "gemini.google.com":
        raise RuntimeError("无法确认 Gemini 网页地址。")
    flag = await page.wait_for_function("""() => {
        const visible = s => [...document.querySelectorAll(s)].some(e => e.getClientRects().length);
        if (visible('[aria-label*="Google Account"],[aria-label*="Google 账号"],[aria-label*="Google 帐号"],[aria-label*="Google 帳戶"],a[href*="accounts.google.com/SignOutOptions"]'))
            return 'in';
        if ([...document.querySelectorAll('a,button')].some(e => e.getClientRects().length &&
            /^(sign in|登录|登入)$/i.test(e.innerText.trim()))) return 'out';
    }""")
    return await flag.json_value() == "in"


async def launch(pw, name):
    return await pw.chromium.launch_persistent_context(
        str(accounts.profile(name)), channel="chrome", headless=True, locale="en-US",
        viewport={"width": 1440, "height": 960}, chromium_sandbox=True)


async def connect(pw, name, popup=True):
    for attempt in range(2):
        context = await launch(pw, name)
        try:
            if await signed_in(context.pages[0]):
                return context
        except GoogleVerification:
            if attempt or not popup:
                await context.close()
                raise
        except BaseException:
            await context.close()
            raise
        await context.close()
        if attempt or not popup:
            raise RuntimeError("尚未登录 Gemini。请运行 login.cmd 登录后关闭专用窗口。")
        await asyncio.to_thread(accounts.login, name)


async def check(name, popup):
    async with async_playwright() as pw:
        context = await connect(pw, name, popup)
        await context.close()


def activate(name):
    with jobs.exclusive("browser-" + name):
        try:
            asyncio.run(check(name, True))
        except BrowserError:
            raise RuntimeError("无法打开或识别 Gemini，请检查网络、验证提示和专用 Chrome 是否已关闭。") from None
        accounts.select(name)


def owner_alive(owner):
    import psutil
    try:
        saved = jobs.get(owner)
        return psutil.Process(saved["pid"]).create_time() == saved.get("created")
    except (FileNotFoundError, psutil.NoSuchProcess):
        return False


def submit(name, job, chat_id, payload, progress=None):
    import subprocess
    import sys
    import psutil

    accounts.profile(name)
    path = jobs.file("job", job)
    request = jobs.file("bg-" + name, job)
    jobs.save(request, dict(chat=chat_id, payload=payload))
    proc = None
    while True:
        state = jobs.get(path)
        if jobs.settled(state):
            return
        if progress:
            progress(state)
        if request.exists():
            with jobs.exclusive("start-" + name):
                owner = jobs.DIR / ("owner-" + name + ".json")
                if request.exists() and not owner_alive(owner):
                    if proc and proc.poll() not in (None, 0):
                        request.unlink(missing_ok=True)
                        raise RuntimeError("后台启动失败。请运行 setup.cmd 检查安装。")
                    proc = subprocess.Popen(
                        [sys.executable, "-X", "utf8", __file__, name], cwd=jobs.BASE,
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW)
                    jobs.save(owner, {"pid": proc.pid, "created": psutil.Process(proc.pid).create_time()})
        elif state.get("worker") and not psutil.pid_exists(state["worker"]):
            current = jobs.get(path)
            if not jobs.settled(current):
                jobs.save(path, dict(current, state="uncertain", message="后台 Chrome 已退出，请核对原对话。"))
            return
        time.sleep(.4)


def route(url):
    parts = urlsplit(url)
    return (parts.scheme, parts.netloc, parts.path.rstrip("/"))


async def verify_entry(page, expected):
    check_access(page.url)
    if route(page.url) == route(expected):
        return
    try:
        await page.wait_for_url(lambda url: route(url) == route(expected),
                                wait_until="domcontentloaded", timeout=12000)
    except BrowserTimeout:
        pass
    if route(page.url) == route(expected):
        return
    scheme, host, path = route(page.url)
    check_access(page.url)
    if host == "accounts.google.com":
        raise RuntimeError("Google 要求重新登录，未发送。")
    if (scheme, host) != ("https", "gemini.google.com"):
        raise RuntimeError("页面离开 Gemini，未发送。请检查登录或验证提示。")
    if expected == jobs.HOME and (not path or jobs.valid_url("https://gemini.google.com" + path)):
        # Retry navigation only before entering any text in a new chat.
        response = await page.goto(jobs.HOME, wait_until="load")
        check_access(page.url, response)
        if route(page.url) == route(expected):
            return
    raise RuntimeError("Gemini 未进入指定的对话，未发送。请检查账号、会话地址或网页提示。")


async def attach_sources(page, data, link, job_id):
    stem = "sources-" + job_id[:12]
    if route(page.url)!=route(link) or await page.locator("gem-attachment").count():
        raise RuntimeError("会话地址变化或存在其他附件，未上传。")
    picker = page.locator('uploader > input[type=file][accept*=".txt"]')
    if await picker.count()!=1:
        raise RuntimeError("找不到唯一的 Gemini 文本附件入口，未上传。")
    await picker.set_input_files(dict(name=stem+".txt",mimeType="text/plain",buffer=data),timeout=15000)
    try:
        await page.wait_for_function("""stem => {
            const files = document.querySelectorAll('gem-attachment');
            return files.length === 1 && files[0].innerText.includes(stem) &&
              !files[0].querySelector('[role=progressbar],mat-spinner,[aria-busy=true]') &&
              [...document.querySelectorAll('button')].some(b=>b.getClientRects().length &&
                /^(发送|发送提示|Send message|Submit|Send)$/i.test(b.ariaLabel || b.innerText.trim()) &&
                !b.disabled && b.getAttribute("aria-disabled")!=="true");
        }""",arg=stem,timeout=60000)
    except BrowserTimeout:
        raise RuntimeError("无法确认 Gemini 已接受附件，请核对草稿。未发送问题。") from None
    return stem


async def ask(context, lock, state, chat, payload):
    path = jobs.file("job", state["job_id"])
    page = None
    sent = False
    recovered = False

    def update(**fields):
        state.update(fields)
        jobs.save(path, state)

    async def call(op, data):
        result = await asyncio.wait_for(
            page.evaluate("([op,data]) => globalThis.geminiChat(op,data)", [op, data]),
            90 if op == "prepare" else 30)
        if result.get("error"):
            raise RuntimeError(result["error"])
        return result

    async def reopen(link, *, snapshot=False):
        nonlocal page
        page = await asyncio.wait_for(context.new_page(), 30)
        response = await page.goto(link, wait_until="domcontentloaded")
        check_access(page.url, response)
        await verify_entry(page, link)
        async with lock:
            await page.bring_to_front()
            await page.evaluate((jobs.BASE/"extension/page.js").read_text(encoding="utf8"))
            await call("prepare", dict(payload, url=link, prompt="", observeOnly=True,
                                       continueApproval=not snapshot, resumePolling=not snapshot))

    async def snapshot_answer(link):
        """Check a blank tab against the saved turn without interrupting it."""
        nonlocal page
        original, page = page, None
        try:
            await reopen(link, snapshot=True)
            for _ in range(2):  # page.js requires two stable reads
                row = await call("read", dict(marker=payload["marker"], url=link, bound=True))
                if row.get("failure") or row.get("url") != link:
                    break
                if row.get("answer"):
                    return row
                await asyncio.sleep(1)
        except (RuntimeError, BrowserError, asyncio.TimeoutError):
            pass  # The original tab is still authoritative.
        finally:
            probe, page = page, original
            if probe:
                await probe.close()

    try:
        page = await asyncio.wait_for(context.new_page(), 30)
        response = await page.goto(payload["url"], wait_until="domcontentloaded")
        check_access(page.url, response)
        await verify_entry(page, payload["url"])
        async with lock:
            await asyncio.wait_for(page.bring_to_front(), 10)
            if route(page.url) != route(payload["url"]):
                raise RuntimeError("等待发题时地址发生变化，未发送。")
            await asyncio.wait_for(page.evaluate((jobs.BASE / "extension/page.js").read_text(encoding="utf8")), 30)
            # Keep the local source selection and file content out of page scripts.
            spec = payload.get("attachment")
            payload = {k:v for k,v in payload.items() if k!="attachment"}
            if spec:
                import source_bundle
                data,receipt = await asyncio.to_thread(source_bundle.build,state["account"],**spec)
            selection = await call("prepare", payload)
            if not payload.get("observeOnly"):
                if spec:
                    update(phase="uploading")
                    payload["attachmentStem"] = await attach_sources(page,data,payload["url"],state["job_id"])
                    del data
                    selection.update(receipt)
                    if receipt["attachment_omitted"]:
                        selection.update(review_blocked=True,attachment_incomplete=True)
                update(state="sending", **selection)
                sent = True
                await call("send", payload)
                # Let Gemini commit this draft before the next tab selects its model.
                # The conversation URL can arrive much later than the actual submit.
                try:
                    await page.wait_for_function("""marker =>
                        [...document.querySelectorAll('.conversation-container')].at(-1)
                        ?.querySelector('user-query,.query-text')?.innerText.includes(marker)""",
                        arg=payload["marker"], timeout=12000)
                except BrowserTimeout:
                    pass
        next_check = 0
        next_focus = time.monotonic() + 6
        generating_since = None
        progress = Progress()
        snapshot_checked = False
        while True:
            await asyncio.sleep(1)
            if time.monotonic() >= next_focus and not lock.locked():
                async with lock:
                    await asyncio.wait_for(page.bring_to_front(), 10)
                next_focus = time.monotonic() + 6
            try:
                result = await call("read", dict(marker=payload["marker"], url=state.get("url", payload["url"]),
                                                 bound="url" in state, approvalAware=True))
            except RuntimeError as exc:
                link = state.get("url")
                if (not sent or recovered or not link or not jobs.valid_url(link)
                        or str(exc) != "对话已切换，请核对原会话"):
                    raise
                # Never take an answer or click an approval on the replacement
                # page. Only resume a URL already bound to this exact turn.
                recovered = True
                update(phase="reopening", checked_at=int(time.time()), reopen_count=1)
                await page.close()
                page = None
                await reopen(link)
                generating_since = None
                next_check = 0
                continue
            now = time.monotonic()
            phase = result.get("phase")
            if phase != "generating":
                generating_since = None
            elif generating_since is None:
                generating_since = now
            warning = progress.check(result, now)
            if (sent and not snapshot_checked and phase == "awaiting_answer"
                    and now - progress.changed >= BLANK_CHECK_AFTER
                    and state.get("url") and result.get("url") == state["url"]):
                snapshot_checked = True
                snapshot = await snapshot_answer(state["url"])
                if snapshot:
                    result, phase, warning = snapshot, None, None
                    update(recovered_from_snapshot=True)
            if warning:
                if state["state"] != "stalled" or now >= next_check:
                    next_check = now + 30
                    update(state="stalled", message=warning, monitoring=True, checked_at=int(time.time()))
                continue
            if state["state"] in ("approval_required", "stalled") and phase != "approval_required":
                state.pop("message", None)
                state.pop("monitoring", None)
                update(state="waiting", phase=phase or "awaiting_completion")
            if phase and (now >= next_check or phase != state.get("phase")):
                next_check = now + 30
                fields = dict(phase=phase, checked_at=int(time.time()),
                              hidden=bool(result.get("hidden")), answer_chars=result.get("answer_chars", 0))
                if phase == "approval_required":
                    fields.update(state=phase, message=result["message"], monitoring=True)
                elif phase != "awaiting_marker":
                    fields["state"] = "waiting"
                update(**fields)
            link = result.get("url")
            if link and "url" not in state:
                if not jobs.valid_url(link) or payload["url"] not in (jobs.HOME, link):
                    raise RuntimeError("返回会话地址不符")
                if not payload.get("observeOnly"):
                    jobs.save(jobs.file("chat", chat), dict(url=link, transport="headless", account=state["account"]))
                update(state="approval_required" if phase == "approval_required" else "waiting",
                       chat_id=chat, url=link)
            if payload.get("observeOnly") and phase == "approval_required":
                update(state=phase, monitoring=False, message=result["message"])
                return
            if result.get("failure"):
                update(state="error", message=result["failure"])
                return
            if result.get("answer") and link == state.get("url") and link:
                update(state="finished", phase="complete", checked_at=int(time.time()),
                       reader_decisions=result.get("reader_decisions", []),
                       answer_chars=len(result["answer"]), **jobs.answer_fields(result["answer"]))
                return
            if (sent and generating_since is not None and now-generating_since >= ECO_AFTER
                    and link and link == state.get("url") and jobs.valid_url(link)
                    and (jobs.DIR/"eco-mode").is_file()):
                # Only a bound, actively generating turn may sleep. Reopen in
                # observation mode so a reload can never submit the prompt twice.
                await page.close()
                page = None
                update(phase="sleeping", checked_at=int(time.time()))
                await asyncio.sleep(ECO_PAUSE)
                await reopen(link)
                next_check = 0
                generating_since = None
    except GoogleVerification as exc:
        if sent or payload.get("verified_once") or payload.get("observeOnly"):
            update(state="uncertain" if sent else "error", monitoring=False, message=str(exc))
        else:
            update(phase="verification_pending")
            return state, dict(chat=chat, payload=dict(payload, verified_once=True))
    except (asyncio.TimeoutError, BrowserTimeout):
        update(state="uncertain" if sent else "error", monitoring=False,
               message="Chrome 页面操作无响应。请检查原会话，未自动重发。")
    except Exception as exc:
        update(state="uncertain" if sent else "error",
               message=str(exc) if isinstance(exc, RuntimeError) else "后台网页异常，请核对 Gemini 会话。")
    finally:
        if page:
            await page.close()


def claim(name):
    import os
    import psutil
    for request in jobs.DIR.glob("bg-" + name + "-????????????????????????.json"):
        token = request.stem[-24:]
        path = jobs.file("job", token)
        state = jobs.get(path)
        data = jobs.get(request)
        if state["state"] != "opening" or state["account"] != name or not psutil.pid_exists(state["pid"]):
            request.unlink(missing_ok=True)
            continue
        state.update(worker=os.getpid())
        jobs.save(path, state)
        request.unlink()
        yield state, data


async def serve(name):
    lock = asyncio.Lock()
    tasks = set()
    deferred = []
    async with async_playwright() as pw:
        try:
            context = await connect(pw, name)
        except Exception as exc:
            message = str(exc) if isinstance(exc, RuntimeError) else "无法打开或识别 Gemini，请检查网络和专用 Chrome。"
            for state, _ in claim(name):
                jobs.save(jobs.file("job", state["job_id"]), dict(state, state="error", message=message))
            return
        try:
            while True:
                if not deferred:
                    for state, data in claim(name):
                        tasks.add(asyncio.create_task(ask(context, lock, state, **data)))
                if deferred and not tasks:
                    # The dedicated profile must be released before opening its
                    # interactive window. Do not interrupt any submitted turns.
                    await context.close()
                    context = None
                    try:
                        await asyncio.to_thread(accounts.login, name)
                        context = await connect(pw, name, popup=False)
                    except Exception as exc:
                        message = str(exc) if isinstance(exc, RuntimeError) else "验证未完成，未发送。"
                        for state, _ in deferred + list(claim(name)):
                            jobs.save(jobs.file("job", state["job_id"]), dict(state, state="error", message=message))
                        return
                    for state, data in deferred:
                        state.pop("phase", None)
                        tasks.add(asyncio.create_task(ask(context, lock, state, **data)))
                    deferred.clear()
                if not tasks:
                    return
                done, tasks = await asyncio.wait(tasks, timeout=.3, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if not task.exception() and task.result():
                        deferred.append(task.result())
        finally:
            if context is not None:
                await context.close()


if __name__ == "__main__":
    import sys
    name = sys.argv[1]
    accounts.profile(name)
    with jobs.exclusive("browser-" + name):
        asyncio.run(serve(name))
