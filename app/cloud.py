"""Google Cloud에 올렸을 때만 쓰는 것: 기록 저장(Firestore)과 무거운 서버에 일 보내기(Cloud Tasks).

서버 안에서 주는 임시 출입증을 쓰므로 열쇠 파일이 필요 없다.
"""
import hashlib
import json
import threading
import time

from . import config
import httpx

_web = httpx.Client(timeout=20)
_pass = {"token": None, "until": 0}
_lock = threading.Lock()


def _token():
    with _lock:
        if time.time() > _pass["until"]:
            r = _web.get("http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token", headers={"Metadata-Flavor": "Google"})
            r.raise_for_status()
            _pass.update(token=r.json()["access_token"], until=time.time() + r.json()["expires_in"] - 120)
        return _pass["token"]


def _call(method, url, tries=4, **more):
    """잠깐 막히거나 끊기면 조금 쉬었다 다시 한다. 없는 기록(404)은 None."""
    for n in range(1, tries + 1):
        try:
            r = _web.request(method, url, headers={"Authorization": "Bearer " + _token()}, **more)
            if r.status_code == 404:
                return None
            if r.status_code < 500 and r.status_code != 429 or n == tries:
                r.raise_for_status()
                return r.json()
        except httpx.TransportError:
            if n == tries:
                raise
        time.sleep(0.3 * 2 ** n)


def send(path):
    """무거운 서버에 보낼 일을 줄에 세운다. 줄이 대신 기다려 주므로 가벼운 서버는 바로 쉴 수 있다."""
    task = {"httpRequest": {"url": config.SPLIT + path, "httpMethod": "POST", "oidcToken": {"serviceAccountEmail": config.SENDER, "audience": config.SPLIT}},
            "dispatchDeadline": f"{config.JOB_LIMIT}s"}
    # 부탁이 두 번 가면 같은 일을 두 번 하므로 다시 시도하지 않는다
    if _call("POST", f"https://cloudtasks.googleapis.com/v2/{config.QUEUE}/tasks", tries=1, json={"task": task}) is None:
        raise RuntimeError("무거운 서버로 가는 줄을 찾지 못했어요")


# ---------- 기록 ----------
def _root():
    return f"https://firestore.googleapis.com/v1/projects/{config.DOCS}/databases/(default)/documents"


def _doc(kind, id_):
    return f"{_root()}/docs/{hashlib.sha256(f'{kind}|{id_}'.encode()).hexdigest()[:40]}"


def _find(filters):
    q = {"structuredQuery": {"from": [{"collectionId": "docs"}], "where": {"compositeFilter": {"op": "AND", "filters": [
        {"fieldFilter": {"field": {"fieldPath": "kind"}, "op": op, "value": {"stringValue": v}}} for op, v in filters]}}}}
    found = [x["document"]["fields"] for x in _call("POST", _root() + ":runQuery", json=q) if "document" in x]
    return [{"kind": f["kind"]["stringValue"], "id": f["id"]["stringValue"], "created": f["created"]["doubleValue"], "body": f["body"]["stringValue"]} for f in found]


def put(kind, id_, body):
    fields = {"kind": {"stringValue": kind}, "id": {"stringValue": id_}, "body": {"stringValue": json.dumps(body, ensure_ascii=False)}}
    url = _doc(kind, id_)
    # 이미 있으면 만든 때는 그대로 두고 내용만 바꾼다
    if _call("PATCH", url, params={"updateMask.fieldPaths": "body", "currentDocument.exists": "true"}, json={"fields": {"body": fields["body"]}}) is None:
        _call("PATCH", url, json={"fields": {**fields, "created": {"doubleValue": time.time()}}})


def get(kind, id_):
    d = _call("GET", _doc(kind, id_))
    return json.loads(d["fields"]["body"]["stringValue"]) if d else None


def all_(kind):
    return [json.loads(d["body"]) for d in sorted(_find([("EQUAL", kind)]), key=lambda d: d["created"], reverse=True)]


def old(prefix, before):
    end = prefix[:-1] + chr(ord(prefix[-1]) + 1)
    return [(d["kind"], d["id"]) for d in _find([("GREATER_THAN_OR_EQUAL", prefix), ("LESS_THAN", end)]) if d["created"] < before]


def delete(kind, id_):
    _call("DELETE", _doc(kind, id_))
