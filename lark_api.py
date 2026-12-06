import json
import os
import threading
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_config():
    path = os.path.join(HERE, "config.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


CONFIG = _load_config()
APP_ID = os.environ.get("LARK_APP_ID") or CONFIG.get("appId") or ""
BASE = "https://open.larksuite.com/open-apis"

_token = {"value": None, "expires": 0}
_local = threading.local()


def token():
    if not APP_ID:
        raise RuntimeError("set appId in config.json or LARK_APP_ID")
    if _token["value"] and time.time() < _token["expires"]:
        return _token["value"]
    r = requests.post(BASE + "/auth/v3/tenant_access_token/internal", timeout=10,
                      json={"app_id": APP_ID, "app_secret": os.environ["LARK_APP_SECRET"]}).json()
    if r.get("code") != 0:
        raise RuntimeError("token error %s" % r.get("code"))
    _token["value"] = r["tenant_access_token"]
    _token["expires"] = time.time() + min(r.get("expire", 3600), 3600) - 120
    return _token["value"]


def get(path, timeout=15, **params):
    if not hasattr(_local, "session"):
        _local.session = requests.Session()
    r = _local.session.get(BASE + path, headers={"Authorization": "Bearer " + token()}, params=params, timeout=timeout).json()
    if r.get("code"):
        raise RuntimeError("%s code %s" % (path, r.get("code")))
    return r.get("data") or {}


def react(message_id, emoji="Get"):
    r = requests.post("%s/im/v1/messages/%s/reactions" % (BASE, message_id), headers={"Authorization": "Bearer " + token()},
                      json={"reaction_type": {"emoji_type": emoji}}, timeout=15).json()
    if r.get("code"):
        raise RuntimeError("react code %s" % r.get("code"))
