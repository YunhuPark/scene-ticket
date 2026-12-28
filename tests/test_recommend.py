import pytest

from app import concerts, config, recommend


def show(id_, **k):
    return {"id": id_, "name": id_, "artists": [], "genres": [], "moods": [], "date": "2027-01-10", "region": "부산", "price": 0, **k}


def tick(**k):
    return {"id": "t", "title": "t", "artist": "", "genres": [], "moods": [], "front": 0, "scenes": [{"kind": "custom"}], "emphasis": "unclear", "back_text": "", **k}


def ids(tickets, prefs, shows, **k):
    return [r["concert"]["id"] for r in recommend.recommend(tickets, prefs, shows, today="2027-01-07", **k)]


SHOWS = [show("순간", moods=["떼창"]), show("음악", genres=["록"]), show("티켓가수", artists=["나밴드"]), show("고른가수", artists=["가 밴드"], price=90000, date="2027-02-20")]
MINE = tick(artist="나밴드", genres=["록"], scenes=[{"kind": "crowd"}])


def test_order_is_picked_then_ticket_then_music_then_moment():
    assert ids([MINE], {"artists": ["가밴드"], "price": "any"}, SHOWS) == ["고른가수", "티켓가수", "음악", "순간"]


def test_people_or_mood_swaps_only_second_and_third():
    assert ids([{**MINE, "emphasis": "moment"}], {"artists": ["가밴드"]}, SHOWS) == ["고른가수", "티켓가수", "순간", "음악"]


def test_picked_artist_passes_price_limit_but_is_marked():
    r = recommend.recommend([], {"artists": ["가밴드"], "price": "free"}, SHOWS, today="2027-01-07")
    assert [x["concert"]["id"] for x in r] == ["고른가수"] and r[0]["over_price"] and r[0]["ticket"] is None


def test_picked_artist_without_own_ticket_uses_latest_ticket():
    new, old = tick(id="새것"), tick(id="옛것")
    assert recommend.recommend([new, old], {"artists": ["가밴드"]}, SHOWS, today="2027-01-07")[0]["ticket"]["id"] == "새것"


def test_price_from_and_real_shows_first():
    assert concerts._price("30000부터") == 30000 and concerts._price("") is None
    shows = [show("예시", genres=["록"], example=True), show("실제", genres=["록"], example=False, date="2027-02-20")]
    r = recommend.recommend([MINE], {"artists": [], "price": "any"}, shows, today="2027-01-07")
    assert [x["concert"]["id"] for x in r] == ["실제", "예시"]


@pytest.mark.parametrize("price,limit,ok", [(0, "free", True), (1, "free", False), (30000, "under30000", True), (30001, "under30000", False), (None, "free", False), (None, "under30000", False), (None, "any", True)])
def test_price(price, limit, ok):
    assert recommend.fits_price(price, limit) is ok


def test_never_other_city_past_hidden_or_unrelated():
    shows = [show("서울", region="서울", genres=["록"]), show("지난", date="2027-01-06", genres=["록"]), show("숨김", genres=["록"]), show("무관", genres=["국악"])]
    assert ids([MINE], {}, shows, hidden={"숨김"}) == []
    assert ids([], {}, SHOWS) == []


def test_every_recommendation_has_a_reason():
    shows, _ = concerts.load()
    every = [tick(artist=a, genres=[g], moods=[m], emphasis=e) for a, g, m, e in zip(["파도우체국", "", "", ""], ["록", "재즈", "R&B", "뮤지컬"], ["함께", "야외", "몽환", "감동"], ["music", "moment", "unclear", "moment"])]
    for t in every:
        for r in recommend.recommend([t], {"artists": ["루미에이트"]}, shows, today="2027-01-07"):
            assert len(recommend.reason(r)) > 5


def test_josa():
    r = {"tier": "picked", "artist": "종이배"}
    assert "종이배가" in recommend.reason(r) and "한겨울밤이" in recommend.reason({**r, "artist": "한겨울밤"})


def test_list_has_marked_examples_and_sourced_real_shows():
    shows, bad = concerts.load()
    examples, real = [c for c in shows if c["example"]], [c for c in shows if not c["example"]]
    assert len(examples) == 20 and real and not bad and len({c["id"] for c in shows}) == len(shows)
    assert all(c["region"] == "부산" and c["date"] >= "2027-01-07" for c in examples)
    assert all(c["region"] == "부산" and c["source"] and c["link"] and c["genres"] for c in real)


HEAD = "공연이름,출연,분야,분위기,날짜,시간,장소,지역,가격,예매시작,예매링크,예약필요,출처,예시\n"


@pytest.mark.parametrize("enc", ["utf-8-sig", "cp949"])
def test_excel_file_and_bad_rows(tmp_path, monkeypatch, enc):
    f = tmp_path / "c.csv"
    f.write_bytes((HEAD + "가,나/다,록,떼창,2027. 1. 9,,,부산,\"25,000원\",,,,,\n이름만,,,,,,,,,,,,,\n나,,이상한분야,,2027-01-09,,,부산,,,,,,\n다,,,,2027-01-09,,,부산,,,javascript:x,,,\n라,,,,2027-02-30,,,부산,,,,,,\n").encode(enc))
    monkeypatch.setattr(config, "CONCERTS", f)
    good, bad = concerts.load()
    assert [(c["name"], c["date"], c["price"], c["time"]) for c in good] == [("가", "2027-01-09", 25000, None)]
    assert [b[0] for b in bad] == ["3", "4", "5", "6"]


def test_words_need_a_source_unless_example(tmp_path, monkeypatch):
    f = tmp_path / "w.csv"
    f.write_text("가수,한마디,추천장소,출처,출처링크,말한날,예시\n"
                 "가,바다가 좋아요,광안리,,,,예\n"
                 "가,진짜 한 말이에요,,어느 인터뷰,https://example.com,2026-10-01,\n"
                 "나,출처 없는 말,,,,,\n"
                 f"다,{'아' * 81},,인터뷰,,,\n", encoding="utf-8-sig")
    monkeypatch.setattr(config, "WORDS", f)
    good, bad = concerts.words()
    assert [w["text"] for w in good] == ["바다가 좋아요", "진짜 한 말이에요"]
    assert len(bad) == 2 and "출처" in bad[0] and "80자" in bad[1]
    monkeypatch.setattr(config, "WORDS", tmp_path / "none.csv")
    assert concerts.words() == ([], [])


def test_word_belongs_to_an_artist_of_that_concert():
    word = lambda a, text, example=True: {"artist": a, "text": text, "example": example}
    words = [word("가", "예시"), word("나", "나의 말"), word("가", "진짜", False)]
    show_ = {"artists": ["가", "나"]}
    assert recommend.word_for(show_, "나", words)["text"] == "나의 말", "초대 이유가 된 가수가 먼저"
    assert recommend.word_for(show_, None, words)["text"] == "진짜", "진짜 말이 예시보다 먼저"
    assert recommend.word_for({"artists": ["다"]}, "가", words) is None, "안 나오는 가수의 말은 붙이지 않는다"


def test_every_example_word_is_marked_and_used():
    shows, words = concerts.load()[0], concerts.words()
    assert not words[1] and all(w["example"] and w["place"] for w in words[0])
    assert {w["artist"] for w in words[0]} == {a for c in shows if c["example"] for a in c["artists"]}


@pytest.mark.parametrize("typed,name", [("루시", "LUCY"), ("lucy", "LUCY"), ("엔플라잉", "N.Flying"), ("n flying", "N.Flying"), ("리도어", "Redoor"), ("장 범준", "장범준"), ("엠씨더맥스 이수", "이수")])
def test_artist_typed_another_way(typed, name):
    assert recommend.same(typed, name) and not recommend.same(typed, "파도우체국")


def test_every_real_artist_brings_their_own_show():
    shows, _ = concerts.load()
    real = [c for c in shows if not c["example"]]
    today = min(c["date"] for c in real)
    for a in {a for c in real for a in c["artists"]}:
        for tickets, picked in (([tick(artist="디제이 갈매기")], [a]), ([tick(artist=a)], [])):
            first = recommend.recommend(tickets, {"artists": picked, "price": "any"}, shows, today=today)[0]["concert"]
            assert not first["example"] and a in first["artists"]
