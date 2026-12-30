"""화면과 뒷단을 잇는 서버."""
import logging
import re
import secrets
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import List, Literal, Optional

from . import ai, concerts, config, cutout, heavy, lyrics, media, recommend, scenes, store
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

log = logging.getLogger("ticket")
app = FastAPI(title="명장면 티켓", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", *config.HOSTS])
work = ThreadPoolExecutor(1)      # 영상 분석은 한 번에 하나씩
ears = ThreadPoolExecutor(1)      # 가사 듣기는 오래 걸려서 뒤에서 따로
cutters = ThreadPoolExecutor(3)   # 장면 자르기는 동시에
ID = r"[0-9a-f]{8}"


@app.exception_handler(media.MediaError)
def media_error(_, e):
    return JSONResponse({"detail": str(e)}, 422)


def new_id():
    return secrets.token_hex(4)


def need(kind, id_, what):
    body = store.get(kind, id_) if re.fullmatch(ID, id_) else None
    if body is None or kind in ("video", "part") and body.get("owner", "") != store.me.get():
        raise HTTPException(404, f"{what}을 찾을 수 없어요")
    return body


def folder(id_):
    return config.MEDIA / id_


originals = {}  # 무거운 서버가 자기 안에 받아 둔 원본. 저장소에서 여러 번 읽는 것보다 빠르다


def original(v):
    return originals.get(v["id"]) or folder(v["id"]) / v["file"]


def forget(id_):
    shutil.rmtree(folder(id_), ignore_errors=True)
    for kind in ("part", "video", "song", "job"):
        store.delete(kind, id_)


def clean_old():
    """티켓으로 만들지 않고 하루(공개로 켰으면 두 시간)가 지난 영상은 지운다."""
    for kind in ("video", "part"):
        for v in store.all_(kind):
            if time.time() - v["created"] > (7200 if config.PUBLIC else 86400):
                forget(v["id"])
    if config.PUBLIC:
        for kind, id_ in store.old_tickets(time.time() - config.KEEP_DAYS * 86400):
            forget(id_)
            store.delete(kind, id_)


if not config.SHARED:
    clean_old()
    for s in store.all_("song"):  # 듣다가 앱이 꺼졌으면 다시 기다리지 않게 한다
        store.delete("song", s["id"])

# ---------- 영상 ----------


def _add_scene(v, kind, t, first=True):
    n = len(v["scenes"])
    row = scenes.nearby(v["rows"], t, kind)
    media.still(original(v), row["t"], folder(v["id"]) / f"s{n}.jpg")
    info = config.KINDS[kind]
    v["scenes"].append({"id": n, "kind": kind, "label": info["label"], "reason": info["reason"] if first else info["next"], "t": round(t, 2),
                        "image": f"s{n}.jpg", "focus": row["focus"] or [0.5, 0.4], "face": round(row["face"], 3),
                        **scenes.style_for(row, v["info"]["short_side"])})
    return n


digging = {}  # 후보를 꺼내는 중인 영상. 끝나기 전에는 원본을 지우지 않는다


def _add_spares(v):
    """머리가 잘린 장면에 대신 쓸 사진 몇 장을 꺼내 둔다. 원본은 티켓을 만들 때 지우므로 미리 한다."""
    try:
        d = folder(v["id"])
        mine = [scenes.shape_of(d / s["image"]) for s in v["scenes"]]
        for k, t in enumerate(scenes.art_times(scenes.portraits(original(v), v["rows"]), mine)):
            media.still(original(v), t, d / f"x{k}.jpg")
    except Exception:
        log.exception("포스터 후보 찾기 실패")


def _analyze(id_, saved=lambda: None):
    """saved는 원본이 저장소에 다 들어갈 때까지 기다리는 함수. 그 뒤에야 화면에서 장면을 고를 수 있다."""
    v = store.get("video", id_)
    try:
        rows, ranked, heard = scenes.analyze(original(v), v["info"])
        v.update(rows=rows, ranked=ranked)
        v["now"] = [_add_scene(v, c["kind"], c["t"]) for c in scenes.choose(ranked, v["info"]["duration"], kinds=scenes.order(rows, ranked))]
        saved()
        v["status"] = "ready"
        if cutout.ready():  # 오리기와 같은 줄에 먼저 세운다
            digging[id_] = cutout.hands.submit(_add_spares, v)
        for i in v["now"]:
            cut_of(id_, v["scenes"][i])
        if ranked["chorus"] and heard and lyrics.ready():
            store.put("song", id_, {"id": id_, "state": "listening", "chorus": [], "heads": []})
            ears.submit(_sing, id_, heard[0], ranked["chorus"], heard[1], v["info"]["duration"])
    except media.MediaError as e:
        v.update(status="failed", error=str(e))
    except Exception:
        log.exception("영상 분석 실패")
        v.update(status="failed", error="영상을 살펴보다가 문제가 생겼어요. 다른 영상으로 다시 해 주세요.")
    if store.get("video", id_):
        store.put("video", id_, v)


def _sing(id_, x, times, pairs, duration):
    """가사를 듣고 후렴을 확인한다. 못 하면 소리로 찾은 것을 그대로 쓴다."""
    cutout.rest()  # 같이 돌리면 둘 다 몇 배로 느려져서 그림을 먼저 끝낸다
    if not store.get("song", id_):
        return
    chorus, heads = [], []
    try:
        chorus, heads = lyrics.find(x, times, pairs, duration)
    except Exception:
        log.exception("가사 듣기 실패")
    if store.get("song", id_):
        store.put("song", id_, {"id": id_, "state": "done", "chorus": chorus, "heads": heads})


def named(v, s):
    """후렴은 가사로 확인됐을 때만 '큰 후렴'이라고 부른다."""
    song = store.get("song", v["id"]) or {"chorus": []}
    return {**s, **config.CHORUS_SURE} if s["kind"] == "chorus" and lyrics.inside(s["t"], song["chorus"]) else s


def span(v, s):
    """티켓에서 재생할 (시작, 길이). 보통은 고른 순간의 앞뒤 5초, 가사로 확인한 후렴은 가사 첫머리부터 10초."""
    total, song = v["info"]["duration"], store.get("song", v["id"])
    start = lyrics.begin(s["t"], song["chorus"], song.get("heads", []), total) if song and s["kind"] == "chorus" else None
    if start is None:
        start = max(0.0, s["t"] - config.CLIP_HALF)
        return start, min(total, s["t"] + config.CLIP_HALF) - start
    return start, min(total - start, 2 * config.CLIP_HALF)


def cut_clip(v, n):
    """장면 하나를 잘라 (파일 이름, 길이)를 돌려준다. 시작과 길이를 이름에 적어, 미리 잘라 둔 것이 있으면 그대로 쓴다."""
    start, length = span(v, v["scenes"][n])
    out = folder(v["id"]) / f"c{n}-{start * 100:.0f}-{length * 100:.0f}.mp4"
    return out.name, round(length, 2) if out.exists() else media.clip(original(v), start, length, out)


def _cut_early(v, n):
    try:
        if store.get("video", v["id"]):  # 벌써 티켓을 만들었으면 자를 필요가 없다
            cut_clip(v, n)
    except Exception:
        log.warning("미리 자르지 못했어요. 티켓을 만들 때 자릅니다")


def _cut_elsewhere(id_, photo):
    """무거운 서버가 오린 그림을 찾는다. 아직 없고 맡은 서버도 없으면 새로 맡긴다."""
    out, close = cutout.names(photo)
    if out.exists():
        return out, False
    if cutout.off() or out.with_suffix(".none").exists():
        return None, False
    if close.exists() and not heavy.active(id_):  # 일하는 중이면 더 나은 그림으로 바뀔 수 있다
        return close, False
    return None, heavy.start(id_)


def cut_of(id_, s):
    """포스터에 쓸 오린 그림. 아직이면 오리기 시작하고 cutting이 참이다."""
    if config.SPLIT:
        out, cutting = _cut_elsewhere(id_, folder(id_) / s["image"])
    else:
        out, cutting = cutout.want(folder(id_) / s["image"])
    return {"cut": f"/media/{id_}/{out.name}" if out else None, "close": bool(out) and out.name[0] == "q", "cutting": cutting}


def scene_view(v, s):
    start, length = span(v, s)
    return {**named(v, s), **cut_of(v["id"], s), "image": f"/media/{v['id']}/{s['image']}", "from": round(start, 2), "to": round(start + length, 2)}


def video_view(v):
    if config.SPLIT and v["status"] == "working" and not heavy.active(v["id"]):
        v = store.get("video", v["id"]) or v  # 방금 끝났을 수 있다
        if v["status"] == "working":
            v = store.put("video", v["id"], {**v, "status": "failed", "error": "영상을 살펴보다가 멈췄어요. 다시 올려 주세요."})
    out = {k: v.get(k) for k in ("id", "status", "error")}
    out["duration"] = (v["info"] or {}).get("duration")
    out["src"] = f"/media/{v['id']}/{v['file']}"
    if v["status"] == "ready":
        out["scenes"] = [scene_view(v, v["scenes"][i]) for i in v["now"]]
        out["far"] = bool(v["now"]) and v["scenes"][v["now"][0]]["kind"] == "chorus"  # 얼굴이 잘 안 보여 후렴을 앞에 둔 영상
        shown = [s["t"] for s in v["scenes"]]
        out["more"] = bool(scenes.choose(v["ranked"], v["info"]["duration"], shown))
        out["listening"] = (store.get("song", v["id"]) or {}).get("state") == "listening" and (not config.SPLIT or heavy.active(v["id"]))
    return out


class Part(BaseModel):
    name: str = Field("", max_length=300)
    size: int = Field(gt=0)
    allowed: bool = False


too_big = f"파일이 너무 커요. {config.MAX_BYTES // 1024 ** 3}GB보다 작게, 노래 한 곡만 잘라서 올려 주세요."
gate = threading.Lock()


@app.post("/api/warm")
def warm():
    heavy.warm()
    return {"ok": True}


@app.post("/api/parts")
def start_upload(body: Part):
    """영상 올리기를 시작한다. 이어서 조각을 순서대로 받고, 다 받으면 done을 부른다."""
    if not body.allowed:
        raise HTTPException(422, "촬영이 허용된 공연에서 직접 찍은 영상인지 확인해 주세요")
    if body.size > config.MAX_BYTES:
        raise HTTPException(422, too_big)
    with gate:
        if config.PUBLIC:
            clean_old()
            busy = [p for p in store.all_("part") + [v for v in store.all_("video") if v["status"] == "working"] if time.time() - p["created"] < 900]
            if len(busy) >= config.WAITING or not config.SPLIT and shutil.disk_usage(config.DATA).free < 10 * 1024 ** 3:
                raise HTTPException(503, "지금 티켓을 만드는 사람이 많아요. 1~2분 뒤에 다시 올려 주세요.")
            if config.SPLIT and not heavy.room():
                raise HTTPException(429, "이번 달에 만들 수 있는 티켓을 다 만들었어요. 다음 달에 다시 만들어 주세요.")
            if not (store.allow("video:" + store.me.get(), config.MY_VIDEOS_A_DAY) and store.allow("video", config.VIDEOS_A_DAY)):
                raise HTTPException(429, "오늘 만들 수 있는 티켓을 다 만들었어요. 내일 다시 만들어 주세요.")
        id_ = new_id()
        folder(id_).mkdir(parents=True)
        ext = (re.search(r"\.(mp4|mov|m4v|webm|mkv|3gp|avi)$", body.name.lower()) or [".mp4"])[0]
        store.put("part", id_, {"id": id_, "owner": store.me.get(), "created": time.time(), "file": f"o{ext}", "size": body.size, "got": 0})
    return {"id": id_}


@app.put("/api/parts/{id_}")
async def add_part(id_: str, at: int, request: Request):
    """at부터 이어지는 조각을 붙이고 지금까지 받은 크기를 알려 준다. 같은 조각이 다시 와도 두 번 붙이지 않는다."""
    p = need("part", id_, "올리던 영상")
    path, data = folder(id_) / p["file"], bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > config.MAX_PART:
            raise HTTPException(413, "조각이 너무 커요")
    if config.SPLIT:  # 저장소의 파일은 이어 붙일 수 없어서 조각마다 따로 두고, 무거운 서버가 합친다
        return {"got": await run_in_threadpool(_keep_piece, p, at, bytes(data))}
    got = path.stat().st_size if path.exists() else 0
    if at == got and got + len(data) <= p["size"]:
        with open(path, "ab") as f:
            f.write(data)
        got += len(data)
    return {"got": got}


def _keep_piece(p, at, data):
    if at == p["got"] and at + len(data) <= p["size"]:
        (folder(p["id"]) / f"u{at:012d}.part").write_bytes(data)
        p["got"] += len(data)
        store.put("part", p["id"], p)
    return p["got"]


def looks_like_video(path):
    """진짜 영상 파일의 첫머리인가. 다른 파일을 읽어 오게 하는 목록 파일 같은 것은 받지 않는다."""
    with open(path, "rb") as f:
        head = f.read(12)
    return head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip") or head[:4] == b"\x1aE\xdf\xa3" or head[:4] == b"RIFF" and head[8:] == b"AVI "


def check(path):
    """쓸 수 있는 영상인지 보고 길이와 크기를 알려 준다."""
    if not looks_like_video(path):
        raise media.MediaError(media.UNREADABLE)
    info = media.probe(path)
    if info["duration"] > config.MAX_SECONDS:
        raise media.MediaError(f"영상이 너무 길어요. {config.MAX_SECONDS // 60}분보다 짧게, 노래 한 곡만 잘라서 올려 주세요.")
    if info["duration"] < 1:
        raise media.MediaError("영상이 너무 짧아요. 1초보다 긴 영상을 올려 주세요.")
    if info["short_side"] > config.MAX_SHORT_SIDE:
        raise media.MediaError("화면이 너무 큰 영상이에요. 4K보다 작게 바꿔서 올려 주세요.")
    return info


@app.post("/api/parts/{id_}/done")
def end_upload(id_: str):
    p = need("part", id_, "올리던 영상")
    path = folder(id_) / p["file"]
    try:
        if (p["got"] if config.SPLIT else path.stat().st_size if path.exists() else 0) != p["size"]:
            raise media.MediaError("영상이 끝까지 올라오지 않았어요. 다시 올려 주세요.")
        info = None if config.SPLIT else check(path)  # 나눠 돌릴 때는 무거운 서버가 조각을 합친 뒤에 본다
    except BaseException:
        forget(id_)
        raise
    v = store.put("video", id_, {"id": id_, "owner": p["owner"], "status": "working", "created": time.time(), "file": path.name, "info": info, "scenes": [], "now": []})
    store.delete("part", id_)
    if not config.SPLIT:
        work.submit(_analyze, id_)
    elif not heavy.start(id_):
        forget(id_)
        raise HTTPException(503, "영상을 살펴볼 서버를 켜지 못했어요. 조금 뒤에 다시 올려 주세요.")
    return video_view(v)


def look(v):
    """무거운 서버가 부른다. 조각을 합쳐 확인하고 장면을 찾는다."""
    id_, d, tmp = v["id"], folder(v["id"]), Path(tempfile.mkdtemp(prefix="tk"))
    handed_off = False
    try:
        pieces, whole = sorted(d.glob("u*")), tmp / v["file"]
        with open(whole, "wb") as f:
            for one in pieces:
                with open(one, "rb") as part:
                    shutil.copyfileobj(part, f, 1 << 20)
        v = store.put("video", id_, {**v, "info": check(whole)})
        originals[id_] = whole
        handed_off = True  # 이후에는 job.run이 뒤의 작업까지 기다린 뒤 지운다
    except media.MediaError as e:
        store.put("video", id_, {**v, "status": "failed", "error": str(e)})
        shutil.rmtree(d, ignore_errors=True)
        return
    finally:
        if not handed_off:
            shutil.rmtree(tmp, ignore_errors=True)
    with ThreadPoolExecutor(1) as pool:  # 찾는 동안 합친 원본을 저장소에 넣는다
        _analyze(id_, pool.submit(shutil.copyfile, whole, d / v["file"]).result)
    v = store.get("video", id_)
    early = [cutters.submit(_cut_early, v, n) for n in (v["now"] if v and v["status"] == "ready" else [])]
    for one in pieces:
        one.unlink(missing_ok=True)
    for one in early:
        one.result()


@app.get("/api/videos/{id_}")
def video(id_: str):
    return video_view(need("video", id_, "영상"))


@app.get("/api/videos/{id_}/cut/{n}")
def cut(id_: str, n: int):
    v = ready_video(id_)
    return cut_of(id_, scene_of(v, n))


def ready_video(id_):
    v = need("video", id_, "영상")
    if v["status"] != "ready":
        raise HTTPException(409, "아직 영상을 보고 있어요")
    return v


@app.post("/api/videos/{id_}/more")
def more(id_: str):
    v = ready_video(id_)
    found = scenes.choose(v["ranked"], v["info"]["duration"], [s["t"] for s in v["scenes"]], scenes.order(v["rows"], v["ranked"]))
    if found:
        v["now"] = [_add_scene(v, c["kind"], c["t"], False) for c in found]
        store.put("video", id_, v)
    return video_view(v)


@app.post("/api/videos/{id_}/chorus")
def chorus(id_: str):
    """가사를 다 들은 뒤, 화면의 후렴이 진짜 후렴이 아니면 바꾼다."""
    v = ready_video(id_)
    song = store.get("song", id_)
    if song and song["state"] == "done" and song["chorus"] and not v.get("checked"):
        v["checked"] = True
        v["ranked"]["chorus"] = scenes.in_chorus(v["rows"], v["ranked"], song["chorus"])
        wrong = [i for i in v["now"] if v["scenes"][i]["kind"] == "chorus" and not lyrics.inside(v["scenes"][i]["t"], song["chorus"])]
        # 얼굴이 잘 안 보이는 영상은 확인된 후렴 중 가장 클라이맥스다운 곳으로. 직접 "다른 후보"를 받은 뒤에는 건드리지 않는다
        first = next((s["id"] for s in v["scenes"] if s["kind"] == "chorus"), None)
        if not wrong and first in v["now"] and not scenes.face_clear(v["rows"], v["ranked"]) and abs(v["scenes"][first]["t"] - v["ranked"]["chorus"][0]) > 1:
            wrong = [first]
        others = [v["scenes"][i]["t"] for i in v["now"] if i not in wrong]
        found = scenes.choose({"chorus": v["ranked"]["chorus"]}, v["info"]["duration"], others) if wrong else []
        if found:
            n = _add_scene(v, "chorus", found[0]["t"])
            v["now"] = [n if i == wrong[0] else i for i in v["now"] if i not in wrong[1:]]
        store.put("video", id_, v)
    return video_view(v)


class Pick(BaseModel):
    t: float = Field(ge=0)


@app.post("/api/videos/{id_}/pick")
def pick(id_: str, body: Pick):
    v = ready_video(id_)
    n = _add_scene(v, "custom", min(body.t, max(0, v["info"]["duration"] - 0.2)))
    v["now"] = [i for i in v["now"] if v["scenes"][i]["kind"] != "custom"] + [n]
    store.put("video", id_, v)
    return video_view(v)


# ---------- 질문과 티켓 ----------
def one_line(x):
    return re.sub(r"\s+", " ", x).strip() if isinstance(x, str) else x


def real_day(x):
    if x:
        date.fromisoformat(x)  # 2월 30일 같은 없는 날짜는 받지 않는다
    return x


class Info(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    artist: str = Field("", max_length=40)
    venue: str = Field("", max_length=40)
    date: str = Field("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    genres: List[str] = []

    _tidy = field_validator("title", "artist", "venue", mode="before")(one_line)
    _day = field_validator("date")(real_day)

    @field_validator("genres")
    @classmethod
    def known(cls, x):
        return [g for g in dict.fromkeys(x) if g in config.GENRES]


class Ask(BaseModel):
    video: str
    scene: int
    info: Info
    show: Optional[str] = Field(None, max_length=40)  # 초대받아 다녀온 공연이면 그 공연


class Answer(Ask):
    question: str = Field(max_length=200)
    answer: str = Field(min_length=1, max_length=500)
    again: bool = False


def scene_of(v, n):
    if not 0 <= n < len(v["scenes"]):
        raise HTTPException(404, "장면을 찾을 수 없어요")
    return v["scenes"][n]


def before(show):
    """이 공연에 초대한 앞 티켓. 초대받아 간 공연이 아니거나 앞 티켓을 지웠으면 None."""
    came = store.get("reply", show) if show else None
    return store.get("ticket", came["ticket"]) if came and came["go"] and came.get("ticket") else None


def facts(v, s, info, show=None):
    return {"before": before(show), "duration": v["info"]["duration"], "kind": s["kind"], "label": named(v, s)["label"], "t": s["t"], "face": s["face"], **info.model_dump()}


@app.post("/api/question")
def question(body: Ask):
    v = ready_video(body.video)
    s = scene_of(v, body.scene)
    return ai.question(facts(v, s, body.info, body.show), folder(v["id"]) / s["image"])


@app.post("/api/answer")
def answer(body: Answer):
    v = ready_video(body.video)
    return ai.memory(facts(v, scene_of(v, body.scene), body.info, body.show), body.question, body.answer, body.again)


class NewTicket(BaseModel):
    video: str
    front: int
    scenes: List[int] = Field(min_length=1, max_length=4)
    style: Literal["film", "neon", "poster"]
    info: Info
    question: Optional[str] = Field(None, max_length=200)
    answer: Optional[str] = Field(None, max_length=1100)
    back_text: str = Field("", max_length=80)
    moods: List[str] = []
    emphasis: Literal["music", "moment", "unclear"] = "unclear"
    show: Optional[str] = Field(None, max_length=40)


def ticket_view(t):
    base = f"/media/{t['id']}/"
    cut_of(t["id"], t["scenes"][t["front"]])  # 앞면부터 오린다
    return {**t, "scenes": [{**s, "image": base + s["image"], "clip": base + s["clip"], **cut_of(t["id"], s)} for s in t["scenes"]]}


@app.post("/api/tickets")
def make_ticket(body: NewTicket):
    v = ready_video(body.video)
    if body.front not in body.scenes:
        raise HTTPException(422, "앞면 장면을 골라 주세요")
    chosen = sorted(dict.fromkeys(body.scenes), key=lambda n: (config.KINDS[scene_of(v, n)["kind"]]["play"], v["scenes"][n]["t"]))
    d = folder(v["id"])
    clips = list(cutters.map(lambda n: cut_clip(v, n), chosen))
    keep = [{**{k: named(v, v["scenes"][n])[k] for k in ("kind", "label", "t", "image", "focus")}, "clip": name, "length": sec} for n, (name, sec) in zip(chosen, clips)]
    t = {"id": v["id"], "no": store.next_number("ticket"), "created": config.today(), **body.info.model_dump(), "style": body.style,
         "front": chosen.index(body.front), "scenes": keep, "question": body.question, "answer": body.answer, "back_text": body.back_text.strip(),
         "moods": [m for m in body.moods if m in config.MOODS], "emphasis": body.emphasis, "show": body.show, "from": (before(body.show) or {}).get("id")}
    store.put("ticket", t["id"], t)
    store.delete("video", v["id"])
    store.delete("song", v["id"])
    if v["id"] in digging:
        digging.pop(v["id"]).result()
    # 장면만 남기고 올린 원본과 쓰지 않은 그림은 지운다
    used = {s["image"] for s in keep} | {s["clip"] for s in keep} | {a + s["image"][1:].replace(".jpg", end) for s in keep for a, end in (("p", ".webp"), ("q", ".webp"), ("p", ".none"))}
    for f in d.iterdir():
        if f.name not in used and not (f.name[0] == "x" and (heavy.active(v["id"]) if config.SPLIT else cutout.working(d))):
            f.unlink(missing_ok=True)
    return ticket_view(t)


@app.get("/api/tickets")
def tickets():
    return [ticket_view(t) for t in store.all_("ticket")]


class Edit(BaseModel):
    style: Optional[Literal["film", "neon", "poster"]] = None
    back_text: Optional[str] = Field(None, max_length=80)
    front: Optional[int] = None
    title: Optional[str] = Field(None, min_length=1, max_length=60)
    artist: Optional[str] = Field(None, max_length=40)
    venue: Optional[str] = Field(None, max_length=40)
    date: Optional[str] = Field(None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")

    _tidy = field_validator("title", "artist", "venue", mode="before")(one_line)
    _day = field_validator("date")(real_day)


@app.patch("/api/tickets/{id_}")
def edit_ticket(id_: str, body: Edit):
    t = need("ticket", id_, "티켓")
    change = body.model_dump(exclude_none=True)
    if not 0 <= change.get("front", 0) < len(t["scenes"]):
        raise HTTPException(422, "없는 장면이에요")
    return ticket_view(store.update("ticket", id_, **change))


@app.delete("/api/tickets/{id_}")
def delete_ticket(id_: str):
    need("ticket", id_, "티켓")
    store.delete("ticket", id_)
    forget(id_)
    return {"ok": True}


# ---------- 취향과 초대장 ----------
class Prefs(BaseModel):
    artists: List[str] = Field([], max_length=3)
    price: Literal["free", "under30000", "any"] = "any"
    invites: bool = True

    @field_validator("artists")
    @classmethod
    def tidy(cls, x):
        names = [re.sub(r"\s+", " ", a).strip()[:40] for a in x]
        return list(dict.fromkeys(a for a in names if a))


def prefs_now():
    return store.get("prefs", "me") or {**Prefs().model_dump(), "set": False}


@app.get("/api/prefs")
def get_prefs():
    return prefs_now()


@app.put("/api/prefs")
def put_prefs(body: Prefs):
    return store.put("prefs", "me", {**body.model_dump(), "set": True})


def going_now():
    """가기로 한 공연. 다녀와서 티켓으로 남긴 공연은 뺀다."""
    shows = {c["id"]: c for c in concerts.load()[0]}
    made = {t.get("show") for t in store.all_("ticket")}
    today, now = config.today(), datetime.now().strftime("%H:%M")
    out = []
    for r in store.all_("reply"):
        c = shows.get(r["id"]) or r.get("show")  # 공연 목록에서 빠지거나 이름이 바뀌어도 간 공연은 남는다
        if r["go"] and c and r["id"] not in made:
            been = c["date"] < today or (c["date"] == today and now >= (c["time"] or "")[:5])
            out.append({**c, "id": r["id"], "been": been, "artist": r.get("artist") or (c["artists"][0] if len(c["artists"]) == 1 else "")})
    return sorted(out, key=lambda c: c["date"])


@app.get("/api/going/{id_}")
def going_one(id_: str):
    """다녀온 공연으로 티켓을 만들 때 미리 채울 정보와, 그 공연에 초대한 앞 티켓."""
    c = next((c for c in going_now() if c["id"] == id_), None)
    if not c:
        raise HTTPException(404, "가기로 한 공연을 찾을 수 없어요")
    t = before(id_)
    return {**c, "before": ticket_view(t) if t else None}


@app.get("/api/invite")
def invite():
    """지금 가장 먼저 알릴 공연 하나. 맞는 공연이 없으면 비어 있다."""
    prefs, mine, (shows, _) = prefs_now(), store.all_("ticket"), concerts.load()
    out = {"on": prefs["invites"], "invite": None, "going": going_now()}
    if not prefs["invites"]:
        return out
    found = recommend.recommend(mine, prefs, shows, {r["id"] for r in store.all_("reply")})
    if found:
        r = found[0]
        plain = recommend.reason(r)
        t = r["ticket"]
        key = f"{r['concert']['id']}-{t['id'] if t else ''}-{r['tier']}"
        line = store.get("line", key)
        about = [t["title"], t.get("venue"), t["artist"]] if t else None  # 티켓에 적힌 글을 고치면 초대 한 줄도 다시 쓴다
        # 규칙으로 쓴 줄은 저장하지 않는다. 나중에 AI가 연결되면 다시 쓴다.
        if not line or line["plain"] != plain or line["back"] != (t or {}).get("back_text") or line.get("about") != about:
            line = {**ai.invite_line(r, plain), "plain": plain, "back": (t or {}).get("back_text"), "about": about}
            if line["source"] == "ai":
                store.put("line", key, line)
        out["invite"] = {"concert": r["concert"], "tier": r["tier"], "over_price": r["over_price"], "reason": line["line"], "source": line["source"],
                         "ticket": ticket_view(t) if t else None, "left": len(found) - 1,
                         "word": recommend.word_for(r["concert"], r["artist"], concerts.words()[0])}  # 적힌 그대로. AI에 보내지 않는다
    return out


class Reply(BaseModel):
    go: bool


@app.post("/api/invite/{id_}")
def reply(id_: str, body: Reply):
    c = next((c for c in concerts.load()[0] if c["id"] == id_), None)
    if not c:
        raise HTTPException(404, "공연을 찾을 수 없어요")
    found = recommend.recommend(store.all_("ticket"), prefs_now(), concerts.load()[0])
    r = next((r for r in found if r["concert"]["id"] == id_), {"ticket": None, "artist": None})
    who = next((a for a in c["artists"] if r["artist"] and recommend.same(a, r["artist"])), None)
    store.put("reply", id_, {"id": id_, "go": body.go, "show": c, "ticket": (r["ticket"] or {}).get("id"), "artist": who})  # 어느 티켓이 부른 공연인지 남긴다
    return invite()


@app.delete("/api/invite/{id_}")
def undo_reply(id_: str):
    store.delete("reply", id_)
    return invite()


@app.get("/api/status")
def status():
    shows, bad = concerts.load()
    return {"ai": ai.state, "max_seconds": config.MAX_SECONDS, "max_bytes": config.MAX_BYTES, "genres": config.GENRES, "public": config.PUBLIC, "keep_days": config.KEEP_DAYS, "concerts": len(shows), "examples": sum(c["example"] for c in shows), "problems": bad + concerts.words()[1],
            "artists": sorted({a for c in shows if c["region"] == "부산" for a in c["artists"]})}


# ---------- 파일 ----------
@app.get("/media/{id_}/{name}")
def media_file(id_: str, name: str):
    if not re.fullmatch(r"[a-z]\d{0,3}(-\d{1,6}-\d{1,5})?\.[a-z0-9]{3,4}", name) or not (folder(id_) / name).is_file():
        raise HTTPException(404, "파일을 찾을 수 없어요")
    if not store.get("ticket", id_):  # 티켓이 아니면 만드는 중인 내 영상이어야 한다
        need("video", id_, "파일")
    return FileResponse(folder(id_) / name)


@app.middleware("http")
async def fresh(request, call_next):
    """공개로 켰으면 브라우저마다 이름표를 붙여 자기 티켓만 보게 한다. 화면 파일은 고치면 바로 보이도록 매번 새로 확인하게 한다."""
    tag = request.cookies.get("ticket_me", "")
    known = bool(re.fullmatch(r"[0-9a-f]{32}", tag))
    if config.PUBLIC:
        tag = tag if known else secrets.token_hex(16)
        store.me.set(tag)
    r = await call_next(request)
    if config.PUBLIC and not known:
        r.set_cookie("ticket_me", tag, max_age=config.KEEP_DAYS * 86400, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    if not request.url.path.startswith("/media/"):
        r.headers["Cache-Control"] = "no-cache"
    return r


app.mount("/", StaticFiles(directory=config.STATIC, html=True), name="static")
