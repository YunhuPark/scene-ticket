"""공연 목록(data/concerts.csv)과 가수의 한마디(data/artist_words.csv)를 읽는다. 엑셀에서 고쳐도 읽히게 두 가지 글자 형식을 받는다.

빈칸은 '모름'으로 두고 절대 채워 넣지 않는다. 잘못 적은 줄은 건너뛰고 이유를 알려 준다.
"""
import csv
import hashlib
import io
import re
from datetime import date

from . import config

_cache = {}
EXAMPLE = ("예", "Y", "y", "가상")


def _split(text):
    return [p.strip() for p in (text or "").split("/") if p.strip()]


def _day(text):
    m = re.fullmatch(r"\s*(\d{4})\D+(\d{1,2})\D+(\d{1,2})\D*", text or "")
    return date(*map(int, m.groups())).isoformat() if m else None


def _price(text):
    text = (text or "").strip().removesuffix("부터")
    if not text:
        return None
    if text in ("무료", "0", "0원"):
        return 0
    digits = re.sub(r"[,원\s]", "", text)
    if not digits.isdigit():
        raise ValueError(f"가격 '{text}'은 숫자로 적어 주세요")
    return int(digits)


def _row(r):
    name, day = (r.get("공연이름") or "").strip(), None
    if not name:
        raise ValueError("공연이름이 비어 있어요")
    try:
        day = _day(r.get("날짜"))
    except ValueError:
        pass
    if not day:
        raise ValueError("날짜를 2027-01-09처럼 적어 주세요")
    genres, moods = _split(r.get("분야")), _split(r.get("분위기"))
    odd = [g for g in genres if g not in config.GENRES] + [m for m in moods if m not in config.MOODS]
    if odd:
        raise ValueError(f"모르는 분야나 분위기예요: {', '.join(odd)}")
    link = (r.get("예매링크") or "").strip()
    if link and not re.match(r"https?://", link):
        raise ValueError("예매링크는 https://로 시작해야 해요")
    opens = (r.get("예매시작") or "").strip()
    return {
        "id": hashlib.sha1(f"{name}|{day}|{r.get('장소')}".encode()).hexdigest()[:10],
        "name": name, "artists": _split(r.get("출연")), "genres": genres, "moods": moods,
        "date": day, "time": (r.get("시간") or "").strip() or None, "venue": (r.get("장소") or "").strip() or None,
        "region": (r.get("지역") or "").strip(), "price": _price(r.get("가격")), "price_from": (r.get("가격") or "").strip().endswith("부터"),
        "opens": _day(opens) or opens or None, "link": link or None,
        "entry": (r.get("예약필요") or "").strip() or None, "source": (r.get("출처") or "").strip() or None,
        "example": (r.get("예시") or "").strip() in EXAMPLE,
    }


def _word(r):
    """가수가 부산에 대해 한 말 한 줄. 진짜 말은 출처가 있어야만 받는다."""
    f = lambda k: (r.get(k) or "").strip()
    artist, text, link = f("가수"), f("한마디").strip('"“”'), f("출처링크")
    if not artist or not text:
        raise ValueError("가수와 한마디를 모두 적어 주세요")
    example = f("예시") in EXAMPLE
    if not example and not f("출처"):
        raise ValueError(f"{artist}의 말에 출처가 없어요. 어디에서 한 말인지 적어 주세요")
    if len(text) > 80:
        raise ValueError(f"{artist}의 말이 길어요. 80자 안으로 짧게 옮겨 주세요")
    if link and not re.match(r"https?://", link):
        raise ValueError("출처링크는 https://로 시작해야 해요")
    try:
        day = _day(f("말한날"))
    except ValueError:
        day = None
    if f("말한날") and not day:
        raise ValueError("말한날을 2027-01-09처럼 적어 주세요")
    return {"artist": artist, "text": text, "place": f("추천장소") or None, "source": f("출처") or None, "link": link or None, "date": day, "example": example}


def _load(path, make):
    """(읽은 것, 고쳐야 할 줄 설명). 파일이 바뀌었을 때만 다시 읽는다."""
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    if _cache.get(path, (None,))[0] == key:
        return _cache[path][1]
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949", "replace")
    good, bad = [], []
    for n, r in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        if not any((v or "").strip() for v in r.values() if isinstance(v, str)):
            continue
        try:
            good.append(make(r))
        except ValueError as e:
            bad.append(f"{n}번째 줄: {e}")
    _cache[path] = key, (good, bad)
    return good, bad


def load():
    """(공연 목록, 고쳐야 할 줄 설명)"""
    try:
        return _load(config.CONCERTS, _row)
    except FileNotFoundError:
        return [], ["공연 목록 파일(data/concerts.csv)이 없어요"]


def words():
    """(가수들이 부산에 남긴 말, 고쳐야 할 줄 설명). 파일이 없으면 그 칸을 안 보여 줄 뿐이다."""
    try:
        good, bad = _load(config.WORDS, _word)
    except FileNotFoundError:
        return [], []
    return good, ["가수의 한마디 " + b for b in bad]
