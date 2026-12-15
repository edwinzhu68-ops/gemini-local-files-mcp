"""One-shot local folder picker. This module is never imported by the MCP server."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from projects import Project, SUFFIXES
from launch import BASE, RUN, alive

CONFIG=BASE/"local.json"


def draft(folder):
    root=Path(folder).resolve(strict=True)
    if not root.is_dir() or root.parent == root or root.drive.startswith("\\\\"):
        raise ValueError("请选择本机项目文件夹，不支持整个磁盘和网络路径。")
    item={"root":root.as_posix(),"folders":{},"files":[]}
    for name in ("Assets/Game/Scripts","Assets/Scripts"):
        if (root/name).is_dir():
            item["folders"][name]=[".cs"]
            break
    version="ProjectSettings/ProjectVersion.txt"
    if (root/version).is_file():
        item["files"].append(version)
    if (root/".git").exists() and shutil.which("git"):
        p=subprocess.run(["git","-C",str(root),"branch","--show-current"],timeout=8,
                         capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if p.returncode==0 and p.stdout.strip():
            item["branch"]=p.stdout.decode().strip()
    return item


def include(item, folder, extensions):
    root=Path(item["root"]).resolve(strict=True)
    path=Path(folder)
    rel=path.relative_to(root).as_posix()
    if path.resolve(strict=True)!=path or not path.is_dir():
        raise ValueError("不能选择链接或联接目录。")
    exts=sorted(set(s.lower() for s in re.split(r"[\s,，]+",extensions.strip()) if s))
    if not exts or not set(exts)<=SUFFIXES:
        raise ValueError("扩展名无效，请包含前面的点。")
    item["folders"][rel]=exts


def commit(items, dest=CONFIG):
    if alive():
        raise ValueError("服务正在运行。请先执行 bridge.cmd stop，再保存。")
    for key,item in items.items():
        if not re.fullmatch(r"[\w-]{1,40}",key):
            raise ValueError("项目名应为 1 至 40 个汉字、字母、数字、下划线或短横线。")
        Project(**item).active()
    if dest.exists():
        shutil.copyfile(dest,RUN/"previous-config.json")
    tmp=RUN/"pending.json"
    tmp.write_text(json.dumps(items,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    tmp.replace(dest)


class Picker:
    def __init__(self,window,items):
        self.items=items
        self.win=window
        window.title("Gemini Local MCP  ·  选择共享目录")
        window.geometry("860x525")
        window.minsize(730,460)
        pane=ttk.Frame(window,padding=18)
        pane.pack(fill="both",expand=True)
        ttk.Label(pane,text="选择 Gemini 可以读取的文件",font=("Microsoft YaHei UI",15,"bold")).pack(anchor="w")
        ttk.Label(pane,text="添加项目后，选中左侧项目，再添加允许读取的目录。右侧列出实际范围，移除只改配置。").pack(anchor="w",pady=8)
        tables=ttk.Frame(pane)
        tables.pack(fill="both",expand=True)
        left=ttk.Frame(tables)
        left.pack(side="left",fill="y",padx=(0,14))
        right=ttk.Frame(tables)
        right.pack(side="left",fill="both",expand=True)
        self.projects=tk.Listbox(left,width=22,exportselection=False,font=("Microsoft YaHei UI",10))
        self.projects.pack(fill="both",expand=True)
        self.projects.bind("<<ListboxSelect>>",lambda e:self.refresh())
        self.location=ttk.Label(right,text="",wraplength=510)
        self.location.pack(anchor="w",pady=(0,6))
        self.scope=tk.Listbox(right,exportselection=False,font=("Microsoft YaHei UI",10))
        self.scope.pack(fill="both",expand=True)
        for parent,buttons in [(left,[("添加项目",self.add),("移除项目",self.remove)]),
                               (right,[("添加目录",self.folder),("移除所选范围",self.drop),("预览文件清单",self.preview)])]:
            bar=ttk.Frame(parent)
            bar.pack(fill="x",pady=8)
            for label,func in buttons:
                ttk.Button(bar,text=label,command=lambda f=func:self.invoke(f)).pack(side="left",padx=(0,5))
        ttk.Label(pane,text="允许访问所列目录的子目录和相应 Git 历史。开启 HTTPS 后，持完整链接者也可读。请排除隐私和密钥。",wraplength=730).pack(anchor="w",pady=6)
        ttk.Button(pane,text="保存并关闭",command=lambda:self.invoke(self.save)).pack(side="right")
        ttk.Button(pane,text="取消",command=window.destroy).pack(side="right",padx=8)
        self.populate()

    def invoke(self,func):
        try:
            func()
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            messagebox.showerror("无法完成",str(error),parent=self.win)

    def populate(self):
        self.projects.delete(0,"end")
        for name in self.items:
            self.projects.insert("end",name)
        if self.items:
            self.projects.selection_set("end")
            self.projects.see("end")
        self.refresh()

    def key(self):
        if not self.projects.curselection():
            raise ValueError("请先选择一个项目。")
        return self.projects.get(self.projects.curselection()[0])

    def refresh(self):
        self.scope.delete(0,"end")
        self.location.configure(text="请添加项目")
        self.rows=[]
        if not self.projects.curselection():
            return
        item=self.items[self.key()]
        self.location.configure(text=item["root"]+"   "+item.get("branch",""))
        for path,exts in item["folders"].items():
            self.rows.append(("folders",path))
            self.scope.insert("end",("整个所选项目" if path=="." else path)+"    "+", ".join(exts))
        for path in item.get("files",[]):
            self.rows.append(("files",path))
            self.scope.insert("end","单个文件    "+path)

    def add(self):
        path=filedialog.askdirectory(title="选择项目根目录",mustexist=True,parent=self.win)
        if not path:
            return
        item=draft(path)
        key=simpledialog.askstring("项目名称","给 Gemini 使用的项目名",initialvalue=re.sub(r"[^\w-]","_",Path(path).name)[:40],parent=self.win)
        if not key:
            return
        if key in self.items or not re.fullmatch(r"[\w-]{1,40}",key):
            raise ValueError("请使用未重复的项目名，只包含汉字、字母、数字、下划线或短横线。")
        if not item["folders"]:
            if not self.choose_extensions(item,path):
                return
        self.items[key]=item
        self.populate()

    def choose_extensions(self,item,path):
        value=simpledialog.askstring("选择文本类型","读取所选目录及其子目录。多个扩展名用空格分隔。\n支持 "+" ".join(sorted(SUFFIXES)),initialvalue=".cs",parent=self.win)
        if not value:
            return False
        include(item,path,value)
        return True

    def folder(self):
        item=self.items[self.key()]
        path=filedialog.askdirectory(title="选择项目内允许读取的子目录",mustexist=True,initialdir=item["root"],parent=self.win)
        if path:
            self.choose_extensions(item,path)
            self.refresh()

    def remove(self):
        self.items.pop(self.key())
        self.populate()

    def drop(self):
        if not self.scope.curselection():
            return
        item=self.items[self.key()]
        kind,path=self.rows[self.scope.curselection()[0]]
        if kind=="files":
            item[kind].remove(path)
        else:
            item[kind].pop(path)
        self.refresh()

    def preview(self):
        names=Project(**self.items[self.key()]).names()
        win=tk.Toplevel(self.win)
        win.title(f"可读文件 · {len(names)} 项")
        box=tk.Listbox(win,width=98,height=25)
        scroll=ttk.Scrollbar(win,command=box.yview)
        scroll.pack(side="right",fill="y")
        box.config(yscrollcommand=scroll.set)
        box.pack(fill="both",expand=True)
        for path in names:
            box.insert("end",path)

    def save(self):
        commit(self.items)
        self.win.destroy()


if __name__=="__main__":
    root=tk.Tk()
    Picker(root,json.loads(CONFIG.read_text(encoding="utf-8-sig")) if CONFIG.exists() else {})
    root.mainloop()
