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
            with self.assertRaises(ValueError):
                self.bridge.project_prompt("check", "other")
            self.assertEqual(self.bridge.project_prompt("hello", ""), "hello")

    async def test_same_chat_rejected_before_submit(self):
        q = self.bridge.Question(prompt="hello", chat_id="a" * 24)
        with patch.object(jobs, "start") as submit, self.assertRaises(ValueError):
            await self.bridge.gemini_parallel(self.ctx, [q, q])
        submit.assert_not_called()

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
        self.assertTrue(jobs.declined("上文分析到这里。我只是一个语言模型。"))
        self.assertFalse(jobs.declined("白鹭 43"))

    def test_offline(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs, "DIR", Path(tmp)):
            self.assertFalse(jobs.connected())
            token = "a" * 24
            jobs.save(jobs.file("job", token), dict(state="queued", chat_id="", client="Local"))
            from io import BytesIO

            with patch.object(sys, "stdin") as stream:
                stream.buffer = BytesIO(json.dumps(["hello", "carbon", "current", "auto"]).encode())
                jobs.work(token)
            self.assertEqual(jobs.result(token)["state"], "error")
            self.assertFalse(jobs.file("request", token).exists())


if __name__ == "__main__":
    unittest.main()
