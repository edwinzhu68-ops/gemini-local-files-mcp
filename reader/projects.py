"""Shared file and Git scope for trusted, local Windows projects."""
import difflib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import time

LIMIT = 4_000_000
SKIP_DIRS = {"node_modules","library","temp","obj","__pycache__"}
SUFFIXES = {".cs", ".gd", ".lua", ".ts", ".js", ".py", ".cpp", ".h",
            ".txt", ".md", ".diff", ".json", ".csv", ".tsv", ".cfg", ".tres", ".shader", ".hlsl", ".gdshader"}


def relative(name):
    if not isinstance(name, str) or not name or len(name) > 500 or any(
        ch in name for ch in '\\:*?"<>|'
    ):
        raise ValueError("Invalid relative path")
    for part in name.split("/"):
        if (not part or part.startswith(".") or part.endswith((" ", "."))
                or any(ord(c) < 32 for c in part) or PurePosixPath(part).is_absolute()
                or part.split(".")[0].upper() in {"CON","PRN","AUX","NUL","CONIN$","CONOUT$"}
                or re.fullmatch(r"(?i)(com|lpt)[0-9¹²³]",part.split(".")[0])):
            raise ValueError("Invalid path component")
    return name


def linked(path):
    return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


READ_BUDGET = 48000


def excerpt(rows, start, count, budget=READ_BUDGET):
    if not 1 <= start <= max(len(rows),1) or not 1 <= count <= 1000:
        raise ValueError("Invalid line range")
    output = []
    for line in rows[start-1:start-1+count]:
        if len(line) > 3000:
            line = line[:3000] + " [line truncated]"
        if budget < len(line)+1:
            break
        output.append(line)
        budget -= len(line)+1
    next_line = start + len(output)
    return {"start": start, "total_lines": len(rows), "lines": output,
            "next_line": next_line if next_line <= len(rows) else None}


class Project:
    def __init__(self, root, folders=None, files=None, branch=None, worktree_repo=None, git_access=True):
        path = Path(root)
        if not path.is_absolute() or path.drive.startswith("\\\\"):
            raise ValueError("Use an absolute local directory")
        self.root = path.resolve(strict=True)
        self.branch = branch
        self.repo = None
        self.git_access = git_access
        if worktree_repo is not None:
            repo = Path(worktree_repo)
            if (not repo.is_absolute() or repo.drive.startswith("\\\\") or not repo.is_dir()
                    or branch or files):
                raise ValueError("Use a local worktree repository and folder rules only")
            self.repo = repo.resolve(strict=True)
            self.git_access = False
        if not self.root.is_dir() or self.root.parent == self.root:
            raise ValueError("Expected a project folder")
        self.folders = {}
        self.files = set()
        for name, extensions in (folders or {}).items():
            if not extensions or not set(extensions) <= SUFFIXES:
                raise ValueError("Invalid extensions")
            if self.repo:
                relative(name)
            elif not self.folder(name).is_dir():
                raise ValueError("Missing folder")
            self.folders[name] = set(extensions)
        for name in files or []:
            if Path(relative(name)).suffix.lower() not in SUFFIXES:
                raise ValueError("Invalid file extension")
            if not self.checked(name).is_file():
                raise ValueError("Missing file")
            self.files.add(name)
        if not self.files and not self.folders:
            raise ValueError("Empty scope")

    def folder(self, name):
        return self.root if name == "." else self.checked(name)

    def checked(self, name):
        p = self.root
        for part in relative(name).split("/"):
            p = p / part
            if linked(p):
                raise ValueError("Links are not allowed")
        resolved = p.resolve(strict=True)
        if not resolved.is_relative_to(self.root) or resolved != p:
            raise ValueError("Invalid canonical path")
        return p

    def scope(self):
        info = {"branch": self.branch, "folders": {k: sorted(v) for k,v in self.folders.items()},
                "files": sorted(self.files), "git_access": self.git_access}
        if self.repo:
            info["worktrees"] = list(self.trees())
            info["path_format"] = "<worktree>/<folder>/<file>"
        return info

    def trees(self):
        entries = self.git("worktree", "list", "--porcelain", "-z", cwd=self.repo)
        for entry in entries.decode("utf8").split("\0"):
            if not entry.startswith("worktree "):
                continue
            tree = Path(entry[9:])
            if tree.parent != self.root or not tree.is_dir():
                continue
            try:
                self.checked(tree.name)
                marker = tree / ".git"
                if marker.is_file() and not linked(marker):
                    yield tree.name
            except (OSError, ValueError):
                continue

    def allowed_folders(self, tree=None):
        if not self.repo:
            yield from self.folders.items()
            return
        for name in self.trees():
            if tree is not None and name != tree:
                continue
            for folder, exts in self.folders.items():
                prefix = name + "/" + folder
                try:
                    if self.checked(prefix).is_dir():
                        yield prefix, exts
                except (OSError, ValueError):
                    continue

    def names(self, tree=None, directory=""):
        # Prune from authorized roots. Never use an untrusted path as a walk root.
        prefix = relative(directory) + "/" if directory else ""
        if prefix and tree:
            prefix = tree + "/" + prefix
        found = {name for name in self.files if name.startswith(prefix)}
        for folder, exts in self.allowed_folders(tree):
            root = "" if folder == "." else folder + "/"
            if not (prefix.startswith(root) or root.startswith(prefix)):
                continue
            for base, dirs, files in os.walk(self.folder(folder)):
                if prefix:
                    here = Path(base).relative_to(self.root).as_posix()
                    here = "" if here == "." else here + "/"
                    if not here.startswith(prefix):
                        dirs[:] = [d for d in dirs if prefix.startswith(here+d+"/")
                                   and d.lower() not in SKIP_DIRS and not linked(Path(base,d))]
                        continue
                dirs[:] = [d for d in dirs if not d.startswith(".") and
                           d.lower() not in SKIP_DIRS
                           and not linked(Path(base,d))]
                for f in files:
                    if not f.startswith(".") and Path(f).suffix.lower() in exts:
                        p = Path(base,f)
                        if p != Path(__file__).parent/"local.json" and not linked(p) and p.lstat().st_nlink == 1:
                            found.add(p.relative_to(self.root).as_posix())
        return sorted(found)

    def path(self, name):
        # Match the actual spelling, never a Windows short name or a pathspec.
        relative(name)
        if name in self.files:
            path = self.checked(name)
            if not path.is_file() or path.lstat().st_nlink != 1:
                raise ValueError("Expected a regular file without hard links")
            return path
        for folder, exts in self.allowed_folders(name.split("/")[0]):
            prefix = "" if folder == "." else folder + "/"
            if not name.startswith(prefix) or Path(name).suffix.lower() not in exts:
                continue
            parts = name[len(prefix):].split("/")
            if any(part.lower() in SKIP_DIRS for part in parts[:-1]):
                continue
            parent = self.folder(folder)
            for part in parts:
                if part not in os.listdir(parent):
                    raise ValueError("File outside configured scope")
                parent = parent / part
                if linked(parent):
                    raise ValueError("Links are not allowed")
            if (parent != Path(__file__).parent/"local.json" and parent.is_file()
                    and parent.lstat().st_nlink == 1):
                return self.checked(name)
        raise ValueError("File outside configured scope")

    def lines(self, name, indexed=False):
        path = self.checked(name) if indexed else self.path(name)
        with path.open("rb") as stream:
            s = os.fstat(stream.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_size > LIMIT:
                raise ValueError("Not a small regular file")
            data = stream.read(LIMIT+1)
        return decode(data)

    def read_ranges(self, ranges):
        parts = ranges.split("|")
        if not 1 <= len(parts) <= 8:
            raise ValueError("Expected 1 to 8 ranges")
        requested = []
        for spec in parts:
            name, span = spec.strip().split(":", 1)
            match = re.fullmatch(r"([1-9][0-9]{0,6})([-:])([1-9][0-9]{0,6})", span)
            if not match:
                raise ValueError("Invalid range")
            start, value = int(match[1]), int(match[3])
            count = value-start+1 if match[2] == "-" else value
            if not 1 <= count <= 1000:
                raise ValueError("Invalid range")
            requested.append((relative(name), start, count))
        # Validate every path, including any deferred by the response budget.
        for name in dict.fromkeys(item[0] for item in requested):
            self.path(name)
        budget = READ_BUDGET
        results = []
        remaining = []
        last_name = None
        for index, (name, start, count) in enumerate(requested):
            if budget < 3100:
                remaining.extend(parts[index:])
                break
            if name != last_name:
                rows = self.lines(name, indexed=True)
                last_name = name
            section = excerpt(rows, start, count, budget)
            results.append(dict(section, path=name))
            budget -= sum(len(line)+1 for line in section["lines"])
            left = count-len(section["lines"])
            if left and section["next_line"]:
                remaining.append(f"{name}:{section['next_line']}:{left}")
        return {"sections":results, "remaining":"|".join(remaining)}

    def search(self, term, content=False, offset=0, worktree=None, directory="", cursor=0):
        if self.repo and worktree is None:
            raise ValueError("Select a worktree from list_projects")
        if worktree is not None and (not self.repo or "/" in relative(worktree)):
            raise ValueError("Invalid worktree")
        term = term.strip().casefold()
        if (not term and content) or len(term)>128 or not 0<=offset<=100000:
            raise ValueError("Invalid search")
        if cursor < 0 or (cursor and not content):
            raise ValueError("Invalid search cursor")
        hits, skipped, seen = [], 0, 0
        deadline = time.monotonic() + 7
        for index, name in enumerate(self.names(worktree, directory)):
            if index < cursor:
                continue
            # Resume at a file boundary. Never carry file contents or permissions
            # across calls. An empty partial page does not mean "not found".
            if content and index > cursor and time.monotonic() >= deadline:
                return {"matches":hits, "next_cursor":index, "next_offset":max(0,offset-seen),
                        "partial":True, "skipped":skipped,
                        "continue":"Repeat with cursor=next_cursor and offset=next_offset. Search incomplete."}
            if not content:
                rows = [name]
            else:
                try:
                    rows = self.lines(name,indexed=True)
                except (ValueError,OSError):
                    skipped += 1
                    continue
            for i, line in enumerate(rows,1):
                if term not in line.casefold():
                    continue
                seen += 1
                if seen <= offset:
                    continue
                if len(hits)==20:
                    page = {"matches": hits,"next_offset": offset+20,"skipped": skipped}
                    if cursor:
                        page["next_cursor"] = cursor
                    return page
                hit = {"path": name}
                if content:
                    hit.update(line=i, text=line[:240])
                hits.append(hit)
        return {"matches": hits,"next_offset": None,"skipped": skipped}

    def git(self, *args, data=b"", cwd=None):
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",GIT_NO_LAZY_FETCH="1")
        result = subprocess.run(
            ["git","--no-pager","--literal-pathspecs","-c","core.fsmonitor=false",
             "-c","core.quotePath=false","-C",str(cwd or self.root),*args],
            input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env=env,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise ValueError("Git query failed")
        return result.stdout

    def git_root(self):
        if not self.git_access:
            raise ValueError("Git history disabled")
        if self.git("rev-parse","--show-prefix").strip():
            raise ValueError("Configure the repository root")

    def active(self):
        if self.branch and self.git("branch","--show-current").decode().strip()!=self.branch:
            raise ValueError("Unexpected branch")
        return self

    def history(self, count, path=""):
        if not 1<=count<=20:
            raise ValueError("Invalid count")
        self.git_root()
        if path:
            self.path(path)
        names = [path] if path else self.names()
        if not names:
            return []
        data = ("--\n"+"\n".join(relative(n) for n in names)+"\n").encode()
        raw = self.git("log","--no-show-signature",f"-{count}",
                       "--format=%H%x09%cs%x09%s","--stdin",data=data)
        return [row[:350] for row in raw.decode("utf-8","replace").splitlines()]

    def blob(self, rev, path):
        if not re.fullmatch(r"HEAD|[0-9a-fA-F]{7,64}", rev):
            raise ValueError("Use HEAD or commit hash")
        commit = self.git("rev-parse","--verify",rev+"^{commit}").strip().decode()
        self.git("merge-base","--is-ancestor",commit,"HEAD")
        entry = self.git("ls-tree","-z",commit,"--",path)
        if not entry:
            return []
        meta, name = entry.rstrip(b"\0").split(b"\t",1)
        mode, kind, oid = meta.split()
        if name.decode()!=path or mode not in (b"100644",b"100755") or kind!=b"blob":
            raise ValueError("Not a regular blob")
        if int(self.git("cat-file","-s",oid.decode()))>LIMIT:
            raise ValueError("Oversized blob")
        return decode(self.git("cat-file","blob",oid.decode()))

    def diff(self, path, base, target, start):
        self.path(path)
        self.git_root()
        old = self.blob(base,path)
        new = self.lines(path) if target=="WORKTREE" else self.blob(target,path)
        if max(len(old),len(new))>40000:
            raise ValueError("Too many lines for comparison")
        rows = list(difflib.unified_diff(old,new,base,target,lineterm=""))
        return excerpt(rows,start,150,14000)


def decode(data):
    if len(data)>LIMIT or b"\0" in data:
        raise ValueError("Invalid text")
    return data.decode("utf-8-sig").splitlines()


def load(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or not all(re.fullmatch(r"[\w-]{1,40}",key) for key in raw):
        raise ValueError("Invalid project names")
    return {name: Project(**cfg) for name,cfg in raw.items()}
