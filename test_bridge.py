import base64
import hashlib
import inspect
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import jobs
import native


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_development_task_uses_visible_chrome(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs,"DIR",Path(tmp)), \
                patch.object(jobs,"start",return_value={"job_id":"demo","state":"opening"}) as start:
            with self.assertRaises(ValueError):
                await self.bridge.gemini_task(self.ctx,"../escape","check")
            start.assert_not_called()
            await self.bridge.gemini_task(self.ctx,"sample","check",wait_seconds=0)
            self.assertEqual(start.call_args.args[-1],"chrome")
            self.assertTrue(start.call_args.args[1].startswith("@ProjectReader 开发任务 sample。"))
            (jobs.DIR/"separate-writer").touch()
            await self.bridge.gemini_task(self.ctx,"sample","check",wait_seconds=0)
            self.assertTrue(start.call_args.args[1].startswith("@ProjectWriter 开发任务 sample。"))

    def test_stopped_permission_check_survives_process_exit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)), \
                patch.object(jobs.psutil, "pid_exists", return_value=False):
            token = "a" * 24
            row = dict(state="approval_required", monitoring=False, pid=123, message="permission")
            jobs.save(jobs.file("job", token), row)
            self.assertEqual(jobs.result(token), row)
            jobs.save(jobs.file("job", token), dict(row, monitoring=True))
            self.assertEqual(jobs.result(token)["state"], "uncertain")

    def setUp(self):
        with patch.object(sys, "argv", ["bridge.py"]):
            import bridge
        self.bridge = bridge
        self.ctx = AsyncMock()

    async def test_parallel_results_stay_in_order(self):
        def submit(client, prompt, *args):
            return dict(job_id=prompt, state="queued")

        def result(token, seconds):
            return dict(job_id=token, state="finished", answer="answer " + token)

        questions = [self.bridge.Question(prompt=value) for value in ("one", "two")]
        with patch.object(jobs, "start", submit), patch.object(jobs, "result", result):
            batch = await self.bridge.gemini_parallel(self.ctx, questions)
        self.assertEqual([r["answer"] for r in batch["results"]], ["answer one", "answer two"])
        self.assertEqual([r["index"] for r in batch["results"]], [1, 2])

    async def test_reader_scope(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            root = Path(tmp)
            (root / "reader-path.txt").write_text(str(root), encoding="utf8")
            jobs.save(root / "local.json", {"demo": {"root": "private", "folders": {".": [".txt"]}}})
            status = self.bridge.gemini_status()
            self.assertEqual(status["projects"], ["demo"])
            self.assertNotIn("private", str(status))
            self.assertIn("@ProjectReader", self.bridge.project_prompt("check", "demo"))
            self.assertIn("读不到的部分在结尾列出。", self.bridge.project_prompt("check", "demo"))
            with self.assertRaises(ValueError):
                self.bridge.project_prompt("check", "other")
            self.assertEqual(self.bridge.project_prompt("hello", ""), "hello")

    async def test_batch_transport_and_override(self):
        q = self.bridge.Question
        def submit(client, prompt, chat, model, effort, seconds, transport):
            return dict(job_id=prompt, state="queued", transport=transport)
        with patch.object(jobs, "start", submit):
            batch = await self.bridge.gemini_parallel(self.ctx, [
                q(prompt="one"), q(prompt="two",transport="headless")
            ], wait_seconds=0, transport="chrome")
        self.assertEqual([r["transport"] for r in batch["results"]], ["chrome","headless"])

    async def test_prompt_files_are_local_scoped_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs,"DIR",Path(tmp)):
            root = Path(tmp)
            tasks = root/"tasks"
            tasks.mkdir()
            prefix = root/"prefix.txt"
            prefix.write_text("header",encoding="utf-8-sig")
            source = tasks/"task.md"
            content = "文"*30223+"\r\n【完成】"
            source.write_bytes(content.encode("utf-8-sig"))
            q = self.bridge.Question
            item = q(prompt_file=str(source),prompt_prefix_file=str(prefix))
            with self.assertRaises(ValueError):
                self.bridge.question_prompt(item)
            jobs.save(root/"prompt-sources.json",dict(directories=[str(tasks)],files=[str(prefix)]))
            self.assertEqual(self.bridge.question_prompt(item),"header\n\n"+content)
            self.assertEqual(self.bridge.question_prompt(q(prompt="test",prompt_prefix_file=str(prefix))),"header\n\ntest")
            invalid = [q(),q(prompt="test",prompt_file=str(source)),q(prompt_file="task.md"),
                       q(prompt_file=str(root/"secret.txt")),q(prompt_file=str(tasks/"../prefix.txt"))]
            with patch.object(jobs,"start",return_value=dict(job_id="one",state="opening")) as start:
                result = await self.bridge.gemini_parallel(self.ctx,[item]+invalid,wait_seconds=0)
                self.assertEqual(start.call_count,1)
                self.assertEqual(start.call_args.args[1],"header\n\n"+content)
                self.assertTrue(all(row["state"]=="error" for row in result["results"][1:]))
            for bad in (b"\xff",b"a\x00b",b"x"*32000):
                source.write_bytes(bad)
                with self.assertRaises(ValueError):
                    self.bridge.question_prompt(item)

    async def test_reader_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            root = Path(tmp)
            (root / "reader-path.txt").write_text(str(root), encoding="utf8")
            jobs.save(root / "local.json", {"demo":{"root":"private","folders":{"Src":[".cs"]}}})
            self.assertIsNone(jobs.reader_grant("work","demo"))
            jobs.save(root / "reader-consent.json", {"accounts":["work"],"projects":["demo"],"extension":False})
            self.assertIsNone(jobs.reader_grant("home","demo"))
            self.assertIsNone(jobs.reader_grant("","demo"))
            self.assertIsNone(jobs.reader_grant("work","other"))
            grant = jobs.reader_grant("work","demo")
            self.assertFalse(grant["preferAlways"])
            jobs.save(root / "reader-consent.json", {"accounts":["work"],"projects":["demo"],"extension":True,"prefer_always":True})
            self.assertTrue(jobs.reader_grant("work","demo")["preferAlways"])
            self.assertFalse(jobs.reader_grant("","demo")["preferAlways"])
            self.assertNotIn("private",str(grant))
            self.assertEqual(grant["folders"],{"Src":[".cs"]})
            jobs.save(root / "local.json", {})
            self.assertIsNone(jobs.reader_grant("work","demo"))

    async def test_same_chat_rejected_before_submit(self):
        q = self.bridge.Question(prompt="hello", chat_id="a" * 24)
        with patch.object(jobs, "start") as submit, self.assertRaises(ValueError):
            await self.bridge.gemini_parallel(self.ctx, [q, q])
        submit.assert_not_called()

    async def test_approval_does_not_wait_for_other_items(self):
        bridge = self.bridge
        replies = [dict(job_id="one",state="approval_required"),dict(job_id="two",state="waiting")]
        with patch.object(jobs, "start", side_effect=lambda client, prompt, *args: replies[int(prompt)]), \
                patch.object(jobs, "result") as poll:
            rows = await bridge.gemini_parallel(self.ctx, [bridge.Question(prompt=str(i)) for i in range(2)])
        self.assertEqual([r["state"] for r in rows["results"]],["approval_required","waiting"])
        poll.assert_not_called()

    async def test_legacy_card(self):
        refusal = "我只会生成文本，你提出的问题超出了我的程序逻辑范畴。"
        old_refusal = jobs.classified(dict(state="finished", answer=refusal, possible_refusal=False))
        self.assertTrue(old_refusal["possible_refusal"] and old_refusal["review_blocked"])
        self.assertFalse(jobs.declined("引用的文字为“" + refusal + "”"))
        conflict = jobs.classified(dict(state="finished", answer="未挂载 ProjectReader",
                                        reader_decisions=[dict(tool="read_file", allowed=True)]))
        self.assertIn("已记录允许", conflict["reader_warning"])
        self.assertTrue(conflict["review_blocked"])
        card = 'ProjectReader\nLet Gemini use "find files" from ProjectReader\nTool: find files\n拒绝\n允许'
        old = dict(state="finished", answer=card)
        row = jobs.classified(old)
        self.assertEqual(row["state"],"approval_required")
        self.assertNotIn("answer",row)
        self.assertFalse(row["monitoring"])
        self.assertEqual(old["answer"],card)
        for text in ["未挂载 ProjectReader","@ProjectReader 的文件读取与搜索工具不可用","没有挂载 ProjectReader"]:
            self.assertTrue(jobs.classified(dict(state="finished",answer=text))["possible_refusal"])

    async def test_direct_delivery(self):
        row = dict(state="waiting", job_id="test")
        final = dict(state="finished", job_id="test", answer="42")
        with patch.object(jobs, "start", return_value=row) as submit, patch.object(
            jobs, "result", side_effect=[row, final]
        ):
            result = await self.bridge.gemini_new_chat(self.ctx, "hello")
        self.assertEqual(result, final)
        submit.assert_called_once()

    async def test_slow_replies_have_no_default_deadline(self):
        pending = dict(state="waiting", job_id="slow")
        final = dict(state="finished", job_id="slow", answer="done")
        for batch in (False, True):
            with patch.object(self.bridge, "time") as clock, patch.object(
                jobs, "start", return_value=pending.copy()
            ) as submit, patch.object(jobs, "result", side_effect=[pending, final]):
                clock.monotonic.side_effect = range(0, 100000, 3600)
                if batch:
                    result = await self.bridge.gemini_parallel(
                        self.ctx, [self.bridge.Question(prompt="check")]
                    )
                    row = result["results"][0]
                else:
                    row = await self.bridge.gemini_new_chat(self.ctx, "check")
                self.assertEqual(row["answer"], "done")
                submit.assert_called_once()

    async def test_poll_does_not_cancel_job(self):
        row = dict(state="waiting", job_id="slow")
        with patch.object(jobs, "start", return_value=row), patch.object(jobs, "result") as read:
            self.assertEqual(await self.bridge.gemini_new_chat(self.ctx, "test", wait_seconds=0), row)
            read.assert_not_called()


class BridgeTests(unittest.TestCase):
    def test_default_model(self):
        with patch.object(sys, "argv", ["bridge.py"]):
            import bridge
        for fn in (bridge.gemini_new_chat, bridge.gemini_reply, jobs.start):
            self.assertEqual(inspect.signature(fn).parameters["model"].default, "carbon")
        self.assertEqual(bridge.gemini_status()["default_model"], "carbon")

    def test_only_official_chat_links(self):
        self.assertTrue(jobs.valid_url(jobs.HOME + "/abcdef123456"))
        for link in (
            "https://gemini.google.com.bad/app/abcdef123456",
            "file:///tmp/x",
            jobs.HOME,
            jobs.HOME + "/../app/abcdef123456",
        ):
            self.assertFalse(jobs.valid_url(link))

    def test_bad_inputs(self):
        for prompt, chat, model, effort in [
            ("", "", "neon", "low"),
            ("x", "../other", "auto", "high"),
            ("x", "", "unknown", "low"),
            ("x", "", "neon", "ultra"),
        ]:
            with self.assertRaises(ValueError):
                jobs.start("Local", prompt, chat, model, effort)

    def test_manifest(self):
        manifest = jobs.get(jobs.BASE / "extension" / "manifest.json")
        key = base64.b64decode(manifest["key"])
        digest = hashlib.sha256(key).hexdigest()[:32]
        extension = "".join(chr(97 + int(x, 16)) for x in digest)
        self.assertEqual(native.ORIGIN, f"chrome-extension://{extension}/")
        self.assertEqual(manifest["host_permissions"], ["https://gemini.google.com/*"])

    def test_refusal(self):
        self.assertTrue(jobs.answer_fields("当前环境中没有可用的 ProjectReader 工具（无 read_file 接口）")["review_blocked"])
        row = jobs.classified(dict(state="finished", answer="由于程序代码的局限，我没法办到。"))
        self.assertTrue(row["possible_refusal"])
        self.assertTrue(row["review_blocked"])
        self.assertFalse(jobs.declined("测试字符串为：由于程序代码的局限，我没法办到。"))
        refusal = "身为一个语言模型，我没办法提供这方面的帮助。"
        row = jobs.classified(dict(state="finished",answer=refusal,possible_refusal=False))
        self.assertTrue(row["possible_refusal"] and row["review_blocked"])
        self.assertFalse(jobs.declined("测试字符串为：" + refusal))
        for reason in ("当前会话未挂载 @ProjectReader", "当前环境未接入 @ProjectReader"):
            self.assertTrue(jobs.answer_fields(reason)["possible_refusal"])
            self.assertIn("reader_warning", jobs.answer_fields(reason))
        partial = jobs.answer_fields("受远端服务 4 次 503 错误及单轮工具调用次数上限影响")
        self.assertIn("reader_warning", partial)
        self.assertFalse(partial["possible_refusal"])
        for limit in ("已达", "已达到", "达到", "达到了", "已超出"):
            row = jobs.classified(dict(state="finished", reader_selected=True,
                answer=f"本次未能读取到的部分（工具调用次数{limit}上限）"))
            self.assertTrue(row["review_blocked"])
            self.assertFalse(row["possible_refusal"])
            self.assertFalse(jobs.needs_reader_followup(row))
        self.assertNotIn("reader_warning", jobs.answer_fields("工具调用次数未达到上限"))
        self.assertTrue(jobs.answer_fields("全文搜索超时未返回结果")["review_blocked"])
        self.assertNotIn("review_blocked", jobs.answer_fields("传送阵超时兜底"))
        self.assertNotIn("reader_warning", jobs.answer_fields("第503行"))
        self.assertTrue(jobs.declined("上文分析到这里。我只是一个语言模型。"))
        self.assertFalse(jobs.declined("白鹭 43"))

    def test_offline(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            self.assertFalse(jobs.connected())
            token = "a" * 24
            jobs.save(jobs.file("job", token), dict(state="queued", chat_id="", client="Local"))
            from io import BytesIO

            with patch.object(sys, "stdin") as stream:
                stream.buffer = BytesIO(json.dumps(["hello", "carbon", "current", "chrome"]).encode())
                jobs.work(token)
            self.assertEqual(jobs.result(token)["state"], "error")
            self.assertFalse(jobs.file("request", token).exists())

    def test_reader_followup_once_in_original_chat(self):
        from io import BytesIO
        import headless
        for second in ("已读取文件", "未挂载 ProjectReader"):
            with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
                token, url = "c"*24, jobs.HOME + "/abcdef012345"
                path = jobs.file("job", token)
                jobs.save(path, dict(state="queued", job_id=token, account="default",
                                     client="Local", chat_id=""))
                turns = []
                def submit(account, key, chat, payload, progress=None):
                    turns.append((chat, payload))
                    self.assertEqual(account, "default")
                    self.assertNotEqual(jobs.result(token)["state"], "finished")
                    dest = jobs.file("job", key)
                    row = dict(jobs.get(dest), state="waiting", reader_selected=True,
                               chat_id=chat, url=url)
                    if progress:
                        progress(row)
                        self.assertEqual(jobs.result(token)["chat_id"], chat)
                        jobs.save(jobs.file("chat", chat), dict(account=account, url=url, transport="headless"))
                    answer = "未挂载 ProjectReader" if len(turns)==1 else second
                    jobs.save(dest, dict(row, state="finished", **jobs.answer_fields(answer)))
                with patch.object(headless, "submit", submit), patch.object(sys, "stdin") as stream:
                    stream.buffer = BytesIO(json.dumps(["@ProjectReader 请只查项目 demo，原题",
                                                         "hydrogen","high","headless"]).encode())
                    jobs.work(token)
                self.assertEqual(len(turns), 2)
                self.assertEqual(turns[0][0], turns[1][0])
                follow = turns[1][1]
                self.assertEqual((follow["url"],follow["model"],follow["effort"]), (url,"hydrogen","high"))
                self.assertNotEqual(follow["marker"],turns[0][1]["marker"])
                self.assertIn("每段第一行原文",follow["prompt"])
                final = jobs.result(token)
                self.assertEqual(final["answer"],second)
                self.assertEqual(final["reader_followup_count"],1)
                self.assertEqual(jobs.result(final["first_job_id"])["answer"],"未挂载 ProjectReader")
                self.assertEqual(bool(final.get("review_blocked")),second.startswith("未挂载"))

    def test_tunnel_failures_block_reviews_without_a_followup(self):
        for message in ("未挂载 ProjectReader，后端 HTTP 530", "Server error '530 Unknown Status'",
                        "Cloudflare Tunnel 源站不可达", "实际成功读取的文件数为 0 个",
                        "请求超时 DEADLINE_EXCEEDED，未返回任何文件内容",
                        "本次实际读取结果：无（0 个文件）", "502 Bad Gateway", "HTTP 502 未挂载 ProjectReader"):
            row = jobs.classified(dict(state="finished", reader_selected=True,
                                       answer=message+" https://demo.trycloudflare.com/private/mcp"))
            self.assertTrue(row["review_blocked"])
            self.assertFalse(jobs.needs_reader_followup(row))
            self.assertNotIn("private", row["answer"])
        self.assertNotIn("review_blocked",jobs.answer_fields("查看源文件第 530 行"))

    def test_reader_followup_excludes_unrelated_failures(self):
        row = dict(state="finished",reader_selected=True,**jobs.answer_fields("未挂载 ProjectReader"))
        for change in [dict(reader_selected=False),dict(review_blocked=False),dict(state="uncertain"),
                       dict(state="approval_required"),dict(state="error"),dict(state="stalled"),
                       dict(answer="我只是一个语言模型"),dict(answer="未挂载 ProjectReader，HTTP 429"),
                       dict(answer="远端服务 503")]:
            self.assertFalse(jobs.needs_reader_followup(dict(row, **change)))


if __name__ == "__main__":
    unittest.main()
