import json
import time

import lark_api

MAX_MSGS, MAX_CHARS, MAX_ONE = 14, 9000, 1500
NAMES = lark_api.CONFIG.get("names") or {}


def _post_text(j):
    body = j if "content" in j else next((v for v in j.values() if isinstance(v, dict)), {})
    lines = [body["title"]] if body.get("title") else []
    for para in body.get("content") or []:
        lines.append("".join(x.get("text", "") or ("[image]" if x.get("tag") == "img" else "") for x in para if isinstance(x, dict)))
    return "\n".join(lines)


def msg_text(it):
    kind = it.get("msg_type")
    try:
        j = json.loads((it.get("body") or {}).get("content") or "")
    except ValueError:
        j = {}
    if kind == "text":
        return j.get("text", "")
    if kind == "post":
        return _post_text(j)
    if kind == "image":
        return "[image %s]" % j.get("image_key", "")
    if kind == "file":
        return "[file %s %s]" % (j.get("file_name", ""), j.get("file_key", ""))
    return "[%s]" % kind


def build(m):
    scope = "thread" if m.get("thread_id") else "chat"
    data = lark_api.get("/im/v1/messages", timeout=10, container_id_type=scope,
                        container_id=m.get("thread_id") or m["chat_id"], sort_type="ByCreateTimeDesc", page_size=MAX_MSGS + 2)
    rows = []
    for it in reversed(data.get("items", [])):
        if it.get("deleted") or it["message_id"] == m.get("message_id"):
            continue
        sender = it.get("sender") or {}
        who = "bot" if sender.get("sender_type") == "app" else NAMES.get(sender.get("id"), sender.get("id"))
        text = msg_text(it)
        if len(text) > MAX_ONE:
            text = text[:MAX_ONE] + " …[cut]"
        when = time.strftime("%m-%d %H:%M", time.localtime(int(it.get("create_time", "0")) / 1000))
        rows.append({"t": when, "from": who, "id": it["message_id"], "text": text})
    rows = rows[-MAX_MSGS:]
    while rows and sum(len(r["text"]) for r in rows) > MAX_CHARS:
        rows.pop(0)
    return {"scope": scope, "note": "oldest first, current message excluded, times local", "messages": rows}
