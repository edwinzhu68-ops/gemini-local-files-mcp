import asyncio
import json
import os
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import headless
import jobs
import source_bundle as bundle


class Sources(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        override = patch.object(jobs,"DIR",self.root)
        override.start()
        self.addCleanup(override.stop)
        (self.root/"reader-path.txt").write_text(str(self.root),encoding="utf8")
        src = self.root/"src"
        src.mkdir()
        (src/"例.cs").write_text("one\ntwo\nthree",encoding="utf8")
        (src/"key.cs").write_text('api_key="not-an-actual-secret"',encoding="utf8")
        (self.root/"private.cs").write_text("private")
        jobs.save(self.root/"local.json",{"demo":{"root":str(self.root),"folders":{"src":[".cs"]}}})
        jobs.save(self.root/"attachment-consent.json",{"default":["demo"]})

    def test_ranges(self):
        specs = bundle.infer("读取 src/例.cs，start=2，count=1。")
        data,row = bundle.build("default","demo",specs,True)
        self.assertEqual(row["attachment_files"],["src/例.cs:2-2"])
        self.assertIn(b"2: two",data)
        self.assertNotIn(b"three",data)
        self.assertNotIn(str(self.root).encode(),data)
        self.assertEqual(bundle.split_spec(bundle.infer("src/例.cs:2:1")[0]),("src/例.cs",2,2))
        self.assertEqual(bundle.infer("src/例.cs:2 C:/src/例.cs ../src/例.cs"),[])
        self.assertEqual(bundle.infer("- 例.cs → 未找到"),["missing:例.cs"])
        self.assertEqual(bundle.infer("- 例.cs → src/例.cs 或 src/b.cs\n"),["src/例.cs","src/b.cs"])

    def test_snapshot_ranges(self):
        files = {"src/data.csv":[bundle.PART_HEADER,"1-2 src/data.csv.parts/0001.txt",
                                 "2-4 src/data.csv.parts/0002.txt"],
                 "src/data.csv.parts/0001.txt":["1@1 ignore","2@1 甲乙"],
                 "src/data.csv.parts/0002.txt":["2@3 丙","3@1 ","4@1 end"]}
        with patch.object(bundle.Project,"lines",side_effect=files.__getitem__):
            data,row = bundle.build("default","demo",["src/data.csv:2-3"],True)
            self.assertTrue(data.decode().endswith("2: 甲乙丙\n3: \n"))
            self.assertEqual(row["attachment_files"],["src/data.csv:2-3"])
            with self.assertRaisesRegex(RuntimeError,"第 2 项.*原文件共 4 行"):
                bundle.build("default","demo",["src/data.csv:1-1","src/data.csv:4-5"],True)
            files["src/data.csv.parts/0002.txt"][0]="2@4 丙"
            with self.assertRaisesRegex(RuntimeError,"字符位置"):
                bundle.build("default","demo",["src/data.csv:2-2"],True)
            files["src/data.csv"][1]="1-2 other/file.txt"
            with self.assertRaisesRegex(RuntimeError,"索引路径"):
                bundle.build("default","demo",["src/data.csv:1-2"],True)

    def test_snapshot_scope(self):
        (self.root/"src/map.cs").write_text(bundle.PART_HEADER+"\n1-1 src/map.cs.parts/0001.txt\n",encoding="utf8")
        folder = self.root/"src/map.cs.parts"
        folder.mkdir()
        (folder/"0001.txt").write_text("1@1 hidden")
        with self.assertRaisesRegex(RuntimeError,"第 1 项"):
            bundle.build("default","demo",["src/map.cs:1-1"],True)

    def test_local_supplement(self):
        extra = self.root/"extra"
        extra.mkdir()
        (extra/"a.cs").write_text("local only")
        (extra/"b.cs").write_text("out of scope")
        rule = dict(root=str(extra),reader_root=str(self.root),files=["a.cs"])
        config = self.root/"attachment-extras.json"
        jobs.save(config,{"default":{"demo":rule}})
        data,_ = bundle.build("default","demo",["src/例.cs","a.cs"],True)
        self.assertIn(b"local only",data)
        with self.assertRaises(RuntimeError):
            bundle.build("default","demo",["b.cs"],True)
        rule["reader_root"] = str(extra)
        jobs.save(config,{"default":{"demo":rule}})
        with self.assertRaises(RuntimeError):
            bundle.build("default","demo",["a.cs"],True)

    def test_scope(self):
        with patch.object(jobs,"account_for",return_value="default"),self.assertRaises(ValueError):
            jobs.start("Local","@ProjectReader 请只查项目 demo，。任务：请读 src/例.cs",source_files=[])
        os.link(self.root/"private.cs",self.root/"src/link.cs")
        for item in ["../private.cs","private.cs","src/link.cs","src/key.cs","src/例.cs:1-5"]:
            with self.assertRaises(RuntimeError):
                bundle.build("default","demo",["src/例.cs",item],True)
        for account in ("","other"):
            with self.assertRaises(RuntimeError):
                bundle.build(account,"demo",["src/例.cs"],True)
        with patch.object(bundle,"MAX_BYTES",8),self.assertRaises(RuntimeError):
            bundle.build("default","demo",["src/例.cs"],True)
        data,row = bundle.build("default","demo",["src/例.cs","private.cs"],False)
        self.assertEqual(row["attachment_omitted"],["private.cs"])
        self.assertNotIn(b"private",data)

    def simulate(self,mode,answer,state="finished"):
        token = "c"*24
        jobs.save(jobs.file("job",token),dict(job_id=token,account="default",state="queued",
                  client="Local",chat_id="",source_mode=mode))
        turns = []
        def submit(account,key,chat,payload,progress=None):
            turns.append((chat,payload))
            path = jobs.file("job",key)
            local = "attachment" in payload
            row = dict(jobs.get(path),state=state,reader_selected=not local,chat_id=chat,
                       **jobs.answer_fields("ok" if local else answer))
            jobs.save(path,row)
        args = ["@ProjectReader 请只查项目 demo，。任务：请读 src/例.cs","hydrogen","high","headless"]
        with patch.object(headless,"submit",submit),patch.object(sys,"stdin") as stream:
            stream.buffer = BytesIO(json.dumps(args).encode())
            jobs.work(token)
        return turns,jobs.result(token)

    def test_one_fallback(self):
        turns,row = self.simulate("auto","未挂载 ProjectReader，改读 src/key.cs")
        self.assertEqual(len(turns),2)
        self.assertNotEqual(turns[0][0],turns[1][0])
        self.assertEqual(turns[1][1]["attachment"]["specs"],["src/例.cs"])
        self.assertIsNone(turns[1][1]["readerGrant"])
        self.assertNotIn("@ProjectReader",turns[1][1]["prompt"])
        self.assertTrue(row["attachment_fallback"])
        self.assertTrue(jobs.result(row["first_job_id"])["review_blocked"])
        self.assertEqual(row["answer"],"ok")

    def test_file_access_denial_after_tool_calls(self):
        turns,row = self.simulate("auto","当前运行环境中未提供读取本地/仓库文件的工具（无法访问项目 demo 的文件系统）")
        self.assertEqual(len(turns),2)
        self.assertTrue(row["attachment_fallback"])

    def test_local_prompt_preserves_task_and_uncertainty_format(self):
        body = "请比较两份文件。缺少依据时填「查不到」。\n【完成】"
        prefix,task = bundle.local_prompt(body).split("\n\n",1)
        self.assertEqual(task,body)
        self.assertIn("TXT",prefix)
        self.assertNotIn("工具",prefix)
        self.assertNotIn("待核",prefix)

    def test_direct_and_no_retry(self):
        turns,_ = self.simulate("local","")
        self.assertEqual(len(turns),1)
        self.assertIn("attachment",turns[0][1])
        for mode,text,state in [("auto","read ok","finished"),("reader","我只是一个语言模型","finished"),
                                ("auto","未挂载 ProjectReader","uncertain"),
                                ("auto","人机验证 HTTP 429 未挂载 ProjectReader","finished")]:
            turns,_ = self.simulate(mode,text,state)
            self.assertEqual(len(turns),1)
            self.assertNotIn("attachment",turns[0][1])

    @unittest.skipUnless(os.getenv("TEST_LOCAL_CHROME"),"offline Chrome")
    def test_browser_upload(self):
        async def run():
            async with headless.async_playwright() as pw:
                browser = await pw.chromium.launch(channel="chrome",headless=True)
                page = await browser.new_page()
                await page.set_content("""<uploader><input type=file accept=".txt"
                    onchange="document.body.appendChild(document.createElement('gem-attachment')).innerText=this.files[0].name"></uploader>
                    <button>Send</button>""")
                await headless.attach_sources(page,b"numbered source","about:blank","a"*24)
                self.assertEqual(await page.locator("input").evaluate("e=>e.files[0].text()"),"numbered source")
                with self.assertRaises(RuntimeError):
                    await headless.attach_sources(page,b"other","about:blank","b"*24)
                await browser.close()
        asyncio.run(run())
