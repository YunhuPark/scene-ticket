"""어떤 공연으로 초대할지 고른다. AI 없이 정해진 순서대로만 고르므로 결과를 설명할 수 있다.

1 내가 고른 가수 → 티켓으로 남긴 가수 / 2 비슷한 음악 / 3 비슷한 순간 / 4 없으면 알리지 않음
답에서 분위기나 함께한 사람이 중요했다면 2와 3의 순서만 바뀐다.
"""
import re
from collections import Counter

from . import config


# 같은 가수를 다르게 적는 이름. 공연을 새로 넣을 때 필요하면 여기에 한 줄 더한다.
OTHER_NAMES = [("LUCY", "루시"), ("N.Flying", "엔플라잉"), ("Redoor", "리도어"), ("AxMxP", "에이엠피"), ("해서웨이", "hathaw9y"),
               ("SUPER JUNIOR-83z", "슈퍼주니어-83z"), ("정한", "JEONGHAN"), ("조슈아", "JOSHUA"), ("이수", "엠씨더맥스 이수", "이수(엠씨더맥스)")]


def _plain(name):
    return re.sub(r"[\s.\-]+", "", name).casefold()


_ONE_NAME = {_plain(n): _plain(names[0]) for names in OTHER_NAMES for n in names}


def same(a, b):
    a, b = _plain(a), _plain(b)
    return _ONE_NAME.get(a, a) == _ONE_NAME.get(b, b)


def ticket_moods(t):
    from_scene = config.KINDS[t["scenes"][t["front"]]["kind"]]["mood"]
    return list(dict.fromkeys(t.get("moods", []) + ([from_scene] if from_scene else [])))


def fits_price(price, limit):
    """모르는 가격은 '무료만', '3만 원까지'에 맞는지 알 수 없으므로 뺀다."""
    if limit == "any":
        return True
    return price is not None and price <= (0 if limit == "free" else 30000)


def _best_ticket(tickets, tags, of):
    """새 티켓일수록 조금 더 무겁게 보고, 가장 많이 겹치는 티켓을 찾는다."""
    best = None
    for i, t in enumerate(tickets):
        shared = [x for x in of(t) if x in tags]
        if shared:
            score = len(shared) + 0.5 / (i + 1)
            if best is None or score > best[0]:
                best = (score, t, shared)
    return best


def recommend(tickets, prefs, concerts, hidden=(), today=None):
    """tickets는 새로 만든 것부터. 알릴 공연을 좋은 순서로 돌려준다."""
    today = today or config.today()
    limit = prefs.get("price", "any")
    picked = prefs.get("artists", [])
    emphasis = next((t["emphasis"] for t in tickets if t.get("emphasis") in ("music", "moment")), "music")
    second, third = ("moment", "music") if emphasis == "moment" else ("music", "moment")
    order = {"picked": 0, "ticket": 1, second: 2, third: 3}
    picked_genres = Counter(g for c in concerts for a in c["artists"] if any(same(a, p) for p in picked) for g in set(c["genres"]))

    out = []
    for c in concerts:
        if c["region"] != "부산" or c["date"] < today or c["id"] in hidden:
            continue
        hit = next((p for p in picked if any(same(p, a) for a in c["artists"])), None)
        if hit:
            own = next((t for t in tickets if same(t["artist"], hit)), None)
            out.append({"concert": c, "tier": "picked", "score": 1, "artist": hit, "shared": [],
                        "ticket": own or (tickets[0] if tickets else None), "over_price": not fits_price(c["price"], limit)})
            continue
        if not fits_price(c["price"], limit):
            continue
        own = next((t for t in tickets if t["artist"] and any(same(t["artist"], a) for a in c["artists"])), None)
        if own:
            out.append({"concert": c, "tier": "ticket", "score": 1, "artist": own["artist"], "shared": [], "ticket": own, "over_price": False})
            continue
        music = _best_ticket(tickets, c["genres"], lambda t: t["genres"])
        if not music and any(g in picked_genres for g in c["genres"]):
            shared = [g for g in c["genres"] if g in picked_genres]
            music = (len(shared) * 0.5, tickets[0] if tickets else None, shared)
        moment = _best_ticket(tickets, c["moods"], ticket_moods)
        options = {"music": music, "moment": moment}
        tier = second if options[second] else third if options[third] else None
        if tier:
            extra = options["moment" if tier == "music" else "music"]
            score, ticket, shared = options[tier]
            out.append({"concert": c, "tier": tier, "score": score + (0.3 * extra[0] if extra else 0), "artist": None, "shared": shared, "ticket": ticket, "over_price": False})
    out.sort(key=lambda r: (order[r["tier"]], bool(r["concert"].get("example")), -r["score"], r["concert"]["date"]))  # 같은 순위면 실제 공연이 예시보다 먼저
    return out


def word_for(concert, artist, words):
    """초대장에 함께 보여 줄, 이 공연에 나오는 가수가 부산에 남긴 말. 초대 이유가 된 가수의 말이 먼저다."""
    for a in [artist, *concert["artists"]]:
        said = [w for w in words if a and same(w["artist"], a) and any(same(a, x) for x in concert["artists"])]
        if said:  # 진짜 말이 있으면 예시보다 먼저
            w = min(said, key=lambda w: w["example"])
            return {**w, "title": f"{a}{_josa(a, '이', '가')} 부산에 남긴 말"}
    return None


def _josa(word, with_, without):
    code = ord(word[-1]) - 0xAC00 if word else -1
    return with_ if 0 <= code < 11172 and code % 28 else without


def reason(r):
    """왜 어울리는지 한 줄. 아는 사실만 쓴다."""
    if r["tier"] == "picked":
        a = r["artist"]
        return f"보고 싶다고 고른 {a}{_josa(a, '이', '가')} 부산에 와요"
    if r["tier"] == "ticket":
        a = r["artist"]
        return f"티켓으로 남긴 {a}{_josa(a, '을', '를')} 부산에서 다시 볼 수 있어요"
    if r["tier"] == "music":
        g = r["shared"][0]
        return f"{g} 공연을 티켓으로 남기셨네요. 비슷한 음악이에요" if r["ticket"] and g in r["ticket"]["genres"] else f"고른 가수와 같은 {g} 공연이에요"
    words = {"떼창": "다 같이 소리치던 순간을 남기셨네요. 함께 부르는 공연이에요", "신남": "신나던 순간을 남기셨네요. 이 공연도 신나요",
             "가까움": "가수가 가까이 보이던 순간을 남기셨네요. 가까이서 보는 무대예요", "잔잔함": "잔잔한 순간을 남기셨네요. 조용히 듣기 좋은 공연이에요",
             "감동": "뭉클했던 순간을 남기셨네요. 이 공연도 마음에 남을 거예요", "몽환": "꿈같던 순간을 남기셨네요. 비슷한 분위기의 공연이에요",
             "야외": "탁 트인 곳의 순간을 남기셨네요. 이번에도 야외 무대예요", "함께": "함께한 순간을 남기셨네요. 같이 가기 좋은 공연이에요"}
    return words[r["shared"][0]]
