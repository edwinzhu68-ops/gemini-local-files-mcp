"""Open a saved headless turn in a second tab, with no prompt and no resend."""
import os
import secrets
import sys

import accounts
import headless
import jobs


def observe(token, approve_project=None):
    state = jobs.classified(jobs.get(jobs.file("job", token)))
    if (state.get("transport") != "headless" or not jobs.valid_url(state.get("url", ""))
            or state.get("observes") or state["state"] not in ("waiting", "stalled", "finished", "uncertain", "approval_required")):
        raise ValueError("需要已取得会话地址的无头任务。")
    name = state["account"]
    accounts.profile(name)
    chat = state["chat_id"]
    saved = jobs.get(jobs.file("chat", chat))
    if (saved.get("account") != name or saved.get("transport") != "headless"
            or saved["url"] != state["url"]):
        raise ValueError("原账号或会话地址不符。")
    owner = jobs.DIR / ("owner-" + name + ".json")
    if not headless.owner_alive(owner):
        raise ValueError("原账号当前没有运行中的无头浏览器。")
    payload = dict(url=state["url"], marker=f"[{state['client']}-{token[:10]}]",
                   observeOnly=True, prompt="", model=state["model"], effort=state["effort"])
    if approve_project:
        grant = jobs.reader_grant(name, approve_project)
        if state["state"] not in ("approval_required", "uncertain") or state.get("monitoring") or not grant:
            raise ValueError("需要已停止收答的授权任务和已启用的项目。")
        payload.update(readerGrant=grant, continueApproval=True)
    probe = secrets.token_hex(12)
    jobs.save(jobs.file("job", probe), dict(job_id=probe, state="opening", client="Local",
              account=name, transport="headless", pid=os.getpid(), observes=token))
    request = jobs.file("bg-" + name, probe)
    jobs.save(request, dict(chat=chat, payload=payload))
    try:
        while headless.owner_alive(owner):
            row = jobs.result(probe, 1)
            if row["state"] in ("finished", "error", "uncertain", "approval_required", "stalled"):
                return row
        raise RuntimeError("原进程已结束，请检查原任务。")
    finally:
        request.unlink(missing_ok=True)


if __name__ == "__main__":
    result = observe(sys.argv[1], sys.argv[3] if len(sys.argv)==4 and sys.argv[2]=="--approve-project" else None)
    print(result["job_id"], result["state"], result.get("message", ""))
