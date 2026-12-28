"""오래 걸리는 일(영상 분석, 사람 오리기, 가사 듣기)을 따로 켜지는 무거운 서버에 맡긴다. 일하는 동안만 사용량이 쌓인다."""
import logging
import os
import subprocess
import sys
import threading
import time

from . import cloud, config, store

log = logging.getLogger("ticket.heavy")
_lock = threading.Lock()
_warmed = 0.0


def active(id_):
    """이 영상을 맡은 서버가 일하는 중인가. 약속한 시간이 지나면 멈춘 것으로 본다."""
    return (store.get("job", id_) or {}).get("until", 0) > time.time()


def room():
    """이번 달 무료 사용량이 남았나. 지금 일하는 서버들이 쓸 만큼도 미리 뺀다."""
    now = sum(j["until"] > time.time() for j in store.all_("job"))
    return store.spent() + (now + 1) * config.JOB_GUESS <= config.FREE_SECONDS


def start(id_):
    """일을 맡기고, 지금 일하는 중이면 True. 자꾸 실패하는 영상은 세 번까지만 맡긴다."""
    with _lock:
        j = store.get("job", id_) or {"id": id_, "until": 0, "tries": 0}
        if j["until"] > time.time():
            return True
        if j["tries"] >= 3 or not room():
            return False
        store.put("job", id_, {"id": id_, "until": time.time() + config.JOB_LIMIT, "tries": j["tries"] + 1})
        try:
            if config.SPLIT == "local":  # 내 컴퓨터에서 나눠 돌려 볼 때
                subprocess.Popen([sys.executable, "-m", "app.job", id_], cwd=config.ROOT, env={**os.environ, "TICKET_SPLIT": "", "TICKET_HELPER": "1"})
            else:
                cloud.send("/run/" + id_)
        except Exception:
            log.exception("무거운 서버를 켜지 못했어요")
            store.put("job", id_, {"id": id_, "until": 0, "tries": j["tries"] + 1})
            return False
        return True


def warm():
    """곧 영상이 올라올 것 같으면 무거운 서버를 미리 깨운다. 켜지는 데 오래 걸려서 올리는 동안 준비시킨다."""
    global _warmed
    with _lock:
        if config.SPLIT in ("", "local") or time.time() - _warmed < 600 or not room() or not store.allow("warm", 60):
            return
        _warmed = time.time()
    try:
        cloud.send("/ready")
    except Exception:
        log.exception("무거운 서버를 미리 깨우지 못했어요")
