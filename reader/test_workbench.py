import asyncio
import json
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from starlette.testclient import TestClient

from pairing import Pairing
from service import build
import workbench as wb


class WorkbenchTests(unittest.TestCase):
    def test_unittest_runner_with_synthetic_input(self):
        # Only this hardcoded fixture runs here. Never run user task code on the host.
        with TemporaryDirectory() as tmp:
            source = wb.RUNNER.replace("'/tmp'",repr(tmp))
            for value,expected in ((1,0),(2,1)):
                files = {"test_demo.py":"import unittest\nclass TestDemo(unittest.TestCase):\n"
                         f"    def test_add(self): self.assertEqual({value},1)\n"}
                proc = subprocess.run([sys.executable,"-I","-B","-c",source],input=json.dumps(files),
                                      cwd=tmp,text=True,capture_output=True,timeout=20)
                self.assertEqual(proc.returncode,expected,proc.stderr)
                self.assertIn("Ran 1 test",proc.stderr)

    def test_delivery(self):
        name = "check-"+secrets.token_hex(5)
        with TemporaryDirectory() as tmp, patch.object(wb,"ROOT",Path(tmp)/"tasks"):
            repo = Path(tmp)/"sample"
            repo.mkdir()
            wb.git(repo,"init","-b","main")
            (repo/"example.py").write_bytes(b"value = 5\n")
            (repo/"other.py").write_bytes(b"other = True\n")
            wb.git(repo,"add","--","example.py","other.py")
            wb.git(repo,"-c","user.name=Test","-c","user.email=test@example.invalid",
                   "-c","commit.gpgSign=false","commit","-m","fixture")
            tree = wb.create(name,repo,["example.py"])
            try:
                spec = dict(hostname="reader.example.test",redirects=["https://example.test/oauth"])
                cfg = Path(tmp)/"local.json"
                cfg.write_text("{}")
                reader = Pairing(spec,tmp)
                self.assertIsNone(reader.work)
                with self.assertRaises(ValueError):
                    Pairing(dict(spec,writer_only=True),tmp)
                combined = Pairing(dict(spec,task=name),tmp)
                provider = Pairing(dict(spec,task=name,writer_only=True),tmp)
                self.assertNotEqual(combined.db,provider.db)
                self.assertNotEqual(reader.db,provider.db)
                task = provider.work
                service = build(8787,"",cfg,pairing=provider)
                with TestClient(service.streamable_http_app(),base_url="http://127.0.0.1:8787") as client:
                    def request(token,path,sha):
                        return client.post("/mcp",headers={"Authorization":"Bearer "+token,
                            "Accept":"application/json, text/event-stream"},
                            json=dict(jsonrpc="2.0",id=1,method="tools/call",
                                      params=dict(name="task_edit",arguments=dict(
                                          path=path,sha256=sha,old="5",new="6"))))
                    sha = task.read("example.py",1,1)["sha256"]
                    self.assertEqual(request(reader.issue("viewer").access_token,"example.py",sha).status_code,401)
                    token = provider.issue("developer").access_token
                    self.assertTrue(request(token,"other.py",sha).json()["result"]["isError"])
                    self.assertFalse(request(token,"example.py",sha).json()["result"]["isError"])
                    self.assertEqual((tree/"example.py").read_text(),"value = 6\n")
                    self.assertEqual((repo/"example.py").read_text(),"value = 5\n")
                    task.edit("example.py",task.read("example.py",1,1)["sha256"],"6","5")
                    provider.reset()
                    self.assertEqual(request(token,"example.py",sha).status_code,401)
                async def run():
                    tools = await service.list_tools()
                    self.assertEqual(service.name,"ProjectWriter")
                    self.assertEqual({t.name for t in tools},{"task_files","task_read","task_edit",
                        "job_start","job_status","job_stop","task_export"})
                    mixed = build(8787,"",cfg,pairing=combined)
                    self.assertEqual(len(await mixed.list_tools()),14)
                    self.assertTrue({"job_start","task_edit","task_export"} <= {t.name for t in tools})
                    self.assertFalse(next(t for t in tools if t.name=="task_edit").annotations.readOnlyHint)
                    data = await service.call_tool("task_read",dict(path="example.py"))
                    sha = json.loads(data[0].text)["sha256"]
                    for path in ("other.py","../example.py",".git"):
                        with self.assertRaises(ValueError):
                            task.edit(path,sha,"5","6")
                    task.edit("example.py",sha,"5","(")
                    with self.assertRaises(ValueError):
                        task.edit("example.py",sha,"(","7")
                    self.assertEqual(self.wait(task),"failed")
                    sha = task.read("example.py",1,1)["sha256"]
                    task.edit("example.py",sha,"(","7")
                    with self.assertRaises(ValueError):
                        task.export("stale")
                    self.assertEqual(self.wait(task),"passed")
                    delivery = task.export("example changed")
                    out = task.directory/delivery["delivery"]
                    self.assertTrue((out/"REPORT.md").exists())
                    wb.git(repo,"apply","--check",str(out/"patch.diff"))
                    self.assertEqual((repo/"example.py").read_bytes(),b"value = 5\n")
                    self.assertEqual((tree/"example.py").read_text(),"value = 7\n")
                    self.assertEqual(wb.git(repo,"status","--porcelain"),b"")
                    (task.directory/"disabled").touch()
                    with self.assertRaises(ValueError):
                        task.read("example.py",1,1)
                asyncio.run(run())
            finally:
                if tree.resolve().parent == wb.TREES/("reader-"+name):
                    wb.git(repo,"worktree","remove","--force",str(tree))
                    tree.parent.rmdir()

    def wait(self,task):
        token = task.start()["id"]
        for _ in range(100):
            status = task.status(token)
            if status["state"]!="running":
                return status["state"]
            time.sleep(.01)
        self.fail("test worker stalled")
