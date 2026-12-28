"""무거운 서버가 하는 일. 서버에서는 줄에서 온 부탁(/run/영상번호)을 하나씩 하고, 내 컴퓨터에서 시험할 때는 python -m app.job 영상번호."""
import logging
import os
import re
import shutil
import sys
import time
from contextlib import asynccontextmanager

began = time.time()
os.environ.update(TICKET_SPLIT="", TICKET_HELPER="1")
from . import config, cutout, lyrics, main, store  # noqa: E402
from fastapi import FastAPI  # noqa: E402

log = logging.getLogger("ticket.job")


def run(id_):
    start = time.time()
    try:
        if not store.update("job", id_, until=start + config.JOB_LIMIT):  # 줄에서 기다린 시간은 빼고 센다
            return
        v = store.get("video", id_)
        if v and v["status"] == "working":
            main.look(v)
            log.info("장면 찾기까지 %d초", time.time() - start)
        # 일하는 동안 새로 고른 장면까지 다 오리고 나서 끝낸다
        while any([cutout.want(p)[1] for p in sorted(main.folder(id_).glob("s*.jpg"))]):
            cutout.rest(600)
        cutout.rest(600)
        main.ears.submit(int).result()  # 가사 듣기가 끝날 때까지
    except Exception:
        log.exception("일을 마치지 못했어요")
    finally:
        if id_ in main.originals:
            shutil.rmtree(main.originals.pop(id_).parent, ignore_errors=True)
        seconds = time.time() - start
        store.spend(seconds + 3)
        store.update("job", id_, until=0)
        log.info("모두 %d초", seconds)


@asynccontextmanager
async def _ready(_):
    """문을 열기 전에 모델을 불러 둔다. 그래야 첫 영상도 바로 시작한다."""
    if cutout.ready():
        cutout.load()
    if lyrics.ready():
        import faster_whisper  # noqa: F401
        with open(config.WHISPER / "model.bin", "rb") as f:  # 한 번 읽어 두면 다음에 빨리 열린다
            while f.read(1 << 24):
                pass
    store.spend(time.time() - began + 10)
    log.info("준비까지 %d초", time.time() - began)
    yield


server = FastAPI(lifespan=_ready, docs_url=None, redoc_url=None, openapi_url=None)


@server.post("/ready")
def ready():
    return {"ok": True}


@server.post("/run/{id_}")
def do(id_: str):
    if re.fullmatch(main.ID, id_):
        run(id_)
    return {"ok": True}  # 실패해도 줄이 같은 일을 또 보내지 않게 한다


logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
if __name__ == "__main__":
    if not re.fullmatch(main.ID, sys.argv[1]):
        raise SystemExit("영상 번호가 이상해요")
    run(sys.argv[1])
