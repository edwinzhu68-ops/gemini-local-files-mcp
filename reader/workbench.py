"""Explicitly provisioned Git tasks. Remote clients never choose a repo or command."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time

from projects import Project, linked, decode, LIMIT

ROOT = Path(__file__).resolve().parent / ".runtime" / "tasks"
TREES = Path.home()/".codex"/"worktrees"
HIDDEN = getattr(subprocess,"CREATE_NO_WINDOW",0)


def git(root, *args):
    result = subprocess.run(["git","--literal-pathspecs","-c","core.hooksPath=NUL",
        "-c","core.fsmonitor=false","-C",str(root),*args],capture_output=True,
        env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")},
        creationflags=HIDDEN,timeout=120)
    if result.returncode:
        raise ValueError("Git operation failed")
    return result.stdout


def task_dir(name):
    if not re.fullmatch("[a-z][a-z0-9-]{0,39}",name):
        raise ValueError("Use a lowercase task name")
    return ROOT/name


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path,data):
    tmp = path.with_name(".write-"+secrets.token_hex(12))
    with tmp.open("xb") as stream:
        stream.write(data)
    tmp.replace(path)


def create(name, repo, paths, image=None):
    directory = task_dir(name)
    repo = Path(repo).resolve(strict=True)
    if image and not re.fullmatch(r"sha256:[a-f0-9]{64}",image):
        raise ValueError("Use the immutable ID of a local Python image")
    if not paths or len(paths)>50 or len(set(paths))!=len(paths):
        raise ValueError("Choose 1 to 50 distinct tracked text files")
    project = Project(repo, files=paths, git_access=False)
    if git(repo,"rev-parse","--show-prefix").strip():
        raise ValueError("Use a repository root")
    for name_in_repo in paths:
        if any(part.lower() in {"node_modules","__pycache__",".git"} for part in name_in_repo.split("/")):
            raise ValueError("Use source files only")
        project.path(name_in_repo)
        if git(repo,"ls-files","-z","--",name_in_repo) != name_in_repo.encode()+b"\0":
            raise ValueError("Use exact tracked paths")
    base = git(repo,"rev-parse","HEAD").decode().strip()
    branch = "codex/reader-"+name
    tree = TREES/("reader-"+name)/repo.name
    if tree.exists() or tree.parent.exists():
        raise ValueError("Task checkout already exists")
    directory.mkdir(parents=True,exist_ok=False)
    tree.parent.mkdir(parents=True)
    git(repo,"worktree","add","-b",branch,str(tree),base)
    project = Project(tree,files=paths,git_access=False)
    total = 0
    for path in paths:
        project.lines(path)
        total += project.path(path).stat().st_size
    if total>8_000_000:
        raise ValueError("Task exceeds 8 MB")
    spec = dict(tree=str(tree.resolve()),base=base,branch=branch,paths=paths,image=image,
                generation=secrets.token_hex(16))
    write(directory/"task.json",json.dumps(spec).encode())
    return tree


# Only explicitly selected text is sent on stdin. No mounts or host environment.
RUNNER = """import json,pathlib,sys,unittest
for path,text in json.load(sys.stdin).items():
 p=pathlib.Path(path)
 p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(text,encoding='utf8')
sys.path.insert(0,'/tmp')
suite=unittest.defaultTestLoader.discover('/tmp')
if not suite.countTestCases(): sys.exit(2)
sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful())
"""


class Task:
    def __init__(self,name):
        self.name = name
        self.directory = task_dir(name)
        self.spec = (self.directory/"task.json").read_bytes()
        spec = json.loads(self.spec)
        self.identity = digest(self.spec)
        self.paths = spec["paths"]
        self.tree = Path(spec["tree"])
        self.base = spec["base"]
        self.branch = spec["branch"]
        self.image = spec["image"]
        if self.tree.parent != TREES/("reader-"+name) or self.tree.resolve()!=self.tree:
            raise ValueError("Unexpected worktree")
        self.project = Project(self.tree,files=self.paths,git_access=False)
        self.lock = threading.RLock()
        self.job = {}
        self.stop = threading.Event()
        self.validate()

    def validate(self):
        if ((self.directory/"task.json").read_bytes()!=self.spec or
                (self.directory/"disabled").exists() or
                not (self.tree/".git").is_file() or linked(self.tree/".git") or
                self.tree.resolve()!=self.tree or
                git(self.tree,"branch","--show-current").decode().strip()!=self.branch or
                git(self.tree,"rev-parse","HEAD").decode().strip()!=self.base):
            raise ValueError("Task disabled or checkout changed")

    def data(self,path):
        if path not in self.paths:
            raise ValueError("File not selected")
        with self.project.path(path).open("rb") as stream:
            raw = stream.read(LIMIT+1)
        decode(raw)
        return raw

    def read(self,path,start,count):
        from projects import excerpt
        with self.lock:
            self.validate()
            raw = self.data(path)
            return dict(excerpt(decode(raw),start,count),sha256=digest(raw))

    def edit(self,path,sha256,old,new):
        with self.lock:
            self.validate()
            raw = self.data(path)
            text = raw.decode("utf-8-sig")
            if (digest(raw)!=sha256 or not old or old==new or "[已打码]" in new
                    or "\x00" in new or "\r" in old+new or len(old+new)>20000):
                raise ValueError("Stale or invalid edit")
            newline = "\r\n" if "\r\n" in text else "\n"
            target = old.replace("\n",newline)
            if text.count(target)!=1:
                raise ValueError("Old text must be unique")
            changed = text.replace(target,new.replace("\n",newline),1)
            updated = changed.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf8")
            if len(updated)>LIMIT:
                raise ValueError("File too large")
            backup = self.directory/(digest(raw)+".bak")
            if not backup.exists():
                write(backup,raw)
            if self.data(path)!=raw:
                raise ValueError("Concurrent edit")
            write(self.project.path(path),updated)
            return {"sha256":digest(updated)}

    def snapshot(self):
        files = {}
        size = 0
        for path in self.paths:
            data = self.data(path)
            size += len(data)
            if size>8_000_000:
                raise ValueError("Snapshot too large")
            files[path] = data.decode("utf-8-sig")
        return files

    def start(self):
        with self.lock:
            self.validate()
            if self.job.get("state")=="running":
                raise ValueError("Test already running")
            files = self.snapshot()
            self.stop.clear()
            self.job = dict(id=secrets.token_hex(12),state="running",
                            snapshot=digest(json.dumps(files).encode()))
            threading.Thread(target=self.run,args=(files,),daemon=True).start()
            return dict(self.job)

    def run(self,files):
        result = "passed"
        errors = []
        checked = 0
        try:
            for path,text in files.items():
                if self.stop.is_set():
                    break
                try:
                    if path.lower().endswith(".py"):
                        ast.parse(text)
                    elif path.lower().endswith(".json"):
                        json.loads(text)
                    else:
                        continue
                    checked += 1
                except (ValueError,SyntaxError,RecursionError) as exc:
                    errors.append(dict(path=path,line=getattr(exc,"lineno",None)))
            if errors:
                result = "failed"
            elif self.image and not self.stop.is_set():
                result = self.container(files)
            elif not checked:
                result = "no_supported_tests"
        except Exception:
            result = "runner_error"
        with self.lock:
            self.job.update(state="stopped" if self.stop.is_set() else result,
                syntax_checks=checked,errors=errors,runner="docker-unittest" if self.image else "syntax")

    def container(self,files):
        name = "reader-test-"+self.job["id"]
        args = ["docker","run","--rm","--pull=never","--name",name,"-i",
                "--network=none","--cap-drop=ALL","--security-opt=no-new-privileges",
                "--read-only","--memory=256m","--cpus=1","--pids-limit=64",
                "--user=65534:65534","--tmpfs=/tmp:rw,noexec,nosuid,size=32m",
                "-w","/tmp","--entrypoint=python",self.image,"-I","-B","-c",RUNNER]
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,creationflags=HIDDEN) as proc:
            body = json.dumps(files).encode()
            end = time.monotonic()+120
            try:
                while not self.stop.is_set() and time.monotonic()<end:
                    try:
                        proc.communicate(input=body,timeout=1)
                        return {0:"passed",1:"failed",2:"no_tests"}.get(proc.returncode,"runner_error")
                    except subprocess.TimeoutExpired:
                        body = None
                return "test_timeout"
            finally:
                if proc.poll() is None:
                    proc.kill()
                    subprocess.run(["docker","rm","-f",name],capture_output=True,
                                   timeout=10,creationflags=HIDDEN)

    def status(self,job_id,stop=False):
        with self.lock:
            self.validate()
            if job_id!=self.job.get("id"):
                raise ValueError("Unknown test job")
            if stop:
                self.stop.set()
            return dict(self.job)

    def export(self,report):
        with self.lock:
            self.validate()
            if len(report)>12000 or not report.strip() or self.job.get("state")=="running":
                raise ValueError("Report invalid or tests in progress")
            files = self.snapshot()
            if not self.job or self.job["snapshot"]!=digest(json.dumps(files).encode()):
                raise ValueError("Run checks on the current revision before exporting")
            patch = git(self.tree,"diff","--no-ext-diff","--no-textconv","--no-color",
                        self.base,"--",*self.paths)
            if not patch or self.snapshot()!=files:
                raise ValueError("Empty patch or concurrent edit")
            out = self.directory/("delivery-"+secrets.token_hex(6))
            out.mkdir()
            write(out/"patch.diff",patch)
            header = f"Base {self.base}\n\nChecks {json.dumps(self.job)}\n\n"
            write(out/"REPORT.md",(header+report).encode())
            return dict(delivery=out.name,patch_sha256=digest(patch),checks=self.job)


def attach(server,task):
    from mcp.types import ToolAnnotations
    import asyncio
    change = ToolAnnotations(readOnlyHint=False,destructiveHint=True,openWorldHint=False)
    read = ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False)

    @server.tool(annotations=read)
    async def task_files() -> dict:
        """List editable files in the single locally approved development task."""
        await asyncio.to_thread(task.validate)
        return dict(task=task.name,files=task.paths,base=task.base)

    @server.tool(annotations=read)
    async def task_read(path:str,start:int=1,count:int=500) -> dict:
        """Read a task file and get its SHA256 for task_edit."""
        return await asyncio.to_thread(task.read,path,start,count)

    @server.tool(annotations=change)
    async def task_edit(path:str,sha256:str,old:str,new:str) -> dict:
        """Replace one unique text fragment in the approved task checkout. Use LF."""
        return await asyncio.to_thread(task.edit,path,sha256,old,new)

    @server.tool(annotations=change)
    async def job_start() -> dict:
        """Check a snapshot. Python/JSON syntax only unless Docker unittest was enabled locally."""
        return await asyncio.to_thread(task.start)

    @server.tool(annotations=read)
    async def job_status(job_id:str) -> dict:
        """Get check status. Syntax checks do not prove functionality."""
        return await asyncio.to_thread(task.status,job_id)

    @server.tool(annotations=change)
    async def job_stop(job_id:str) -> dict:
        """Request cancellation of the current check."""
        return await asyncio.to_thread(task.status,job_id,True)

    @server.tool(annotations=change)
    async def task_export(report:str) -> dict:
        """Save patch.diff and REPORT.md locally for independent review. Never merges."""
        return await asyncio.to_thread(task.export,report)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("repo")
    parser.add_argument("paths",nargs="+")
    parser.add_argument("--image")
    args = parser.parse_args()
    print(create(args.name,args.repo,args.paths,args.image))
