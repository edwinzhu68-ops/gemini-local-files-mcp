"""Windows-only process supervisor. No shell expansion of project or MCP input."""
from pathlib import Path
import json
import logging
import msvcrt
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time

BASE = Path(__file__).resolve().parent
os.chdir(BASE)
RUN = BASE / ".runtime"
RUN.mkdir(exist_ok=True)
STATE = RUN / "state.json"
STOP = RUN / "stop"
LOG = RUN / "calls.log"
HIDDEN = dict(creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
LOCK = RUN / "daemon.lock"


def lock():
    file = LOCK.open("a+b")
    file.seek(0)
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        return file
    except OSError:
        file.close()
        return None


def alive():
    f = lock()
    if f is None:
        return True
    f.close()
    return False


def save(status, **info):
    tmp = RUN / "state.tmp"
    tmp.write_text(json.dumps(dict(status=status, **info)),encoding="utf8")
    tmp.replace(STATE)


def state():
    return json.loads(STATE.read_text(encoding="utf8")) if STATE.exists() else {}


def record_overload(record):
    # Uvicorn rejects excess connections before the MCP app can log a call.
    # Record only the event, never the request URL or the secret path.
    if record.msg == "Exceeded concurrency limit.":
        try:
            with LOG.open("a", encoding="utf-8") as out:
                print(time.strftime("%Y-%m-%dT%H:%M:%S"), "connection_limit - 503", file=out)
        except OSError:
            pass
    return record.levelno >= logging.CRITICAL


def tunnel_config(fixed, port, credentials, tunnel):
    return {"tunnel":tunnel,"credentials-file":str(credentials),
            "ingress":[{"hostname":fixed["hostname"],"service":f"http://127.0.0.1:{port}",
                        "originRequest":{"httpHostHeader":f"127.0.0.1:{port}"}},
                       {"service":"http_status:404"}]}


def serve(mode):
    guard = lock()
    if not guard:
        return
    child = None
    failure = None
    try:
        save("starting")
        import uvicorn
        from service import build
        key = secrets.token_urlsafe(32)
        sock = socket.socket()
        pairing = None
        if mode == "fixed":
            from pairing import Pairing, fixed_config
            fixed = fixed_config()
            pairing = Pairing(fixed, RUN)
        sock.bind(("127.0.0.1",fixed["port"] if pairing else 0))
        port = sock.getsockname()[1]
        app = build(port,key,log=LOG,pairing=pairing).streamable_http_app()
        # Idle keep-alive connections count too. Leave room for concurrent tool discovery.
        server = uvicorn.Server(uvicorn.Config(app,access_log=False,log_level="warning",
                                               limit_concurrency=32,timeout_graceful_shutdown=5))
        logging.getLogger("uvicorn.error").addFilter(record_overload)
        worker = threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        worker.start()
        while not server.started:
            if not worker.is_alive():
                raise RuntimeError("MCP startup failed")
            time.sleep(.1)
        local = f"http://127.0.0.1:{port}"
        endpoint = "/mcp" if pairing else f"/{key}/mcp"
        if mode in ("share","fixed"):
            exe = shutil.which("cloudflared.exe")
            if not exe:
                raise RuntimeError("Install cloudflared and reopen CMD")
            save("requesting HTTPS")
            command = [exe,"tunnel","--no-autoupdate"]
            if pairing:
                import uuid
                tunnel = str(uuid.UUID(fixed["tunnel"]))
                credentials = Path.home()/".cloudflared"/(tunnel+".json")
                if not credentials.is_file():
                    raise RuntimeError("Missing dedicated named tunnel credentials")
                config = RUN/"fixed.yml"
                config.write_text(json.dumps(tunnel_config(fixed,port,credentials,tunnel)),encoding="utf8")
                command += ["--config",str(config),"run",tunnel]
            else:
                command += ["--http-host-header",f"127.0.0.1:{port}","--url",local]
            child = subprocess.Popen(command,
                                     stdout=subprocess.PIPE,stderr=subprocess.STDOUT,**HIDDEN)
            info = {"url":pairing.origin} if pairing else {}
            def track():
                for line in child.stdout:
                    match = re.search(rb"https://[a-z0-9-]+\.trycloudflare\.com\b",line)
                    if match and not pairing:
                        info["url"] = match[0].decode()
                    if b"Registered tunnel connection" in line:
                        info["registered"]=True
                    if b"429" in line and b"status" in line:
                        info["limited"]=True
            threading.Thread(target=track,daemon=True).start()
            deadline = time.monotonic()+65
            while not (info.get("url") and info.get("registered")):
                if STOP.exists():
                    return
                if child.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError("Cloudflare 429; wait before trying again" if info.get("limited")
                                       else "Cloudflare quick tunnel unavailable")
                time.sleep(.25)
            save("shared", local=local+endpoint, url=info["url"]+endpoint)
        else:
            save("local",local=local+endpoint)
        while not STOP.exists():
            if child and child.poll() is not None:
                raise RuntimeError("HTTPS tunnel exited")
            if not worker.is_alive():
                raise RuntimeError("MCP server exited")
            time.sleep(.35)
        server.should_exit=True
        worker.join(6)
    except Exception as e:
        failure = str(e) if type(e) is RuntimeError else type(e).__name__+" (check local.json and dependencies)"
    finally:
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=8)
        save(failure or "stopped")
        guard.close()


def main():
    action = sys.argv[1] if len(sys.argv)>1 else "status"
    if action in ("approve","revoke"):
        from pairing import Pairing, fixed_config
        provider = Pairing(fixed_config(),RUN)
        if action=="approve":
            code = sys.argv[2] if len(sys.argv)>2 else ""
            request = provider.get("local",code)
            if not request:
                sys.exit("No matching pending request")
            print(provider.resource,"callback:",request["callback"],"task:",provider.task or "read only")
            if provider.work:
                print("Editable task files:",provider.work.paths)
                print("Checks:", "Docker unittest" if provider.work.image else "Syntax only")
            if input("Only approve your own pairing. Type YES: ")!="YES":
                return
            provider.approve(code)
            print("Approved. Return to the pairing page and click Continue.")
        elif input("Revoke all fixed endpoint sessions? Type YES: ")=="YES":
            provider.reset()
        return
    if action=="_serve":
        serve(sys.argv[2])
        return
    if action=="stop":
        STOP.touch()
        for _ in range(60):
            if not alive():
                print("stopped")
                return
            time.sleep(.25)
        sys.exit("Still stopping. Check status.")
    if action in ("local","share","fixed"):
        if alive():
            print("Already running. Stop before changing mode.")
        else:
            if not Path("local.json").exists():
                sys.exit("Create local.json from config.example.json first.")
            STOP.unlink(missing_ok=True)
            STATE.unlink(missing_ok=True)
            proc = subprocess.Popen([sys.executable,str(Path(__file__).resolve()),"_serve",action],
                                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**HIDDEN)
            for _ in range(100):
                if state().get("status") in ("local","shared") or proc.poll() is not None:
                    break
                time.sleep(.25)
    elif action=="copy":
        url=state().get("url")
        if not alive() or not url:
            sys.exit("No active HTTPS link")
        subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/clip.exe")],
                       input=url.encode("utf-16-le"),check=True)
        print("Private URL copied. Keep it secret.")
        return
    elif action!="status":
        sys.exit("local | share | fixed | approve | revoke | copy | status | stop")
    status = state().get("status","stopped")
    print("Running:" if alive() else "Offline:",status)
    if LOG.exists():
        print("\n".join(LOG.read_text(encoding="utf8").splitlines()[-5:]))


if __name__=="__main__":
    main()
