"""기록 저장. 컴퓨터 한 대에서 돌 때는 SQLite 파일 하나에, Google Cloud에서는 Firestore에 둔다."""
import json
import sqlite3
import threading
import time
from collections import Counter
from contextlib import closing
from contextvars import ContextVar

from . import cloud, config

_lock = threading.RLock()
me = ContextVar("me", default="")   # 지금 요청한 사람. 내 컴퓨터에서 혼자 쓸 때는 비어 있다
MINE = {"ticket", "prefs", "reply", "line", "counter"}   # 사람마다 따로 두는 기록. 영상은 뒤에서도 다루므로 주인을 안에 적는다
_used = {"day": None, "n": Counter()}


def _k(kind):
    return f"{kind}:{me.get()}" if me.get() and kind in MINE else kind


def allow(name, limit):
    """오늘 쓴 횟수를 세고, 한도 안이면 True."""
    day = config.today()
    with _lock:
        if config.SHARED:  # 서버가 꺼졌다 켜져도, 다른 서버가 써도 이어서 센다
            n = get("used", f"{day} {name}", 0)
            if n < limit:
                put("used", f"{day} {name}", n + 1)
            return n < limit
        if _used["day"] != day:
            _used.update(day=day, n=Counter())
        if _used["n"][name] >= limit:
            return False
        _used["n"][name] += 1
        return True


def _month():
    return time.strftime("%Y-%m", time.gmtime(time.time() - 8 * 3600))  # 무료 사용량은 미국 서부 시간으로 달이 바뀔 때 새로 찬다


def spent():
    """이번 달에 무거운 서버를 쓴 초."""
    return get("used", "heavy " + _month(), 0)


def spend(seconds):
    with _lock:
        put("used", "heavy " + _month(), round(spent() + seconds))


def old_tickets(before):
    """before(초)보다 먼저 만든, 공개 방문자의 티켓 (종류, id)."""
    if config.DOCS:
        return cloud.old("ticket:", before)
    with _lock, closing(_connect()) as con:
        return con.execute("SELECT kind,id FROM docs WHERE kind LIKE 'ticket:%' AND created<?", (before,)).fetchall()


def _connect():
    config.DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB)
    con.execute("CREATE TABLE IF NOT EXISTS docs(kind TEXT, id TEXT, created REAL, body TEXT, PRIMARY KEY(kind,id))")
    return con


def put(kind, id_, body):
    if config.DOCS:
        cloud.put(_k(kind), id_, body)
        return body
    with _lock, closing(_connect()) as con, con:
        con.execute(
            "INSERT INTO docs VALUES(?,?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body",
            (_k(kind), id_, time.time(), json.dumps(body, ensure_ascii=False)),
        )
    return body


def get(kind, id_, default=None):
    if config.DOCS:
        body = cloud.get(_k(kind), id_)
        return default if body is None else body
    with _lock, closing(_connect()) as con:
        row = con.execute("SELECT body FROM docs WHERE kind=? AND id=?", (_k(kind), id_)).fetchone()
    return json.loads(row[0]) if row else default


def update(kind, id_, **changes):
    with _lock:
        body = get(kind, id_)
        if body is None:
            return None
        body.update(changes)
        return put(kind, id_, body)


def all_(kind):
    """새로 만든 것부터."""
    if config.DOCS:
        return cloud.all_(_k(kind))
    with _lock, closing(_connect()) as con:
        rows = con.execute("SELECT body FROM docs WHERE kind=? ORDER BY created DESC, rowid DESC", (_k(kind),)).fetchall()
    return [json.loads(r[0]) for r in rows]


def delete(kind, id_):
    if config.DOCS:
        return cloud.delete(_k(kind), id_)
    with _lock, closing(_connect()) as con, con:
        con.execute("DELETE FROM docs WHERE kind=? AND id=?", (_k(kind), id_))


def next_number(name):
    with _lock:
        n = get("counter", name, 0) + 1
        put("counter", name, n)
        return n
