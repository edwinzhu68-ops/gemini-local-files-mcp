"""Open a saved headless turn in a second tab, with no prompt and no resend."""
import os
import secrets
import sys

import accounts
import headless
import jobs


def restore(token, probe):
    """Repair only a stopped, unanswered job after the page verified its marker."""
    path = jobs.file("job", token)
    row = jobs.result(probe)
    if row["state"] != "finished" or not row.get("answer") or row.get("observes") != token:
        raise ValueError("未取得原任务的完整回答。")
    with jobs.exclusive("recover-" + token):
        original = jobs.get(path)
        if (original["state"] != "uncertain" or original.get("monitoring") or original.get("answer")
                or original.get("observes") or original.get("transport") != "headless"
                or not jobs.valid_url(original.get("url", ""))
                or any(original[k] != row[k] for k in ("chat_id", "url", "account", "transport"))):
            raise ValueError("原任务状态或会话不符，未覆盖。")
        with path.with_suffix(".before-recovery").open("xb") as backup:
            backup.write(path.read_bytes())
        original.pop("message", None)
        original.update(state="finished", phase="complete", monitoring=False, recovered_by=probe,
                        reader_decisions=row.get("reader_decisions", []),
                        checked_at=row["checked_at"], answer_chars=len(row["answer"]),
                        **jobs.answer_fields(row["answer"]))
        jobs.save(path, original)
    return jobs.result(token)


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
    turn = state.get("turn_id", token)
    payload = dict(url=state["url"], marker=f"[{state['client']}-{turn[:10]}]",
                   observeOnly=True, prompt="", model=state["model"], effort=state["effort"])
    if approve_project:
        grant = jobs.reader_grant(name, approve_project)
        if state["state"] not in ("approval_required", "uncertain") or state.get("monitoring") or not grant:
            raise ValueError("需要已停止收答的授权任务和已启用的项目。")
        payload.update(readerGrant=grant, continueApproval=True)
    probe = secrets.token_hex(12)
    jobs.save(jobs.file("job", probe), dict(job_id=probe, state="opening", client="Local",
              account=name, transport="headless", pid=os.getpid(), observes=token))
    headless.submit(name, probe, chat, payload)
    row = jobs.result(probe)
    if state["state"] == "uncertain" and row["state"] == "finished":
        return restore(token, probe)
    return row


if __name__ == "__main__":
    result = observe(sys.argv[1], sys.argv[3] if len(sys.argv)==4 and sys.argv[2]=="--approve-project" else None)
    print(result["job_id"], result["state"], result.get("message", ""))
