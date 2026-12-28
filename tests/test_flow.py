"""영상 올리기부터 초대장까지 한 번에."""
import io
import time

import cv2
import numpy as np
import pytest

from app import ai, config, cutout, lyrics, main, media, scenes, store
from app.main import app
from fastapi.testclient import TestClient
from tests import fake_video

web = TestClient(app)


@pytest.fixture(scope="session")
def movie(tmp_path_factory):
    return fake_video.make(tmp_path_factory.mktemp("v") / "v.mp4")


def send(who, data, name="v.mp4", step=300_000):
    """화면처럼 조각으로 나눠 올린다."""
    r = who.post("/api/parts", json={"name": name, "size": len(data), "allowed": True})
    if r.status_code != 200:
        return r
    url, at = "/api/parts/" + r.json()["id"], 0
    while at < len(data):
        at = who.put(url, params={"at": at}, content=data[at:at + step]).json()["got"]
    return who.post(url + "/done")


def upload(data, name="v.mp4"):
    r = send(web, data, name)
    if r.status_code != 200:
        return r
    v = r.json()
    for _ in range(200):
        if v["status"] != "working":
            return v
        time.sleep(0.2)
        v = web.get("/api/videos/" + v["id"]).json()
    raise AssertionError("분석이 끝나지 않음")


def test_whole_story(movie):
    v = upload(movie.read_bytes())
    found = {s["kind"]: s["t"] for s in v["scenes"]}
    assert 28 <= found["singer"] <= 33 and 52 <= found["crowd"] <= 55 and (14 <= found["chorus"] <= 24 or 38 <= found["chorus"] <= 48)
    assert [s["kind"] for s in v["scenes"]] == ["singer", "crowd", "chorus"]

    again = web.post(f"/api/videos/{v['id']}/more").json()
    old = [s["t"] for s in v["scenes"]]
    assert again["scenes"] and all(abs(s["t"] - t) >= 8 for s in again["scenes"] for t in old)
    mine = web.post(f"/api/videos/{v['id']}/pick", json={"t": 5}).json()["scenes"][-1]
    assert mine["kind"] == "custom" and mine["t"] == 5

    info = {"title": "  시험  공연 ", "artist": "파도우체국", "venue": "서면", "date": "2026-12-20", "genres": ["록", "없는분야"]}
    ids = [s["id"] for s in v["scenes"]]
    q = web.post("/api/question", json={"video": v["id"], "scene": ids[0], "info": info}).json()
    assert q["source"] == "rules" and q["question"].endswith("?")
    ask = {"video": v["id"], "scene": ids[0], "info": info, "question": q["question"]}
    assert web.post("/api/answer", json={**ask, "answer": "네"}).json()["followup"]
    assert web.post("/api/answer", json={**ask, "answer": "네", "again": True}).json()["followup"] is None
    m = web.post("/api/answer", json={**ask, "answer": "친구랑 다 같이 불러서 좋았어요."}).json()
    assert m["back_text"] == "친구랑 다 같이 불러서 좋았어요" and m["emphasis"] == "moment" and "함께" in m["moods"]

    t = web.post("/api/tickets", json={"video": v["id"], "front": ids[0], "scenes": ids, "style": "film", "info": info, "question": q["question"], "answer": "x", **{k: m[k] for k in ("back_text", "moods", "emphasis")}}).json()
    assert t["title"] == "시험 공연" and t["genres"] == ["록"] and t["no"] == 1
    assert [s["kind"] for s in t["scenes"]] == ["singer", "chorus", "crowd"] and t["front"] == 0
    for s in t["scenes"]:
        assert 9 < s["length"] <= 10
        r = web.get(s["clip"], headers={"Range": "bytes=0-99"})
        assert r.status_code == 206 and len(r.content) == 100
    left = sorted(p.name for p in (config.MEDIA / t["id"]).iterdir())
    assert [n.split("-")[0] for n in left] == ["c0", "c1", "c2", "s0.jpg", "s1.jpg", "s2.jpg"], "원본은 지워져야 한다"
    assert web.get("/api/videos/" + v["id"]).status_code == 404

    i = web.get("/api/invite").json()["invite"]
    assert i["tier"] == "ticket" and "파도우체국" in i["concert"]["artists"] and i["ticket"]["id"] == t["id"] and i["concert"]["example"]
    web.put("/api/prefs", json={"artists": ["루미에이트"], "price": "free"})
    i = web.get("/api/invite").json()["invite"]
    assert i["tier"] == "picked" and i["over_price"]
    assert i["word"]["artist"] == "루미에이트" and i["word"]["example"]
    after = web.post("/api/invite/" + i["concert"]["id"], json={"go": True}).json()
    assert [c["id"] for c in after["going"]] == [i["concert"]["id"]] and after["invite"]["concert"]["id"] != i["concert"]["id"]
    web.put("/api/prefs", json={"artists": [], "price": "any", "invites": False})
    assert web.get("/api/invite").json()["invite"] is None

    assert web.patch("/api/tickets/" + t["id"], json={"front": 9}).status_code == 422
    assert web.patch("/api/tickets/" + t["id"], json={"back_text": "고친 글", "style": "neon", "front": 2}).json()["back_text"] == "고친 글"
    for wrong in ({"title": "   "}, {"date": "2026-02-30"}, {"date": "어제"}):
        assert web.patch("/api/tickets/" + t["id"], json=wrong).status_code == 422
    web.patch("/api/tickets/" + t["id"], json={"title": " 새  제목 ", "date": "2026-12-24", "venue": ""})
    now = web.get("/api/tickets").json()[0]
    assert (now["title"], now["date"], now["venue"], now["artist"], now["back_text"]) == ("새 제목", "2026-12-24", "", "파도우체국", "고친 글")
    assert web.patch("/api/tickets/" + t["id"], json={"date": ""}).json()["date"] == ""
    assert web.delete("/api/tickets/" + t["id"]).status_code == 200
    assert web.get("/api/tickets").json() == [] and not (config.MEDIA / t["id"]).exists()


def test_plain_dark_silent_video_gives_no_candidates_but_can_pick(tmp_path):
    f = tmp_path / "d.mp4"
    media._run(["-f", "lavfi", "-i", "color=c=black:s=640x360:d=6:r=10", str(f)])
    v = upload(f.read_bytes())
    assert v["status"] == "ready" and v["scenes"] == [] and v["more"] is False
    assert web.post(f"/api/videos/{v['id']}/pick", json={"t": 999}).json()["scenes"][0]["kind"] == "custom"


def test_portrait_phone_video(tmp_path):
    f = tmp_path / "p.mov"
    media._run(["-f", "lavfi", "-i", "testsrc2=s=720x1280:d=5:r=10", "-f", "lavfi", "-i", "sine=d=5", "-shortest", str(f)])
    v = upload(f.read_bytes(), "p.MOV")
    s = web.post(f"/api/videos/{v['id']}/pick", json={"t": 0}).json()["scenes"][-1]
    t = web.post("/api/tickets", json={"video": v["id"], "front": s["id"], "scenes": [s["id"]], "style": "poster", "info": {"title": "세로"}}).json()
    assert media.probe(config.MEDIA / t["id"] / t["scenes"][0]["clip"].rsplit("/", 1)[1])["short_side"] == 720
    web.delete("/api/tickets/" + t["id"])


def test_invited_show_becomes_next_ticket(tmp_path, monkeypatch):
    f = tmp_path / "n.mp4"
    media._run(["-f", "lavfi", "-i", "testsrc2=s=640x360:d=5:r=10", "-f", "lavfi", "-i", "sine=d=5", "-shortest", str(f)])

    def filmed():
        v = upload(f.read_bytes())
        return v["id"], web.post(f"/api/videos/{v['id']}/pick", json={"t": 1}).json()["scenes"][-1]["id"]

    def make(info, **more):
        id_, s = filmed()
        ask = {"video": id_, "scene": s, "info": info, "show": more.get("show")}
        q = web.post("/api/question", json=ask).json()["question"]
        return q, web.post("/api/tickets", json={"video": id_, "front": s, "scenes": [s], "style": "film", "info": info, **more}).json()

    web.put("/api/prefs", json={"artists": [], "price": "any", "invites": True})
    q, first = make({"title": "첫 공연", "artist": "파도우체국"}, back_text="친구가 노래를 듣고 울었다")
    assert "지난번" not in q and first["from"] is None
    c = web.get("/api/invite").json()["invite"]["concert"]
    going = web.post("/api/invite/" + c["id"], json={"go": True}).json()["going"]
    assert [(g["id"], g["been"], g["artist"]) for g in going] == [(c["id"], False, "파도우체국")]

    monkeypatch.setenv("TICKET_TODAY", "2027-12-01")
    assert web.get("/api/invite").json()["going"][0]["been"]
    seen = web.get("/api/going/" + c["id"]).json()
    assert seen["before"]["id"] == first["id"] and seen["name"] == c["name"]
    q, second = make({"title": c["name"], "artist": seen["artist"], "date": c["date"]}, show=c["id"], back_text="이번엔 내가 울었다")
    assert "친구가 노래를 듣고 울었다" in q
    assert second["from"] == first["id"] and second["created"] == "2027-12-01"
    assert web.get("/api/invite").json()["going"] == [] and web.get("/api/going/" + c["id"]).status_code == 404

    web.delete("/api/tickets/" + second["id"])  # 티켓을 지우면 다시 만들 수 있다
    web.delete("/api/tickets/" + first["id"])   # 앞 티켓이 없어져도 공연은 남는다
    assert web.get("/api/going/" + c["id"]).json()["before"] is None
    q, alone = make({"title": "홀로"}, show=c["id"])
    assert "지난번" not in q and alone["from"] is None
    web.delete("/api/tickets/" + alone["id"])
    assert web.delete("/api/invite/" + c["id"]).json()["going"] == []


def test_upload_needs_confirmation():
    for data in ({}, {"allowed": False}):
        r = web.post("/api/parts", json={"name": "v.mp4", "size": 1, **data})
        assert r.status_code == 422 and "허용된 공연" in r.json()["detail"]


def test_too_long_or_too_big(tmp_path, monkeypatch):
    f = tmp_path / "l.mp4"
    media._run(["-f", "lavfi", "-i", "color=c=black:s=64x64:d=425:r=1", "-preset", "ultrafast", str(f)])
    r = upload(f.read_bytes())
    assert r.status_code == 422 and "7분보다 짧게" in r.json()["detail"]
    monkeypatch.setattr(config, "MAX_BYTES", 1000)
    r = upload(b"0" * 2000)
    assert r.status_code == 422 and "너무 커요" in r.json()["detail"]
    kept = {t["id"] for t in web.get("/api/tickets").json()}
    assert not [d for d in config.MEDIA.iterdir() if d.name not in kept and not web.get("/api/videos/" + d.name).is_success], "거절한 영상은 남지 않아야 한다"


def test_parts_can_be_sent_twice_or_stop():
    data = b"0000ftyp" + b"1" * 92
    url = "/api/parts/" + web.post("/api/parts", json={"name": "v.mp4", "size": 100, "allowed": True}).json()["id"]
    put = lambda at, x: web.put(url, params={"at": at}, content=x).json()["got"]
    assert [put(0, data[:40]), put(0, data[:40]), put(60, data[60:]), put(40, b"2" * 90), put(40, data[40:70])] == [40, 40, 40, 40, 70]
    r = web.post(url + "/done")
    assert r.status_code == 422 and "끝까지 올라오지" in r.json()["detail"]
    assert web.put(url, params={"at": 70}, content=data[70:]).status_code == 404


def test_public_visitors_see_only_their_own(tmp_path, monkeypatch):
    f = tmp_path / "p.mp4"
    media._run(["-f", "lavfi", "-i", "testsrc2=s=640x360:d=4:r=10", str(f)])
    mine_alone = len(web.get("/api/tickets").json())
    monkeypatch.setattr(config, "PUBLIC", True)
    store._used["day"] = None
    a, b = TestClient(app), TestClient(app)
    a.get("/"), b.get("/")
    assert a.cookies["ticket_me"] != b.cookies["ticket_me"] and a.get("/api/status").json()["public"]
    v = send(a, f.read_bytes()).json()
    for _ in range(100):
        if a.get("/api/videos/" + v["id"]).json()["status"] == "ready":
            break
        time.sleep(0.2)
    s = a.post(f"/api/videos/{v['id']}/pick", json={"t": 1}).json()["scenes"][-1]
    order = {"video": v["id"], "front": s["id"], "scenes": [s["id"]], "style": "film", "info": {"title": "가"}}
    assert [b.get("/api/videos/" + v["id"]).status_code, b.get(s["image"]).status_code, b.post("/api/tickets", json=order).status_code] == [404, 404, 404]
    assert a.get(s["image"]).status_code == 200
    t = a.post("/api/tickets", json=order).json()
    clip = t["scenes"][0]["clip"]
    assert a.get(clip).status_code == 200 and b.get(clip).status_code == 404 and t["no"] == 1
    assert len(a.get("/api/tickets").json()) == 1 and b.get("/api/tickets").json() == []
    assert b.patch("/api/tickets/" + t["id"], json={"title": "나"}).status_code == 404 and b.delete("/api/tickets/" + t["id"]).status_code == 404
    a.put("/api/prefs", json={"artists": ["루시"]})
    assert b.get("/api/prefs").json()["artists"] == []
    c = a.get("/api/invite").json()["invite"]["concert"]["id"]
    assert a.post("/api/invite/" + c, json={"go": True}).json()["going"] and b.get("/api/invite").json()["going"] == []

    monkeypatch.setattr(config, "MY_VIDEOS_A_DAY", 1)
    assert send(a, f.read_bytes()).status_code == 429
    monkeypatch.setattr(config, "WAITING", 0)
    assert send(b, f.read_bytes()).status_code == 503
    monkeypatch.setattr(config, "KEEP_DAYS", -1)
    main.clean_old()  # 둘 날이 지난 티켓은 장면까지 지운다
    assert a.get("/api/tickets").json() == [] and not (config.MEDIA / t["id"]).exists()
    monkeypatch.setattr(config, "PUBLIC", False)
    assert len(web.get("/api/tickets").json()) == mine_alone


def test_ai_has_a_daily_limit_only_in_public(monkeypatch):
    monkeypatch.setenv("TICKET_AI", "on")
    called = []
    monkeypatch.setattr(ai.anthropic, "Anthropic", lambda **_: called.append(1) or (_ for _ in ()).throw(ai.anthropic.AnthropicError("x")))
    monkeypatch.setattr(config, "PUBLIC", True)
    monkeypatch.setattr(config, "AI_A_DAY", 2)
    store._used["day"] = None
    for _ in range(4):
        ai._rest["until"] = 0
        assert ai._ask(ai.Reason, []) is None
    assert len(called) == 2
    ai._rest["until"] = 0


def test_bad_files_and_paths():
    assert upload(b"#EXTM3U\n#EXTINF:1,\nfile:///c:/windows/win.ini\n").status_code == 422
    r = upload(b"not a video", "x.mp4")
    assert r.status_code == 422 and "읽을 수 없는" in r.json()["detail"]
    for p in ("/..%2fapp%2fmain.py", "/%2e%2e/requirements.txt", "/..%5crun.py", "/media/aaaaaaaa/..%5c..%5capp.db"):
        assert web.get(p).status_code == 404
    assert web.get("/media/aaaaaaaa/..%2f..%2fapp.db").status_code == 404
    assert web.get("/api/tickets", headers={"host": "evil.example"}).status_code == 400
    assert web.put("/api/prefs", json={"artists": ["1", "2", "3", "4"]}).status_code == 422


def test_frame_number_matches_time(tmp_path):
    """n번째 그림이 정말 n초 시점인지: 3초부터 하얘지는 영상으로 본다."""
    f = tmp_path / "w.mp4"
    media._run(["-f", "lavfi", "-i", "color=c=black:s=320x240:d=3:r=10", "-f", "lavfi", "-i", "color=c=white:s=320x240:d=3:r=10", "-filter_complex", "concat=n=2", str(f)])
    light = [round(float(img.mean())) for _, img in media.frames(f)]
    assert light[2] < 40 and light[3] > 200


def test_overlapping_moments_move_apart():
    n = 160  # 40초 동안 얼굴도, 되풀이도, 갑자기 커지는 곳도 없고 30초쯤이 조금 더 크다
    loud = -abs(np.arange(n) * scenes.HOP - 30) / 10
    loud[0] = 9  # 찍기 시작할 때의 잡음
    rows = [{"t": i / 2, "ok": True, "face": 0, "sharp": 100} for i in range(80)]
    quiet = {"loud": loud, "repeat": np.zeros(n), "rise": np.zeros(n)}
    ranked = scenes.rank(rows, quiet, 40)
    assert scenes.choose(ranked, 40, kinds=scenes.order(rows, ranked)) == [{"kind": "loud", "t": 30.0}], "권할 것이 없으면 소리가 가장 큰 순간"
    assert not scenes.rank(rows, {**quiet, "rise": np.where(np.arange(n) == 80, 20, 0)}, 40).get("loud"), "다른 장면이 있으면 넣지 않는다"
    assert scenes.choose(scenes.rank(rows, None, 40), 40) == []
    got = scenes.choose({"singer": [10], "crowd": [12, 40], "chorus": [11]}, 60)
    assert got == [{"kind": "singer", "t": 10}, {"kind": "crowd", "t": 40}]


def test_without_login_falls_back_without_error(monkeypatch):
    monkeypatch.setenv("TICKET_AI", "on")
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    ai._rest["until"] = 0
    r = ai.question({"duration": 240, "kind": "singer", "t": 1, "face": .3})
    assert r["source"] == "rules" and "4분" in r["question"] and ai.state["mode"] == "rules"
    ai._rest["until"] = 0


def test_loud_intro_is_not_the_chorus():
    """저음이 큰 전주가 끝에 또 나와도, 되풀이되는 노래를 후렴으로 고른다."""
    import numpy as np
    rate, rng = media.RATE, np.random.default_rng(1)

    def tune(notes, low, high):
        out = []
        for n in notes:
            t = np.arange(rate) / rate
            hz = 440 * 2 ** (n / 12)
            out.append(low * np.sin(2 * np.pi * 70 * t) + high * (np.sin(2 * np.pi * hz * t) + 0.5 * np.sin(4 * np.pi * hz * t)))
        return np.concatenate(out)

    intro = tune([0, 7] * 6, 0.6, 0.03)
    song = tune([3, 5, 8, 10, 8, 5, 3, 0, 5, 8, 10, 12], 0.05, 0.2)
    verse = lambda: tune(rng.integers(-9, 12, 14), 0.05, 0.12)
    x = np.concatenate([intro, verse(), song, verse(), song, verse(), intro]).astype(np.float32)
    first = 12 + 14
    second = first + 12 + 14
    top = scenes.rank([], scenes.listen(x), len(x) / rate)["chorus"][0]
    assert first <= top <= first + 12 or second <= top <= second + 12


def test_chorus_with_the_singer_in_view():
    """똑같이 뚜렷한 후렴이 여럿이면 가수가 잘 보이는 쪽. 얼굴이 없으면 클라이맥스다운 쪽을 고른다."""
    import numpy as np
    n = 400
    loud, repeat = np.zeros(n), np.zeros(n)
    for sec, score in ((20, 0.85), (50, 0.80), (80, 0.60)):  # 80초는 얼굴이 커도 후렴이 덜 뚜렷하다
        loud[int(sec / scenes.HOP)], repeat[int(sec / scenes.HOP)] = 3, score
    sound = {"loud": loud, "repeat": repeat, "rise": np.zeros(n)}
    row = lambda t, face: {"t": t, "face": face, "turn": 0, "focus": None, "sharp": 100, "bright": 50, "peak": 200, "color": 50, "ok": True}
    faces = {51: 0.2, 80: 0.4}
    rows = [row(t, faces.get(t, 0)) for t in range(100)]
    assert scenes.rank(rows, sound, 100)["chorus"] == [50, 20, 80]
    assert scenes.nearby(rows, 50, "chorus")["t"] == 51
    assert scenes.rank([row(t, 0) for t in range(100)], sound, 100)["chorus"] == [50, 20, 80], "얼굴이 없으면 뒤쪽 후렴부터"
    assert scenes.rank([], sound, 100)["chorus"][0] == 50


def test_made_up_words_are_dropped():
    line = lambda *w: [{"start": i, "end": i + 1, "text": x} for i, x in enumerate(w)]
    assert lyrics.invented(line(*["이곳은"] * 9)) and lyrics.invented(line("이 노래는 제가 좋아하는 곡입니다"))
    assert not lyrics.invented(line("바람이 불어오면", "그대 손을 잡고", "우리 노래하자", "바람이 불어오면")) and not lyrics.invented([])


def test_judge_keeps_only_sure_and_sane(monkeypatch):
    part = lambda a, b, s="high": lyrics.Part(start=a, end=b, sure=s)
    monkeypatch.setattr(ai, "_ask", lambda *_: lyrics.Song(chorus=[part(70, 200), part(40, 58), part(10, 20, "low"), part(90, 91), part(80, 130, "medium")]))
    lines = [{"start": i, "end": i + 1, "text": "글"} for i in range(5)]
    assert lyrics.judge(lines, [], 100) == [[40, 58], [70, 100], [80, 100]]
    assert lyrics.judge(lines[:3], [], 100) == []
    monkeypatch.setattr(ai, "_ask", lambda *_: None)
    assert lyrics.judge(lines, [], 100) == []


def test_lyrics_correct_the_chorus(movie):
    v = upload(movie.read_bytes())
    old = next(s for s in v["scenes"] if s["kind"] == "chorus")
    assert old["label"] == "되풀이되는 부분" and v["listening"] is False
    assert web.post(f"/api/videos/{v['id']}/chorus").json()["scenes"] == v["scenes"], "들은 게 없으면 그대로"

    store.put("song", v["id"], {"id": v["id"], "state": "listening", "chorus": []})
    assert web.get("/api/videos/" + v["id"]).json()["listening"] is True
    far = [38, 48] if old["t"] < 30 else [14, 24]  # 지금 고른 곳이 아닌 쪽이 진짜 후렴이라고 하자
    store.put("song", v["id"], {"id": v["id"], "state": "done", "chorus": [far]})
    new = web.post(f"/api/videos/{v['id']}/chorus").json()
    now = next(s for s in new["scenes"] if s["kind"] == "chorus")
    assert far[0] <= now["t"] <= far[1] and now["label"] == "큰 후렴" and len(new["scenes"]) == 3
    assert web.post(f"/api/videos/{v['id']}/chorus").json()["scenes"] == new["scenes"], "두 번 눌러도 같다"
    t = web.post("/api/tickets", json={"video": v["id"], "front": now["id"], "scenes": [now["id"], old["id"]], "style": "film", "info": {"title": "후렴"}}).json()
    assert {s["label"] for s in t["scenes"]} == {"큰 후렴", "되풀이되는 부분"} and store.get("song", v["id"]) is None
    web.delete("/api/tickets/" + t["id"])


def test_where_to_listen():
    """후렴 후보와 가락의 짝이 모두 들어가고, 정한 수를 넘지 않는다."""
    pairs = [(179, 326, 0.87), (247, 273, 0.8)]
    at = lyrics.where([176, 323, 80], pairs, 369)
    assert at[0] == 164 and 139 in at and len(at) == len(set(at)) <= lyrics.PARTS
    assert all(any(a <= t <= a + lyrics.LONG for a in at) for t in (176, 323, 80, 179, 326, 247, 273))
    assert lyrics.where([5], [], 14) == [0] and lyrics.where([], [], 100) == []
    assert len(lyrics.where(list(range(0, 400, 30)), pairs, 420)) == lyrics.PARTS


def test_front_is_the_climax_when_faces_are_small():
    row = lambda t, face=0, voice=0: {"t": t, "face": face, "turn": 0, "ok": True, "voice": voice}
    ranked = {"singer": [10.0], "crowd": [30.0], "chorus": [50.0, 80.0]}
    near, far = [row(t, 0.3 if t == 10 else 0) for t in range(100)], [row(t, 0.08 if t == 10 else 0) for t in range(100)]
    kinds = lambda rows, r=ranked: [c["kind"] for c in scenes.choose(r, 100, kinds=scenes.order(rows, r))]
    assert kinds(near) == ["singer", "crowd", "chorus"] and kinds(far) == ["chorus", "crowd", "singer"]
    assert kinds(far, {**ranked, "chorus": []}) == ["crowd", "singer"], "후렴이 없으면 소리가 커진 순간"
    # 확인된 후렴 중에서는 뒤쪽을, 앞쪽 목소리가 훨씬 크면 앞쪽을 고른다
    assert scenes.in_chorus(far, ranked, [[45, 55], [75, 85]]) == [80, 50]
    loud = [row(t, 0, 6 if 45 <= t <= 55 else 0) for t in range(100)]
    assert scenes.in_chorus(loud, ranked, [[45, 55], [75, 85]]) == [50, 80]
    assert scenes.in_chorus([row(t, 0, 5 if t == 22 else 0) for t in range(100)], ranked, [[15, 30]]) == [22], "소리 후보가 없으면 목소리가 큰 때"


def test_far_video_moves_to_the_climax_after_listening(movie):
    v = upload(movie.read_bytes())
    saved = store.get("video", v["id"])
    old = next(s for s in saved["scenes"] if s["kind"] == "chorus")
    other = 43.0 if old["t"] < 30 else 19.0
    for r in saved["rows"]:  # 얼굴은 작고, 지금 고른 곳이 아닌 후렴의 목소리가 더 크다고 하자
        r.update(face=0.05, voice=9 if abs(r["t"] - other) <= 5 else 0)
    saved["ranked"]["chorus"] = [old["t"], other]
    store.put("video", v["id"], saved)
    store.put("song", v["id"], {"id": v["id"], "state": "done", "chorus": [[14, 24], [38, 48]]})
    now = next(s for s in web.post(f"/api/videos/{v['id']}/chorus").json()["scenes"] if s["kind"] == "chorus")
    assert now["t"] == other and now["label"] == "큰 후렴"


def test_where_the_chorus_starts_playing():
    heads = [166.3, 168.0, 172.0, 174.0, 298.2, 302.1]
    begin = lambda t, chorus, h=heads, total=369: lyrics.begin(t, chorus, h, total)
    assert begin(176, [[168, 194]]) == 167.8, "후렴의 첫 줄이 가까우면 거기서부터"
    assert begin(176, [[150, 186]], [150.0, *heads]) == 171.8, "첫 줄이 멀면 5초 앞에서 가장 가까운 줄부터"
    assert begin(303.75, [[289, 340]]) == 298.0
    assert begin(176, [[175, 194]], [166.3, 172.0]) is None, "후렴이 시작되기 전의 줄은 쓰지 않는다"
    assert begin(100, [[168, 194]]) is None and begin(330, [[289, 340]]) is None and begin(176, [[168, 194]], []) is None
    assert begin(368, [[350, 369]], [360.5, 365.0, 367.0]) == 360.3, "영상 끝에서도 5초보다 짧아지지 않는다"


def test_chorus_clip_starts_with_the_line(movie, monkeypatch):
    v = upload(movie.read_bytes())
    s = next(s for s in v["scenes"] if s["kind"] == "chorus")
    assert all(abs(x["from"] - max(0, x["t"] - 5)) < 0.02 for x in v["scenes"]), "확인 전에는 앞뒤 5초"
    head = round(s["t"] - 3, 1)
    store.put("song", v["id"], {"id": v["id"], "state": "done", "chorus": [[head, s["t"] + 6]], "heads": [head - 4, head]})
    now = web.post(f"/api/videos/{v['id']}/chorus").json()["scenes"]
    mine = next(x for x in now if x["kind"] == "chorus")
    assert mine["from"] == round(head - lyrics.LEAD, 2) and mine["to"] == round(mine["from"] + 10, 2)
    assert [x for x in now if x["kind"] != "chorus"] == [x for x in v["scenes"] if x["kind"] != "chorus"], "다른 장면은 그대로"
    cuts, real = [], media.clip
    monkeypatch.setattr(media, "clip", lambda path, start, length, out: cuts.append((round(start, 2), round(length, 2))) or real(path, start, length, out))
    t = web.post("/api/tickets", json={"video": v["id"], "front": mine["id"], "scenes": [mine["id"]], "style": "film", "info": {"title": "첫머리"}}).json()
    assert cuts == [(mine["from"], 10)] and abs(media.probe(next((config.MEDIA / t["id"]).glob(f"c{mine['id']}-*.mp4")))["duration"] - 10) < 0.3
    web.delete("/api/tickets/" + t["id"])


def test_trim_keeps_one_person():
    mask = np.zeros((200, 300), np.float32)
    mask[40:180, 100:200] = 1    # 가수
    mask[60:64, 140:144] = 0     # 작은 구멍
    mask[20:50, 250:280] = 1     # 따로 떨어진 조각
    alpha, (x, y, w, h) = cutout.trim(mask, (130, 60, 40, 40))
    assert (x, y, w) == (100, 40, 100) and h == 133 and alpha.shape == (133, 100) and alpha.min() == 1, "조각은 버리고 구멍은 메운다"
    mask[:] = 0
    mask[20:200, 0:120] = 1
    alpha, box = cutout.trim(mask)
    assert box == (0, 20, 120, 180) and alpha[90, 0] == 0 and alpha[90, 60] == 1, "왼쪽이 잘린 사람은 가장자리를 흐린다"
    assert cutout.trim(np.zeros((50, 50), np.float32)) is None and cutout.trim(np.ones((50, 50), np.float32)) is None


def test_poster_picture_goes_with_the_ticket(movie, monkeypatch, tmp_path):
    v = upload(movie.read_bytes())
    assert all(s["cut"] is None and not s["cutting"] for s in v["scenes"]), "모델이 없으면 사진을 그대로 쓴다"
    def fake(img):
        m = np.zeros(img.shape[:2], np.float32)
        m[img.shape[0] // 5:, img.shape[1] // 4:img.shape[1] // 2] = 1
        return m
    monkeypatch.setattr(cutout, "ready", lambda: True)
    monkeypatch.setattr(cutout, "_mask", fake)
    monkeypatch.setattr(cutout, "_around_face", lambda img: (img, None))
    ids = [s["id"] for s in v["scenes"]]
    for n in ids:
        for _ in range(100):
            now = web.get(f"/api/videos/{v['id']}/cut/{n}").json()
            if not now["cutting"]:
                break
            time.sleep(0.05)
        assert now["cut"] and web.get(now["cut"]).status_code == 200
    t = web.post("/api/tickets", json={"video": v["id"], "front": ids[0], "scenes": ids[:2], "style": "neon", "info": {"title": "포스터"}}).json()
    assert all(s["cut"] and web.get(s["cut"]).status_code == 200 for s in t["scenes"])
    left = {f.name[0] + f.suffix for f in (config.MEDIA / t["id"]).iterdir()}
    assert left == {"s.jpg", "c.mp4", "p.webp"} and len(list((config.MEDIA / t["id"]).glob("p*"))) == 2, "쓰지 않은 장면의 그림은 지운다"
    web.delete("/api/tickets/" + t["id"])


def test_cropped_head_goes_to_the_ticket_edge():
    def person(cap):
        m = np.zeros((400, 300), np.uint8)
        cv2.ellipse(m, (150, 150), (50, 80), 0, 0, 360, 1, -1)   # 둥근 머리
        m[220:, 40:260] = 1                                      # 몸
        m[:cap] = 0
        return m.astype(np.float32)
    face = (110, 110, 80, 100)
    assert cutout.cropped_head(person(0), face) is None, "정수리가 둥글면 통째로 쓴다"
    top = cutout.cropped_head(person(100), face)
    assert top is not None and 100 <= top <= 122, "평평하게 잘렸으면 머리가 꽉 찬 높이부터 쓴다"
    m = person(100)
    out = cutout.close_up(np.dstack([m, m, m, m * 255]).astype(np.uint8), top, 150, 100)
    assert out.shape[0] == 270 and (out[0, 120:180, 3] == 255).all()


def test_scenes_use_different_whole_head_moments():
    a, b = np.array([1., -1, 1, -1]), np.array([1., 1, -1, -1])
    spot = lambda t, crown, shape: {"t": t, "crown": crown, "shape": shape}
    good = [spot(10, .9, a), spot(11, .8, b), spot(40, .7, a), spot(80, .5, b)]
    assert scenes.art_times(good) == [10, 80, 40], "바로 옆 순간은 하나만, 구도가 다른 것을 먼저"
    assert scenes.art_times(good, [a, None], 1) == [11], "장면 사진과 비슷한 구도는 미룬다"


def test_round_head_only():
    def frame(cut):
        img = np.full((600, 400, 3), 200, np.uint8)
        cv2.ellipse(img, (200, 300), (75, 110), 0, 0, 360, (20, 20, 20), -1)
        cv2.ellipse(img, (200, 320), (55, 75), 0, 0, 360, (150, 180, 220), -1)
        img[200:400:6, 150:250] = img[200:400:6, 150:250] // 2      # 또렷한 결
        img[:cut] = 200
        return img
    f = np.array([145, 245, 110, 150, 180, 300, 220, 300, 200, 325, 185, 350, 215, 350, .9], float)
    assert scenes._crown(frame(0), [f], f) > 0.05
    assert scenes._crown(frame(212), [f], f) == 0, "평평하게 잘린 머리는 고르지 않는다"
    assert scenes._crown(frame(0), [f, f, f], f) == 0, "관객을 비춘 화면은 고르지 않는다"


def test_cropped_scenes_take_different_spares(monkeypatch, tmp_path):
    for n in ("s0", "s1", "s2", "x0", "x1", "x2"):
        (tmp_path / f"{n}.jpg").write_text(n)
    whole = {"s1", "x1", "x2"}
    def fake(one, out):
        f = out if one.stem in whole else out.with_name("q" + out.name[1:])
        f.write_text(one.stem)
        return f
    monkeypatch.setattr(cutout, "make", fake)
    outs = [tmp_path / f"p{n}.webp" for n in range(3)]
    cutout.busy.update(outs)
    for n in range(3):
        cutout._work(tmp_path / f"s{n}.jpg", outs[n])
    assert [f.read_text() for f in outs] == ["x1", "s1", "x2"], "온전한 장면은 그대로, 잘린 장면은 서로 다른 사진"
    assert not list(tmp_path.glob("q*")) and not list(tmp_path.glob("x*"))
    outs[0].unlink()
    cutout._work(tmp_path / "s0.jpg", outs[0])
    assert (tmp_path / "q0.webp").read_text() == "s0" and not outs[0].exists(), "후보가 없으면 클로즈업"
