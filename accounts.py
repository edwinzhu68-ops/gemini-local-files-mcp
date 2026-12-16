"""Dedicated Chrome profiles. No access to the user's everyday Chrome data."""
import os
import re
import subprocess
import sys
from pathlib import Path

import jobs

ROOT = jobs.DIR / "profiles"


def profile(name):
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,30}", name):
        raise ValueError("请用 1–31 位英文小写字母、数字、下划线或短横线命名，以字母或数字开头。")
    return ROOT / ("account-" + name)


def selected():
    path = jobs.DIR / "account.json"
    if path.exists():
        name = jobs.get(path)["account"]
        if name:
            profile(name)
        return name
    return "" if (jobs.DIR / "connected.json").exists() else "default"


def select(name):
    if name:
        profile(name)
    with jobs.exclusive("account"):
        jobs.save(jobs.DIR / "account.json", {"account": name})


def ready(window, ui):
    """Only inspect the dedicated, single-tab Gemini window after Google login."""
    tabs = 0
    document = None
    pending = [window]
    while pending:
        node = pending.pop()
        if node.ControlType == ui.ControlType.TabItemControl:
            tabs += 1
            if tabs > 1:
                return False
        if node.ControlType == ui.ControlType.DocumentControl:
            # Chrome also exposes URL-less accessibility documents for its own UI.
            value = node.GetValuePattern()
            if not value or not value.Value:
                continue
            if document is not None:
                return False
            document = node
        else:
            pending.extend(node.GetChildren())
    if document is None or tabs != 1:
        return False
    address = document.GetValuePattern()
    if not address or address.Value.split("?")[0].rstrip("/") != jobs.HOME:
        return False
    account = picker = False
    for node, _ in ui.WalkControl(document):
        if node.ControlType not in (ui.ControlType.ButtonControl, ui.ControlType.HyperlinkControl):
            continue
        label = node.Name.lower()
        account |= label.startswith(("google account", "google 账号", "google 帐号", "google 帳戶"))
        picker |= "open mode picker" in label or "打开模式选择器" in label
        if account and picker:
            return True
    return False


def login_window(handles, ui):
    """Ignore Chrome auxiliary windows without tabs, keep multi-window sessions open."""
    candidates = []
    for hwnd in handles:
        window = ui.ControlFromHandle(hwnd)
        if window and any(node.ControlType == ui.ControlType.TabItemControl
                          for node, _ in ui.WalkControl(window, includeTop=False)):
            candidates.append((hwnd, window))
    if len(candidates) == 1 and ready(candidates[0][1], ui):
        return candidates[0]
    return None, None


def wait_login(proc):
    import uiautomation as ui
    import win32gui
    import win32process
    from subprocess import TimeoutExpired

    with ui.UIAutomationInitializerInThread():
        previous = None
        while proc.poll() is None:
            try:
                proc.wait(timeout=1)
                return
            except TimeoutExpired:
                pass
            windows = []

            def collect(hwnd, _):
                if (win32process.GetWindowThreadProcessId(hwnd)[1] == proc.pid
                        and win32gui.IsWindowVisible(hwnd)
                        and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"):
                    windows.append(hwnd)

            try:
                win32gui.EnumWindows(collect, None)
                hwnd, window = login_window(windows, ui)
                if not window:
                    previous = None
                    continue
                if previous == hwnd and window.ProcessId == proc.pid and proc.poll() is None:
                    win32gui.PostMessage(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                    return
                previous = hwnd
            except Exception:
                # Chrome may rebuild its accessibility tree while navigating.
                previous = None


def login(name):
    folder = profile(name)
    folder.mkdir(parents=True, exist_ok=True)
    chrome = next((p for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
                   if (p := Path(os.environ.get(k, "")) / "Google/Chrome/Application/chrome.exe").is_file()), None)
    if not chrome:
        raise RuntimeError("找不到已安装的 Chrome。")
    with subprocess.Popen([str(chrome), f"--user-data-dir={folder}", "--no-first-run",
                           "--force-renderer-accessibility", "--no-default-browser-check",
                           "--disable-background-mode", jobs.HOME]) as proc:
        wait_login(proc)


if __name__ == "__main__":
    from headless import activate
    if "switch" in sys.argv:
        print("当前使用", selected() or "Chrome 扩展")
        print("已有账号", ", ".join(p.name[8:] for p in ROOT.glob("account-*")) or "无")
        name = input("输入已有或新账号代号（例如 work、home），输入 /chrome 恢复扩展：").strip().lower()
        if name == "/chrome":
            select("")
            print("新对话已切回扩展。")
            sys.exit()
        if not name:
            sys.exit()
    else:
        name = selected() or "default"
    profile(name)
    print(f"正在检查 {name}。请在专用窗口登录一个 Google 账号。进入 Gemini 后会尝试自动关闭，也可以手动关窗。")
    try:
        activate(name)
    except Exception as exc:
        print("未切换。", exc)
        sys.exit(1)
    print("已启用无头模式，当前账号代号", name)
