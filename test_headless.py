import asyncio
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import accounts
import headless
import jobs
import recheck


class AccountTests(unittest.IsolatedAsyncioTestCase):
    def test_login_ignores_tabless_helper_only(self):
        from types import SimpleNamespace as Node
        tab = Node(ControlType=1)
        ui = Node(ControlType=Node(TabItemControl=1), ControlFromHandle=lambda h: h,
                  WalkControl=lambda w, **kw: [(tab, 1)] if w != 10 else [])
        with patch.object(accounts, "ready", return_value=True):
            self.assertEqual(accounts.login_window([10, 20], ui), (20, 20))
            self.assertEqual(accounts.login_window([10, 20, 30], ui), (None, None))
            self.assertEqual(accounts.login_window([10], ui), (None, None))

    def test_recover_only_verified_stopped_turn(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            token, probe, chat = "a"*24, "b"*24, "c"*24
            path = jobs.file("job", token)
            original = dict(job_id=token, chat_id=chat, state="uncertain", client="Claude",
                            transport="headless", account="default", url=jobs.HOME + "/abcdef12")
            jobs.save(path, original)
            jobs.save(jobs.file("chat", chat), original)
            def submit(name, job, chat_id, payload):
                self.assertTrue(payload["observeOnly"])
                self.assertEqual(payload["prompt"], "")
                self.assertEqual(payload["marker"], "[Claude-aaaaaaaaaa]")
                jobs.save(jobs.file("job", job), dict(original, state="finished", job_id=job,
                          observes=token, answer="未挂载 ProjectReader", checked_at=123))
            for change in [dict(state="waiting"), dict(monitoring=True), dict(account="other")]:
                jobs.save(path, dict(original, **change))
                jobs.save(jobs.file("job", probe), dict(original, state="finished", job_id=probe,
                          observes=token, answer="ok", checked_at=123))
                with self.assertRaises(ValueError):
                    recheck.restore(token, probe)
                self.assertEqual(jobs.get(path), dict(original, **change))
            jobs.save(path, dict(original, model="carbon", effort="high"))
            before = path.read_bytes()
            with patch.object(headless, "submit", submit):
                result = recheck.observe(token)
            self.assertEqual(path.with_suffix(".before-recovery").read_bytes(), before)
            self.assertEqual(result["job_id"], token)
            self.assertTrue(result["review_blocked"])
            self.assertEqual(result["state"], "finished")

    def test_only_close_single_logged_in_gemini(self):
        from types import SimpleNamespace as Node
        address = Node(Value="https://accounts.google.com/")
        doc = Node(ControlType=1, GetValuePattern=lambda: address)
        tab = Node(ControlType=2, GetChildren=lambda: [])
        children = [tab, doc, Node(ControlType=1, GetValuePattern=lambda: None)]
        window = Node(ControlType=0, GetChildren=lambda: children)
        controls = [(Node(ControlType=3, Name="Google Account"), 1)]
        ui = Node(ControlType=Node(DocumentControl=1, TabItemControl=2, HyperlinkControl=3,
                                   ButtonControl=4), WalkControl=lambda _: controls)
        self.assertFalse(accounts.ready(window, ui))
        address.Value = jobs.HOME
        self.assertFalse(accounts.ready(window, ui))
        controls.append((Node(ControlType=4, Name="打开模式选择器"), 1))
        self.assertTrue(accounts.ready(window, ui))
        children.append(tab)
        self.assertFalse(accounts.ready(window, ui))

    def test_route(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            for bad in ["../x", "a/b", "a:b", "A", ""]:
                with self.assertRaises(ValueError):
                    accounts.profile(bad)
            accounts.select("work")
            self.assertEqual(jobs.account_for("", "auto"), "work")
            accounts.select("home")
            self.assertEqual(jobs.account_for("", "auto"), "home")
            self.assertEqual(jobs.account_for("", "chrome"), "")
            old = "a" * 24
            jobs.save(jobs.file("chat", old), {"transport": "headless", "account": "work"})
            self.assertEqual(jobs.account_for(old, "auto"), "work")
            jobs.save(jobs.file("chat", old), {"transport": "chrome"})
            self.assertEqual(jobs.account_for(old, "auto"), "")

    async def test_login(self):
        for answers, prompts in [([True], 0), ([False, True], 1), ([False, False], 1)]:
            context = AsyncMock()
            context.pages = [object()]
            with patch.object(headless, "launch", return_value=context), \
                    patch.object(headless, "signed_in", side_effect=answers), \
                    patch.object(accounts, "login") as login:
                if answers[-1]:
                    self.assertIs(await headless.connect(None, "work"), context)
                else:
                    with self.assertRaises(RuntimeError):
                        await headless.connect(None, "work")
                self.assertEqual(login.call_count, prompts)

    @unittest.skipUnless(os.getenv("TEST_LOCAL_CHROME"), "optional local Chrome smoke test")
    async def test_parallel_chrome(self):
        # Intercept all requests. No live Google account or Google requests.
        html = """<button aria-label="Google Account">user</button>
        <button aria-label="Open mode picker Carbon">Carbon</button>
        <button role="radio" aria-label="Carbon" aria-checked="true">Carbon</button>
        <div class="ql-editor" contenteditable="true"></div>
        <button onclick="send()">Send</button>
        <div class="conversation-container"><user-query></user-query>
        <model-response><message-content></message-content></model-response>
        <button>Copy response</button></div>
        <script>
        if(location.pathname==='/app/aaaaaaaa'){
          document.querySelector('user-query').innerText=localStorage.getItem('original');
          document.querySelector('message-content').innerText='one/app/aaaaaaaa';
        }
        function send(){
          const q=document.querySelector('.ql-editor').innerText;
          document.querySelector('user-query').innerText=q;
          const suffix=({one:'aaaaaaaa',two:'bbbbbbbb',three:'cccccccc',four:'dddddddd'})[q.split(' ').pop()];
          if(location.pathname==='/app')history.pushState({},'', '/app/'+suffix);
          if(suffix==='aaaaaaaa'){
            localStorage.setItem('original',q);
            const stop=document.createElement('button');
            stop.innerText='Stop response';
            document.body.appendChild(stop);
            return;
          }
          document.querySelector('message-content').innerText=q.split(' ').pop()+location.pathname;
        }
        </script>"""
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)), \
                patch.object(accounts, "ROOT", Path(tmp) / "profiles"):
            launch = headless.launch
            counts = []

            async def local(pw, name):
                ctx = await launch(pw, name)
                await ctx.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
                ctx.on("page", lambda _: counts.append(len(ctx.pages)))
                return ctx

            def enqueue(i, prompt, url=jobs.HOME):
                job = str(i) * 24
                jobs.save(jobs.file("job", job), dict(job_id=job, pid=os.getpid(), state="opening", account="work"))
                jobs.save(jobs.file("bg-work", job), dict(chat=str(i if i<5 else 2)*24,
                    payload=dict(url=url, marker="[Local-" + job[:10] + "]", prompt=prompt,
                                 model="carbon", effort="current")))

            with patch.object(headless, "launch", local), patch.object(accounts, "login") as login:
                enqueue(1, "one")
                enqueue(2, "two")
                enqueue(3, "three")
                enqueue(4, "four")
                (jobs.DIR/"eco-mode").touch()
                with patch.object(headless,"ECO_AFTER",0), patch.object(headless,"ECO_PAUSE",0.1):
                    await asyncio.wait_for(headless.serve("work"), 60)
                (jobs.DIR/"eco-mode").unlink()
                self.assertGreaterEqual(len(counts),5)
                self.assertGreaterEqual(max(counts), 3)
                for i, expected in [(1, "one/app/aaaaaaaa"), (2, "two/app/bbbbbbbb"),
                                    (3,"three/app/cccccccc"), (4,"four/app/dddddddd")]:
                    row = jobs.result(str(i)*24)
                    self.assertEqual(row.get("chat_id"),str(i)*24)
                    self.assertEqual(row.get("answer"), expected, row)
                    self.assertEqual(row["phase"], "complete")
                    self.assertEqual(row["answer_chars"], len(expected))
                enqueue(5, "again", jobs.get(jobs.file("chat", "2"*24))["url"])
                await asyncio.wait_for(headless.serve("work"), 35)
                self.assertEqual(jobs.result("5"*24)["answer"], "again/app/bbbbbbbb")
                login.assert_not_called()

    def test_stall_is_not_a_reply_deadline(self):
        p = headless.Progress()
        row = dict(phase="generating")
        self.assertIsNone(p.check(row, 0))
        self.assertIn("网址", p.check(row, 180))
        row["url"] = jobs.HOME + "/abcdef123456"
        self.assertIsNone(p.check(row, 181))
        for i in range(1, 16):
            row["activity"] = i
            self.assertIsNone(p.check(row, 181 + 500*i))
        self.assertIn("继续收答", p.check(row, 9000))
        self.assertIsNone(p.check(dict(row,answer="done",phase=None),9001))

    async def test_redirect_handling_before_entry(self):
        page = AsyncMock()
        page.url = jobs.HOME + "#fresh"
        await headless.verify_entry(page, jobs.HOME)
        page.wait_for_url.assert_not_awaited()
        page.wait_for_url.side_effect = headless.BrowserTimeout("route changed")
        page.url = jobs.HOME + "/aaaaaaaa"
        with self.assertRaises(RuntimeError):
            await headless.verify_entry(page, jobs.HOME + "/bbbbbbbb")
        page.goto.assert_not_awaited()
        page.url = "https://accounts.google.com/"
        with self.assertRaisesRegex(RuntimeError, "登录"):
            await headless.verify_entry(page, jobs.HOME)
        page.goto.assert_not_awaited()
        page.url = "https://gemini.google.com/"
        async def go(url, **kwargs):
            page.url = url
        page.goto.side_effect = go
        await headless.verify_entry(page, jobs.HOME)
        page.goto.assert_awaited_once()

    async def test_google_verification_opens_one_window(self):
        from types import SimpleNamespace
        with self.assertRaisesRegex(RuntimeError,"429"):
            headless.check_access(jobs.HOME, SimpleNamespace(status=429))
        with self.assertRaises(headless.GoogleVerification):
            headless.check_access("https://www.google.com/sorry/index")
        context = AsyncMock()
        context.pages = [object()]
        with patch.object(headless, "launch", return_value=context), \
                patch.object(headless, "signed_in", side_effect=[
                    headless.GoogleVerification(), headless.GoogleVerification(), True]), \
                patch.object(accounts, "login") as login:
            with self.assertRaises(headless.GoogleVerification):
                await headless.connect(None,"work",popup=False)
            login.assert_not_called()
            self.assertIs(await headless.connect(None,"work"),context)
            login.assert_called_once_with("work")

    async def test_parallel_verification_retries_only_unsent_pages_once(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            first, second = AsyncMock(), AsyncMock()
            for ctx in (first, second):
                ctx.new_page.return_value.url = "https://www.google.com/sorry/index"
            for i in "1234":
                token = i*24
                jobs.save(jobs.file("job", token), dict(job_id=token, pid=os.getpid(),
                          state="opening", account="work"))
                jobs.save(jobs.file("bg-work", token), dict(chat=token,payload=dict(url=jobs.HOME)))
            with patch.object(headless, "connect", side_effect=[first,second]), \
                    patch.object(accounts,"login") as login:
                await asyncio.wait_for(headless.serve("work"), 10)
                login.assert_called_once_with("work")
                for ctx in (first,second):
                    self.assertEqual(ctx.new_page.await_count, 4)
                    ctx.new_page.return_value.evaluate.assert_not_awaited()
                    ctx.close.assert_awaited_once()
                self.assertTrue(all(jobs.result(i*24)["state"]=="error" for i in "1234"))

    async def test_background_progress(self):
        import headless
        page = AsyncMock()
        ctx = AsyncMock()
        ctx.new_page.return_value = page
        page.url = jobs.HOME
        link = jobs.HOME + "/abcdef123456"
        page.evaluate.side_effect = [None, {"model":"carbon"}, {"ok":True},
            {"phase":"generating", "hidden":True, "url":link, "answer_chars":15},
            {"url":link, "answer":"finished"}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)), \
                patch.object(headless.asyncio, "sleep", new=AsyncMock()):
            state = dict(job_id="d"*24, account="work")
            await headless.ask(ctx, asyncio.Lock(), state, "e"*24, dict(marker="a", url=jobs.HOME))
            page.bring_to_front.assert_awaited_once()
            self.assertEqual(state["answer"], "finished")
            self.assertTrue(state["checked_at"])

    async def test_switched_page_only_reopens_once_without_resending(self):
        switched = {"error":"对话已切换，请核对原会话"}
        link = jobs.HOME + "/abcdef123456"
        for reply in ({"url":link,"answer":"recovered"}, switched):
            ctx = AsyncMock()
            first, second = AsyncMock(), AsyncMock()
            ctx.new_page.side_effect = [first,second]
            first.url, second.url = jobs.HOME, link
            first.evaluate.side_effect = [None,{},{"ok":True},{"url":link,"phase":"generating"},switched]
            second.evaluate.side_effect = [None,{},reply]
            with tempfile.TemporaryDirectory() as tmp, patch.object(jobs,"DIR",Path(tmp)), \
                    patch.object(headless.asyncio,"sleep",new=AsyncMock()):
                state = dict(job_id="f"*24,account="work")
                await headless.ask(ctx,asyncio.Lock(),state,"e"*24,dict(url=jobs.HOME,marker="tag"))
                self.assertEqual(state["state"],"finished" if "answer" in reply else "uncertain")
                self.assertEqual(state["reopen_count"],1)
                self.assertEqual(second.goto.await_args.args[0],link)
                args = [c.args[1] for c in second.evaluate.await_args_list if len(c.args)>1]
                self.assertEqual([op for op,_ in args],["prepare","read"])
                self.assertTrue(args[0][1]["observeOnly"])
                self.assertEqual(args[0][1]["marker"],"tag")
                self.assertEqual(args[0][1]["prompt"],"")

    async def test_blank_tab_checks_saved_turn_once_without_approval_or_resend(self):
        link = jobs.HOME + "/abcdef123456"
        blank = dict(url=link, phase="awaiting_answer", answer_chars=0)
        for row in (dict(url=link,answer="saved"),dict(error="missing marker"),
                    dict(url=link+"1",answer="wrong"),dict(failure="busy")):
            ctx, first, probe = AsyncMock(), AsyncMock(), AsyncMock()
            ctx.new_page.side_effect = [first,probe]
            first.url, probe.url = jobs.HOME, link
            first.evaluate.side_effect = [None,{},{"ok":True},blank,blank,blank,
                                          dict(url=link,answer="original")]
            probe.evaluate.side_effect = [None,{},dict(url=link),row]
            with tempfile.TemporaryDirectory() as tmp, patch.object(jobs,"DIR",Path(tmp)), \
                    patch.object(headless,"BLANK_CHECK_AFTER",0), patch.object(headless.asyncio,"sleep",new=AsyncMock()):
                state = dict(job_id="f"*24,account="work")
                await headless.ask(ctx,asyncio.Lock(),state,"e"*24,dict(url=jobs.HOME,marker="tag"))
                self.assertEqual(state["answer"],"saved" if row.get("url")==link else "original")
                args = [c.args[1] for c in probe.evaluate.await_args_list if len(c.args)>1]
                self.assertEqual([op for op,_ in args],["prepare","read","read"])
                self.assertTrue(args[0][1]["observeOnly"])
                self.assertFalse(args[0][1]["continueApproval"])
                self.assertEqual(args[0][1]["prompt"],"")
                probe.close.assert_awaited_once()

    async def test_eco_reopens_bound_turn_without_resending(self):
        ctx = AsyncMock()
        first, second = AsyncMock(), AsyncMock()
        ctx.new_page.side_effect = [first,second]
        link = jobs.HOME + "/abcdef123456"
        first.url,second.url = jobs.HOME,link
        first.evaluate.side_effect = [None, {}, {"ok":True}, {"phase":"generating","url":link}]
        second.evaluate.side_effect = [None, {}, {"url":link,"answer":"done"}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs,"DIR",Path(tmp)), \
                patch.object(headless,"ECO_AFTER",0), patch.object(headless.asyncio,"sleep",new=AsyncMock()):
            (Path(tmp)/"eco-mode").touch()
            state = dict(job_id="d"*24,account="work")
            await headless.ask(ctx,asyncio.Lock(),state,"e"*24,dict(url=jobs.HOME,marker="test"))
            self.assertEqual(state.get("answer"),"done",state)
            first.close.assert_awaited_once()
            second.close.assert_awaited_once()
            args = [c.args[1] for c in second.evaluate.await_args_list if len(c.args)>1]
            self.assertEqual([op for op,_ in args],["prepare","read"])
            self.assertTrue(args[0][1]["observeOnly"])
            self.assertEqual(args[0][1]["prompt"],"")

    async def test_approval_keeps_original_tab_and_resumes(self):
        page = AsyncMock()
        ctx = AsyncMock()
        ctx.new_page.return_value = page
        page.url = jobs.HOME
        link = jobs.HOME + "/abcdef123456"
        approval = dict(phase="approval_required", url=link, message="请本人确认")
        page.evaluate.side_effect = [None, {"model":"carbon"}, {"ok":True},
                                     approval, approval, {"url":link, "answer":"done"}]
        state = dict(job_id="b"*24, account="work")
        observed = []
        async def tick(_):
            if state.get("state") == "approval_required":
                row = jobs.result(state["job_id"], None)
                self.assertTrue(row["monitoring"])
                self.assertNotIn("answer", row)
                page.close.assert_not_awaited()
                observed.append(row["url"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)), \
                patch.object(headless.asyncio, "sleep", side_effect=tick):
            await headless.ask(ctx, asyncio.Lock(), state, "c"*24, dict(marker="a", url=jobs.HOME))
            self.assertEqual(observed, [link,link])
            self.assertEqual(state["answer"], "done")
            self.assertNotIn("message", state)
            page.close.assert_awaited_once()
            self.assertEqual(sum(len(c.args)>1 and c.args[1][0]=="send"
                                 for c in page.evaluate.await_args_list), 1)
