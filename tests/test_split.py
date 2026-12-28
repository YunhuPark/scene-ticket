"""Google Cloud에 올렸을 때처럼 둘로 나눠 돌리는 시험. 무거운 서버는 이 컴퓨터의 다른 프로그램으로 대신한다."""
import json
import time
from urllib.parse import parse_qs

import httpx
import pytest
from app import cloud, config, heavy, media, store
from app.main import app
from fastapi.testclient import TestClient

from tests.test_flow import movie, send  # noqa: F401


@pytest.fixture
def split(monkeypatch):
    for k, v in {"PUBLIC": True, "SPLIT": "local", "SHARED": True}.items():
        monkeypatch.setattr(config, k, v)


def wait(who, id_, limit=60):
    end = time.time() + limit
    while time.time() < end:
        v = who.get("/api/videos/" + id_).json()
        if v["status"] != "working":
            return v
        time.sleep(0.5)
    raise AssertionError("분석이 끝나지 않았다")


def test_another_program_finds_scenes_and_ticket_is_made(split, movie):
    a, b = TestClient(app), TestClient(app)
    b.get("/")
    before = store.spent()
    v = send(a, movie.read_bytes(), "p.MOV", 1_000_000).json()
    assert v["status"] == "working" and v["duration"] is None and heavy.active(v["id"])
    v = wait(a, v["id"])
    assert v["status"] == "ready" and v["duration"] > 20 and v["scenes"]
    end = time.time() + 40
    while heavy.active(v["id"]) and time.time() < end:
        time.sleep(0.3)
    early = {x.name for x in (config.MEDIA / v["id"]).glob("c*.mp4")}
    assert len(early) == len(v["scenes"]) and not list((config.MEDIA / v["id"]).glob("u*")), "보여 준 장면은 미리 잘라 두고, 조각은 지운다"
    s = a.post(f"/api/videos/{v['id']}/pick", json={"t": 9}).json()["scenes"][-1]
    t = a.post("/api/tickets", json={"video": v["id"], "front": s["id"], "scenes": [s["id"], v["scenes"][0]["id"]], "style": "film", "info": {"title": "가"}}).json()
    assert a.get(t["scenes"][0]["clip"]).status_code == 200 and b.get(t["scenes"][0]["clip"]).status_code == 404
    assert {x["clip"].rsplit("/", 1)[1] for x in t["scenes"]} & early
    left = {x.name[0] for x in (config.MEDIA / v["id"]).iterdir()}
    assert left <= {"s", "c"}, "원본과 조각은 남기지 않는다"
    assert store.spent() > before, "무거운 서버를 쓴 시간을 센다"


def test_bad_video_is_refused_by_the_other_program(split):
    a = TestClient(app)
    v = send(a, b"0000ftyp" + b"1" * 5000).json()
    v = wait(a, v["id"])
    assert v["status"] == "failed" and v["error"] == media.UNREADABLE and not (config.MEDIA / v["id"]).exists()


def test_stops_before_the_free_month_runs_out(split, monkeypatch):
    a = TestClient(app)
    order = {"name": "v.mp4", "size": 10, "allowed": True}
    monkeypatch.setattr(config, "FREE_SECONDS", store.spent() + config.JOB_GUESS - 1)
    r = a.post("/api/parts", json=order)
    assert r.status_code == 429 and "다음 달" in r.json()["detail"]
    assert not heavy.start("0" * 8)
    monkeypatch.setattr(config, "FREE_SECONDS", 10 ** 9)
    assert a.post("/api/parts", json=order).status_code == 200


def test_asks_the_heavy_server_through_the_queue(split, monkeypatch):
    sent = []
    monkeypatch.setattr(cloud, "_token", lambda: "t")
    monkeypatch.setattr(cloud, "_web", httpx.Client(transport=httpx.MockTransport(lambda r: sent.append((str(r.url), json.loads(r.content)["task"])) or httpx.Response(200, json={}))))
    for k, v in {"SPLIT": "https://maker.test", "QUEUE": "projects/p/locations/l/queues/q", "SENDER": "web@p"}.items():
        monkeypatch.setattr(config, k, v)
    monkeypatch.setattr(heavy, "_warmed", 0.0)
    a = TestClient(app)
    assert a.post("/api/warm").status_code == a.post("/api/warm").status_code == 200
    assert [t["httpRequest"]["url"] for _, t in sent] == ["https://maker.test/ready"], "10분에 한 번만 깨운다"
    assert heavy.start("abcd1234") and heavy.start("abcd1234")
    url, task = sent[-1]
    assert len(sent) == 2 and url == "https://cloudtasks.googleapis.com/v2/projects/p/locations/l/queues/q/tasks"
    assert task["httpRequest"]["url"] == "https://maker.test/run/abcd1234" and task["httpRequest"]["oidcToken"] == {"serviceAccountEmail": "web@p", "audience": "https://maker.test"}
    store.delete("job", "abcd1234")


def test_gives_up_when_the_other_server_dies(split, monkeypatch):
    monkeypatch.setattr(heavy.subprocess, "Popen", lambda *_, **__: None)
    a = TestClient(app)
    v = send(a, b"0000ftyp" + b"1" * 100).json()
    assert v["status"] == "working"
    store.update("job", v["id"], until=0)
    assert a.get("/api/videos/" + v["id"]).json()["status"] == "failed"
    assert heavy.start(v["id"])
    store.update("job", v["id"], until=0)
    assert heavy.start(v["id"])
    store.update("job", v["id"], until=0)
    assert not heavy.start(v["id"]), "세 번까지만 맡긴다"


def test_records_in_firestore(monkeypatch):
    docs, calls = {}, []

    def firestore(r):
        calls.append(r.method)
        if len(calls) == 1:
            return httpx.Response(503)  # 잠깐 막혀도 다시 한다
        assert r.headers["authorization"] == "Bearer t"
        key, q = r.url.path, parse_qs(r.url.query.decode())
        if key.endswith(":runQuery"):
            want = json.loads(r.content)["structuredQuery"]["where"]["compositeFilter"]["filters"]
            ops = {"EQUAL": str.__eq__, "GREATER_THAN_OR_EQUAL": str.__ge__, "LESS_THAN": str.__lt__}
            ok = lambda d: all(ops[w["fieldFilter"]["op"]](d["kind"]["stringValue"], w["fieldFilter"]["value"]["stringValue"]) for w in want)
            return httpx.Response(200, json=[{"document": {"fields": d}} for d in docs.values() if ok(d)] or [{"readTime": "x"}])
        if r.method == "PATCH":
            if "currentDocument.exists" in q and key not in docs:
                return httpx.Response(404)
            new = json.loads(r.content)["fields"]
            docs[key] = {**docs.get(key, {}), **new} if "updateMask.fieldPaths" in q else new
            return httpx.Response(200, json={})
        if r.method == "DELETE":
            docs.pop(key, None)
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"fields": docs[key]}) if key in docs else httpx.Response(404)

    monkeypatch.setattr(cloud, "_web", httpx.Client(transport=httpx.MockTransport(firestore)))
    monkeypatch.setattr(cloud, "_token", lambda: "t")
    monkeypatch.setattr(config, "DOCS", "p")
    who = store.me.set("a" * 32)
    try:
        store.put("ticket", "1", {"제목": "하나"})
        time.sleep(0.02)
        store.put("ticket", "2", {"제목": "둘"})
        store.update("ticket", "1", 제목="고침")
        assert [t["제목"] for t in store.all_("ticket")] == ["둘", "고침"], "고쳐도 만든 순서는 그대로"
        assert store.next_number("ticket") == 1 and store.next_number("ticket") == 2
        store.me.set("b" * 32)
        assert store.all_("ticket") == [] and store.get("ticket", "1") is None and store.get("ticket", "1", 0) == 0
        assert store.old_tickets(time.time() + 1) == [("ticket:" + "a" * 32, "1"), ("ticket:" + "a" * 32, "2")] and store.old_tickets(0) == []
        store.me.set("a" * 32)
        store.delete("ticket", "1")
        assert [t["제목"] for t in store.all_("ticket")] == ["둘"]
    finally:
        store.me.reset(who)
