import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from configure import Picker, commit, draft, include
from mcp.server.fastmcp.exceptions import ToolError
from projects import Project, excerpt
from service import build


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.src=self.root/"Assets"/"Scripts"
        self.src.mkdir(parents=True)
        (self.src/"Sample.cs").write_text("alpha\nbeta\ngamma",encoding="utf8")
        (self.src/"private.txt").write_text("private")
        (self.root/"hidden.cs").write_text("outside")
        self.item=draft(self.root)
        self.project=Project(**self.item)

    def test_read(self):
        name="Assets/Scripts/Sample.cs"
        self.assertEqual(self.project.names(),[name])
        self.assertEqual(self.project.search("ALPHA",True)["matches"][0]["line"],1)
        self.assertEqual(excerpt(self.project.lines(name),2,1)["next_line"],3)

    def test_boundaries(self):
        for name in ("../hidden.cs","hidden.cs","Assets/Scripts/private.txt","C:/x.cs",
                     "Assets/Scripts/Sample.cs:stream","Assets/Scripts/.git/config",
                     "Assets/Scripts/../Scripts/Sample.cs",r"Assets\Scripts\Sample.cs"):
            with self.subTest(name=name),self.assertRaises(ValueError):
                self.project.lines(name)
        os.link(self.root/"hidden.cs",self.src/"link.cs")
        self.assertNotIn("Assets/Scripts/link.cs", self.project.names())
        with self.assertRaises(ValueError):
            include(self.item,self.root.parent,".cs")

    def test_review_files(self):
        (self.src/"change.diff").write_text("+added")
        review = Project(self.src, {".":[".diff",".md"]}, git_access=False)
        self.assertEqual(review.names(),["change.diff"])
        self.assertEqual(review.lines("change.diff"),["+added"])
        with self.assertRaises(ValueError):
            review.history(1)

    def test_registered_worktrees(self):
        project = Project(self.root, {"Assets/Scripts":[".cs"]}, worktree_repo=self.src)
        for name in ("A","B","unregistered"):
            tree = self.root/name
            folder = tree/"Assets/Scripts"
            folder.mkdir(parents=True)
            (tree/".git").write_text("gitdir: test")
            (folder/"one.cs").write_text(name)
            (folder/"one.txt").write_text("outside")
            (tree/"other.cs").write_text("outside")
        def entries(*names):
            return "".join(f"worktree {self.root/n}\0\0" for n in names).encode()
        with patch.object(project,"git",return_value=entries("A","B")) as listing:
            self.assertEqual(project.scope()["worktrees"],["A","B"])
            self.assertEqual(project.lines("A/Assets/Scripts/one.cs"),["A"])
            self.assertEqual(project.search("one",worktree="B")["matches"],
                             [{"path":"B/Assets/Scripts/one.cs"}])
            for path in ("unregistered/Assets/Scripts/one.cs","A/other.cs",
                         "A/Assets/Scripts/one.txt","B/../A/Assets/Scripts/one.cs"):
                with self.assertRaises(ValueError):
                    project.lines(path)
            listing.return_value = entries("B")
            with self.assertRaises(ValueError):
                project.lines("A/Assets/Scripts/one.cs")

    def test_custom_folder(self):
        item=draft(self.src)
        include(item,self.src,".txt")
        self.assertEqual(Project(**item).names(),["private.txt"])
        with self.assertRaises(ValueError):
            include(item,self.src,".exe")

    def test_picker(self):
        window=tk.Tk()
        window.withdraw()
        try:
            chooser=Picker(window,{})
            with patch("configure.filedialog.askdirectory",return_value=str(self.root)), \
                 patch("configure.simpledialog.askstring",return_value="demo"):
                chooser.add()
            self.assertEqual(chooser.items["demo"]["folders"],{"Assets/Scripts":[".cs"]})
            other=self.root/"Docs"
            other.mkdir()
            with patch("configure.filedialog.askdirectory",return_value=str(other)), \
                 patch("configure.simpledialog.askstring",return_value=".md"):
                chooser.folder()
            self.assertIn("Docs",chooser.items["demo"]["folders"])
            chooser.scope.selection_set(1)
            chooser.drop()
            self.assertNotIn("Docs",chooser.items["demo"]["folders"])
            chooser.remove()
            self.assertFalse(chooser.items)
            self.assertTrue(self.src.exists())
        finally:
            window.destroy()

    def test_live_scope(self):
        cfg = self.root / "scope.json"
        cfg.write_text(json.dumps({"demo":self.item}))
        service = build(3001, "test", cfg)
        async def check():
            args = {"project":"demo", "path":"Assets/Scripts/private.txt"}
            async def denied():
                with self.assertRaises(ToolError):
                    await service.call_tool("read_file", args)
            await denied()
            include(self.item, self.src, ".txt")
            commit({"demo": self.item}, cfg)
            answer = await service.call_tool("read_file", args)
            self.assertEqual(json.loads(answer[0].text)["lines"], ["private"])
            cfg.write_text("{")
            await denied()
            commit({}, cfg)
            await denied()
            result = await service.call_tool("list_projects", {})
            self.assertEqual(json.loads(result[0].text), {})
            commit({"demo": self.item}, cfg)
            await service.call_tool("read_file", args)
            cfg.unlink()
            await denied()
        with patch("configure.RUN", self.root):
            asyncio.run(check())

    def test_direct_read(self):
        project = Project(self.root, folders={".":[".cs"]})
        (self.root/"Temp").mkdir()
        (self.root/"Temp"/"skip.cs").write_text("private")
        with patch.object(project, "names", side_effect=AssertionError):
            self.assertEqual(project.lines("Assets/Scripts/Sample.cs")[0], "alpha")
            with self.assertRaises(ValueError):
                project.lines("Temp/skip.cs")
        self.assertEqual(len(excerpt(["a"]*1001,1,1000)["lines"]),1000)
        with self.assertRaises(ValueError):
            excerpt(["a"]*1001,1,1001)

    def test_batch_ranges(self):
        name = "Assets/Scripts/Sample.cs"
        other = "Assets/Scripts/More.cs"
        lines = [str(i)+"x"*90 for i in range(1000)]
        (self.root/other).write_text("\n".join(lines),encoding="utf8")
        query = f"{name}:2:1|{other}:1:1000|{name}:1:2"
        output = []
        while query:
            data = self.project.read_ranges(query)
            self.assertTrue(data["sections"])
            output.extend(l for part in data["sections"] for l in part["lines"])
            query = data["remaining"]
            self.assertLessEqual(len(output),1003)
        self.assertEqual(output,["beta"]+lines+["alpha","beta"])
        for bad in ("outside.cs:1:2","Assets/Scripts/private.txt:1:1","../x.cs:1:1",
                    name+":0:3",name+":1:1001","|".join([name+":1:1"]*8)):
            with self.assertRaises(ValueError):
                self.project.read_ranges(name+":1:1|"+bad)

    def test_tools(self):
        cfg=self.root/"test.json"
        cfg.write_text(json.dumps({"demo":self.item}))
        service=build(3001,"test",cfg)
        async def check():
            tools=await service.list_tools()
            self.assertEqual({t.name for t in tools},{"list_projects","read_file","find_files",
                                                    "read_files","search_text","git_history","git_diff"})
            self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
            result=await service.call_tool("read_file",{"project":"demo","path":"Assets/Scripts/Sample.cs"})
            self.assertEqual(json.loads(result[0].text)["lines"][1],"beta")
            result=await service.call_tool("read_files",{"project":"demo","ranges":"Assets/Scripts/Sample.cs:2:1"})
            self.assertEqual(json.loads(result[0].text)["sections"][0]["lines"],["beta"])
        asyncio.run(check())


if __name__=="__main__":
    unittest.main()
