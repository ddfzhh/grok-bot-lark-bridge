import functools
import json
import logging
import logging.handlers
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import lark_oapi as lark
import lark_oapi.ws.client as _wsc
import requests
from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

import lark_api
import lark_ctx

_orig_connect = _wsc.websockets.connect


@functools.wraps(_orig_connect)
def _connect_tolerant(uri, **kw):
    kw.setdefault("ping_interval", 30)
    kw.setdefault("ping_timeout", 60)
    return _orig_connect(uri, **kw)


class _WsShim:
    connect = staticmethod(_connect_tolerant)

    def __getattr__(self, n):
        import websockets
        return getattr(websockets, n)


_wsc.websockets = _WsShim()

HERE = os.path.dirname(os.path.abspath(__file__))
BOT_OPEN_ID = os.environ.get("LARK_BOT_OPEN_ID") or lark_api.CONFIG.get("botOpenId") or ""
OWNER_OPEN_ID = os.environ.get("LARK_OWNER_OPEN_ID") or lark_api.CONFIG.get("ownerOpenId") or ""
OWNER_DM_CHAT = os.environ.get("LARK_OWNER_DM_CHAT_ID") or lark_api.CONFIG.get("ownerDmChatId") or ""
URL = os.environ.get("WEBHOOK_URL") or lark_api.CONFIG.get("webhookUrl") or ""
SECRET = os.environ["WEBHOOK_SECRET"]
SEEN_FILE = os.path.join(HERE, "seen.json")
THREADS_FILE = os.path.join(HERE, "threads.json")
SEEN_MAX = 500
POLL_EVERY, POLL_WINDOW = 30, 15 * 60
THREAD_TTL, THREAD_MAX = 7 * 86400, 40

WS = {"up": False, "since": time.time(), "client": None}
_redact = re.compile(r"(access_key|ticket|token|secret)=[^&\s\]]+", re.I)


def _ws_guard():
    while True:
        time.sleep(15)
        c = WS["client"]
        if WS["up"] and c is not None and getattr(c, "_conn", True) is None:
            WS["up"], WS["since"] = False, time.time()
        if not WS["up"] and time.time() - WS["since"] > 90:
            logging.getLogger("bridge").error("ws down >90s, exiting for restart")
            os._exit(1)


threading.Thread(target=_ws_guard, daemon=True).start()


class Redact(logging.Filter):
    def filter(self, r):
        msg = r.getMessage()
        if r.name == "Lark" and r.levelno < logging.WARNING:
            if msg in ("ws connected", "ws disconnected"):
                return True
            if "connected to" in msg:
                up = "disconnected" not in msg
                WS["up"], WS["since"] = up, time.time()
                r.msg, r.args = ("ws connected" if up else "ws disconnected"), ()
                return True
            return False
        r.msg, r.args = _redact.sub(r"\1=***", msg), ()
        return True


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
if os.environ.get("BRIDGE_LOG"):
    _fh = logging.handlers.RotatingFileHandler(os.environ["BRIDGE_LOG"], maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logging.getLogger().addHandler(_fh)
for h in logging.getLogger().handlers + logging.getLogger("Lark").handlers:
    h.addFilter(Redact())
logging.getLogger("urllib3").setLevel(logging.WARNING)
log = logging.getLogger("bridge")


def _load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def _save(path, data):
    tmp = path + ".tmp"
    json.dump(data, open(tmp, "w"))
    os.replace(tmp, path)


_seen = _load(SEEN_FILE, [])
_seen_lock = threading.Lock()
_threads = _load(THREADS_FILE, {})
_threads_lock = threading.Lock()


def first_time(mid):
    with _seen_lock:
        if mid in _seen:
            return False
        _seen.append(mid)
        del _seen[:-SEEN_MAX]
        _save(SEEN_FILE, _seen)
        return True


def note_thread(tid, chat_id, chat_type, ts):
    with _threads_lock:
        old = _threads.get(tid)
        if not chat_id or time.time() - ts > THREAD_TTL or (old and old[2] >= ts):
            return
        _threads[tid] = [chat_id, chat_type or (old or [None, "group"])[1], ts]
        for k in [k for k, v in _threads.items() if time.time() - v[2] > THREAD_TTL]:
            del _threads[k]
        _save(THREADS_FILE, _threads)


def should_forward(raw):
    ev = raw.get("event", {})
    m = ev.get("message", {})
    s = ev.get("sender", {})
    if s.get("sender_type") == "app" or not m.get("message_id"):
        return False
    if m.get("chat_type") == "p2p":
        return (s.get("sender_id") or {}).get("open_id") == OWNER_OPEN_ID
    return any((x.get("id") or {}).get("open_id") == BOT_OPEN_ID for x in (m.get("mentions") or []))


def process(raw):
    m = raw["event"]["message"]
    try:
        lark_api.react(m["message_id"])
    except Exception as e:
        log.warning("ack reaction failed: %s", e)
    raw["_cardkit"] = None
    try:
        raw["_context"] = lark_ctx.build(m)
    except Exception as e:
        log.warning("context failed: %s", e)
        raw["_context"] = None
    err = None
    for i in range(3):
        try:
            r = requests.post(URL, json=raw, headers={"Authorization": "Bearer " + SECRET}, timeout=20)
            if r.status_code < 300:
                log.info("fwd %s %s -> %s", m.get("chat_id"), m.get("message_id"), r.status_code)
                return
            err = r.status_code
        except requests.RequestException as e:
            err = type(e).__name__
        time.sleep(2 * (i + 1))
    log.error("fwd FAILED %s %s: %s", m.get("chat_id"), m.get("message_id"), err)


def _on_msg_work(raw):
    m = raw.get("event", {}).get("message", {})
    if m.get("thread_id"):
        note_thread(m["thread_id"], m.get("chat_id"), m.get("chat_type"), time.time())
    if should_forward(raw) and first_time(m["message_id"]):
        process(raw)


def on_msg(data: P2ImMessageReceiveV1):
    raw = json.loads(lark.JSON.marshal(data))
    if (raw.get("event", {}).get("message") or {}).get("message_id"):
        threading.Thread(target=_on_msg_work, args=(raw,), daemon=True).start()


def _as_event(it, chat_id, chat_type):
    return {"schema": "2.0", "header": {"event_type": "im.message.receive_v1", "source": "poll"},
            "event": {"sender": {"sender_id": {"open_id": it["sender"].get("id")}, "sender_type": it["sender"].get("sender_type")},
                      "message": {"message_id": it["message_id"], "root_id": it.get("root_id"), "parent_id": it.get("parent_id"),
                                  "thread_id": it.get("thread_id"), "chat_id": chat_id, "chat_type": chat_type,
                                  "message_type": it.get("msg_type"), "content": (it.get("body") or {}).get("content"),
                                  "create_time": it.get("create_time"),
                                  "mentions": [{"key": x.get("key"), "name": x.get("name"), "id": {"open_id": x.get("id")}}
                                               for x in (it.get("mentions") or [])]}}}


def _catch(it, chat_id, chat_type, since_ms):
    if int(it.get("create_time") or 0) < since_ms or it.get("deleted") or (it.get("sender") or {}).get("sender_type") != "user":
        return
    raw = _as_event(it, chat_id, chat_type)
    if should_forward(raw) and first_time(it["message_id"]):
        log.info("poll caught missed %s %s%s", chat_id, it["message_id"], " (thread)" if it.get("thread_id") else "")
        threading.Thread(target=process, args=(raw,), daemon=True).start()


def _groups():
    out, page_token = [], None
    while True:
        d = lark_api.get("/im/v1/chats", page_size=100, **({"page_token": page_token} if page_token else {}))
        out += [c["chat_id"] for c in d.get("items", [])]
        if not d.get("has_more"):
            return out
        page_token = d.get("page_token")


def _poll_thread(tid, chat_id, chat_type, since_ms):
    try:
        items = lark_api.get("/im/v1/messages", container_id_type="thread", container_id=tid,
                             sort_type="ByCreateTimeDesc", page_size=20).get("items", [])
    except Exception as e:
        return log.warning("poll error thread %s: %s", tid, e)
    for it in reversed(items):
        _catch(it, chat_id, chat_type, since_ms)
    if items:
        note_thread(tid, chat_id, chat_type, int(items[0].get("create_time") or 0) / 1000)


def _poller():
    groups, groups_at = [], 0
    while True:
        try:
            if time.time() - groups_at > 600:
                groups, groups_at = _groups(), time.time()
            since_ms, roots = int((time.time() - POLL_WINDOW) * 1000), {}
            for cid in [OWNER_DM_CHAT] + groups:
                ctype = "p2p" if cid == OWNER_DM_CHAT else "group"
                try:
                    items = lark_api.get("/im/v1/messages", container_id_type="chat", container_id=cid,
                                         sort_type="ByCreateTimeDesc", page_size=50).get("items", [])
                except Exception as e:
                    log.warning("poll error %s: %s", cid, e)
                    continue
                for it in reversed(items):
                    if it.get("thread_id"):
                        roots[it["thread_id"]] = [cid, ctype, int(it.get("update_time") or it.get("create_time") or 0) / 1000]
                    _catch(it, cid, ctype, since_ms)
            with _threads_lock:
                roots.update({k: v for k, v in _threads.items() if k not in roots or v[2] > roots[k][2]})
            live = sorted(roots.items(), key=lambda kv: -kv[1][2])[:THREAD_MAX]
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda kv: _poll_thread(kv[0], kv[1][0], kv[1][1], since_ms), live))
        except Exception as e:
            log.warning("poll error: %s", e)
        time.sleep(POLL_EVERY)


if __name__ == "__main__":
    missing = [n for n, v in (("botOpenId", BOT_OPEN_ID), ("ownerOpenId", OWNER_OPEN_ID), ("ownerDmChatId", OWNER_DM_CHAT), ("webhookUrl", URL), ("appId", lark_api.APP_ID)) if not v]
    if missing:
        raise SystemExit("set these in config.json (or env): " + ", ".join(missing))
    log.info("bridge starting")
    threading.Thread(target=_poller, daemon=True).start()
    handler = lark.EventDispatcherHandler.builder("", "").register_p2_im_message_receive_v1(on_msg).build()
    WS["client"] = lark.ws.Client(lark_api.APP_ID, os.environ["LARK_APP_SECRET"], event_handler=handler,
                                  domain=lark.LARK_DOMAIN, log_level=lark.LogLevel.INFO)
    WS["client"].start()
