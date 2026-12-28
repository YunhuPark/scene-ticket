"""영상 장면을 보고 질문을 만들고, 답을 티켓 뒷면으로 정리한다.

Claude에 연결돼 있으면 Claude가, 아니면 정해 둔 규칙이 대신한다. 어느 쪽이 했는지 source로 항상 알려 준다.
Claude에는 고른 장면 사진 한 장과 사용자가 적은 글만 보낸다. 영상 파일과 소리는 보내지 않는다.
"""
import base64
import logging
import os
import re
import time
from typing import List, Literal, Optional

from . import config, store
import anthropic
from pydantic import BaseModel, ValidationError

log = logging.getLogger("ticket.ai")
MODEL = os.environ.get("TICKET_AI_MODEL", "claude-opus-5-6")
state = {"mode": "unknown", "why": None}
_rest = {"until": 0.0}  # 연결이 안 될 때 화면마다 다시 기다리지 않도록 잠깐 쉰다

Mood = Literal["떼창", "신남", "가까움", "잔잔함", "감동", "몽환", "야외", "함께"]


class Question(BaseModel):
    question: str


class Memory(BaseModel):
    back_text: str
    moods: List[Mood]
    emphasis: Literal["music", "moment", "unclear"]
    followup: Optional[str]


class Reason(BaseModel):
    line: str


SYSTEM = """당신은 공연 티켓 앱에서 관객에게 말을 거는 사람입니다. 관객이 찍은 공연 영상이 티켓 앞면이 되고, 관객의 답이 뒷면의 한 줄 기록이 됩니다.
한국어 존댓말로, 친구처럼 편하고 짧게 씁니다.
주어진 사실과 사진에서 보이는 것만 말합니다. 곡 제목, 가수의 정체, 관객의 감정은 추측해서 단정하지 않습니다. 사진 속 인물이 누구인지 얼굴로 판단하지 않습니다."""


def _ask(shape, content, wait=40):
    """Claude에 한 번 묻는다. 쓸 수 없으면 None."""
    if os.environ.get("TICKET_AI", "on").lower() == "off":
        state.update(mode="rules", why="AI 연결을 꺼 두었어요")
        return None
    if os.environ.get("ANTHROPIC_API_KEY") == "none":  # 서버에 아직 열쇠를 넣지 않았다
        state.update(mode="rules", why="AI 열쇠를 아직 넣지 않았어요")
        return None
    if time.time() < _rest["until"]:
        return None
    who = store.me.get()  # 뒤에서 가사를 들을 때는 비어 있다
    if config.PUBLIC and not ((not who or store.allow("ai:" + who, config.MY_AI_A_DAY)) and store.allow("ai", config.AI_A_DAY)):
        return None
    pause = 60
    try:
        client = anthropic.Anthropic(timeout=wait, max_retries=1)
        r = client.beta.messages.parse(
            model=MODEL, max_tokens=4000, system=SYSTEM,
            thinking={"type": "adaptive"}, output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_format=shape, messages=[{"role": "user", "content": content}],
        )
        log.info("AI 사용량 %s: 입력 %d, 출력 %d", shape.__name__, r.usage.input_tokens, r.usage.output_tokens)
        if r.stop_reason != "end_turn" or r.parsed_output is None:
            raise ValueError(f"stop_reason={r.stop_reason}")
    except anthropic.AuthenticationError:
        why = "AI 로그인 정보가 맞지 않아요"
    except anthropic.PermissionDeniedError:
        why = "이 계정으로는 AI를 쓸 수 없어요"
    except anthropic.RateLimitError:
        why = "AI 사용량이 잠시 한도를 넘었어요"
    except anthropic.APIStatusError as e:
        why = "AI 충전 금액이 부족해요" if "credit balance" in str(e.message) else f"AI가 요청을 받지 않았어요 ({e.status_code})"
    except anthropic.APIConnectionError:
        why = "AI에 연결하지 못했어요"
    except (ValidationError, ValueError) as e:
        why = "AI 답을 읽지 못했어요"
        pause = 0
        log.warning("AI 답 형식 문제: %s", type(e).__name__)
    except (anthropic.AnthropicError, TypeError):
        why = "AI 로그인이 없거나 끝났어요"
    else:
        state.update(mode="ai", why=None)
        return r.parsed_output
    log.warning("규칙으로 대신함: %s", why)
    _rest["until"] = time.time() + pause
    state.update(mode="rules", why=why)
    return None


def _clean(text, limit):
    text = re.sub(r"\s+", " ", text or "").strip().strip('"“”')
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _facts(f):
    kind = f.get("label") or config.KINDS[f["kind"]]["label"]
    lines = [f"영상 길이: {int(f['duration'])}초", f"고른 장면: {kind} ({int(f['t'])}초 지점)", f"공연 이름: {f.get('title') or '모름'}",
             f"가수: {f.get('artist') or '모름'}", f"장소: {f.get('venue') or '모름'}", f"화면에서 얼굴이 차지하는 높이: {round(f.get('face', 0) * 100)}%"]
    if (f.get("before") or {}).get("back_text"):
        lines.append(f"지난번 다른 공연의 티켓에 관객이 남긴 기록(이번 일이 아님): {f['before']['back_text']}")
    return "\n".join(lines)


_PLAIN_ASK = """먼저 이 영상의 가장 남다른 점 하나만 짧게 짚습니다. 영상이 3분을 넘으면 한 곡을 길게 이어 찍은 점, 20초보다 짧으면 짧게 이 순간만 찍은 점, 얼굴이 20%를 넘으면 가수가 가까이 크게 보이는 점이 좋습니다. 그 밖에는 고른 장면의 종류나 사진에서 눈에 띄는 것 하나를 짚습니다. 조명 색을 늘어놓거나 몇 초 지점인지 말하지 않습니다.
이어서 찍은 이유, 함께 있던 사람, 그때의 마음처럼 관객만 답할 수 있는 것을 하나 묻습니다. 모두 합쳐 두 문장, 50자 안팎.
예) "이 노래는 끝까지 길게 찍으셨네요. 특별한 곡인가요?\""""
_NEXT_ASK = """이 관객은 지난 티켓을 보고 초대받아 이번 공연에 다녀왔습니다. 두 순간이 한 이야기로 이어지게 물어봅니다.
첫 문장에서 지난번에 남긴 기록을 "지난번엔 ~라고 하셨죠"처럼 짧게 되짚습니다. 기록에 없는 일은 보태지 않습니다.
둘째 문장에서 이번 장면은 그때와 어떻게 달랐는지, 또는 이번엔 어땠는지 하나만 묻습니다. 이번에도 같은 일이 있었다고 단정하지 않고, 조명 색을 늘어놓지 않습니다. 모두 합쳐 두 문장, 60자 안팎.
예) 지난 기록 "친구가 듣고 울었던 노래" → "지난번엔 친구가 노래를 듣고 울었다고 하셨죠. 이번 순간엔 어땠어요?\""""


def question(f, image=None):
    content = []
    last = (f.get("before") or {}).get("back_text")
    if image and image.exists():
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(image.read_bytes()).decode()}})
    content.append({"type": "text", "text": f"""{_facts(f)}

이 장면을 찍은 관객에게 그날의 기억을 꺼내 줄 질문을 하나만 만들어 주세요.
{_NEXT_ASK if last else _PLAIN_ASK}"""})
    got = _ask(Question, content)
    if got and got.question.strip():
        return {"question": _clean(got.question, 120), "source": "ai"}
    d = int(f["duration"])
    if last:
        q = f"지난번엔 “{_clean(last, 40)}”라고 남기셨죠. 이번 순간은 어땠어요?"
    elif d >= 180:
        q = f"{d // 60}분 넘게 이어서 찍으셨네요. 이 노래는 특별한 곡인가요?"
    elif f["kind"] == "crowd":
        q = "여기서 소리가 갑자기 커졌어요. 그때 무슨 일이 있었나요?"
    elif f["kind"] == "singer" and f.get("face", 0) >= 0.2:
        q = "가수가 이렇게 크게 보이는 순간을 담으셨네요. 그때 기분이 어땠어요?"
    elif f["kind"] == "chorus":
        q = "같은 가락이 크게 다시 나오는 순간이에요. 누구와 함께 듣고 있었나요?"
    elif d <= 20:
        q = f"{d}초만 짧게 찍으셨네요. 꼭 남기고 싶었던 순간인가요?"
    else:
        q = "이 장면을 티켓으로 고르셨네요. 어떤 순간이었나요?"
    return {"question": q, "source": "rules"}


_WORDS = {
    "떼창": ("떼창", "같이 불", "따라 불", "다 같이 부", "함께 불"), "신남": ("신나", "신났", "뛰", "춤", "재밌", "재미있", "미쳤", "흥"),
    "가까움": ("가까", "눈 마주", "눈맞", "앞자리", "맨 앞", "1열"), "잔잔함": ("잔잔", "조용", "편안", "차분"),
    "감동": ("울", "눈물", "감동", "뭉클", "벅차", "소름"), "몽환": ("꿈", "몽환", "아련"), "야외": ("야외", "바다", "하늘", "노을", "잔디"),
    "함께": ("친구", "엄마", "아빠", "가족", "언니", "오빠", "동생", "누나", "연인", "남친", "여친", "애인", "남편", "아내", "같이 간", "함께 간", "둘이"),
}
_MUSIC = ("노래", "곡", "가사", "목소리", "연주", "기타", "드럼", "음악", "라이브 실력")


def _by_rule(answer, asked_again):
    moods = [m for m, words in _WORDS.items() if any(w in answer for w in words)]
    music = any(w in answer for w in _MUSIC)
    emphasis = "moment" if "함께" in moods or (moods and not music) else "music" if music else "unclear"
    vague = len(re.sub(r"[\s.!?~ㅋㅎ]", "", answer)) < 5
    return {"back_text": _clean(answer.rstrip(" ."), 60), "moods": moods, "emphasis": emphasis,
            "followup": "조금만 더 들려주세요. 그때 누구와 있었고, 무엇이 가장 기억나나요?" if vague and not asked_again else None}


def memory(f, asked, answer, asked_again=False):
    """답 → 뒷면 한 줄, 분위기, 중요하게 여긴 것, (모호할 때만) 한 번 더 물을 말."""
    got = _ask(Memory, [{"type": "text", "text": f"""{_facts(f)}

우리가 한 질문: {asked}
관객의 답: {answer}

관객의 답을 티켓 뒷면에 남길 한 줄로 다듬어 주세요.
- back_text: 관객이 자기 일을 적은 말투로 35자 이내, 문장 끝에 마침표 없이. 관객이 말하지 않은 일이나 감정은 보태지 않습니다. 예) 답 "친구가 제일 좋아하는 곡이라 보내 주려고" → "친구에게 보내 주려고 찍은 노래"
- moods: 답에서 분명히 드러난 것만. 친구, 가족, 연인처럼 누군가가 나오면 "함께"를 넣습니다. 없으면 빈 목록
- emphasis: 이 관객이 다음 공연을 고를 때 무엇이 중요할지입니다. 함께한 사람, 영상을 전해 주고 싶은 사람, 그날의 분위기가 답의 이유라면 노래 이야기가 섞여 있어도 moment. 노래나 연주 자체가 좋아서라면 music. 알 수 없으면 unclear
- followup: {"null로 두세요" if asked_again else "답이 '네'처럼 너무 짧아 기록할 내용이 없을 때만 짧은 질문 하나, 아니면 null"}"""}])
    if got and got.back_text.strip():
        follow = None if asked_again else (_clean(got.followup, 100) or None)
        return {"back_text": _clean(got.back_text, 60), "moods": list(dict.fromkeys(got.moods)), "emphasis": got.emphasis, "followup": follow, "source": "ai"}
    return {**_by_rule(answer, asked_again), "source": "rules"}


def invite_line(r, plain):
    """초대 이유 한 줄을 티켓의 기록과 이어서 쓴다. plain은 규칙으로 쓴 한 줄."""
    c, t = r["concert"], r["ticket"]
    if not t:
        return {"line": plain, "source": "rules"}
    price = "모름" if c["price"] is None else "무료" if c["price"] == 0 else f"{c['price']:,}원" + ("부터" if c.get("price_from") else "")
    got = _ask(Reason, [{"type": "text", "text": f"""관객의 지난 티켓
- 공연: {t['title']} / 장소: {t.get('venue') or '모름'} / 가수: {t['artist'] or '모름'} / 분야: {', '.join(t['genres']) or '모름'}
- 앞면 장면: {t['scenes'][t['front']].get('label') or config.KINDS[t['scenes'][t['front']]['kind']]['label']}
- 뒷면 기록: {t['back_text'] or '없음'}

초대할 부산 공연
- {c['name']} / 출연: {', '.join(c['artists']) or '모름'} / 분야: {', '.join(c['genres'])} / 분위기: {', '.join(c['moods'])} / 가격: {price}

고른 이유: {plain}

지난 티켓의 순간과 새 공연을 잇는 초대 한 줄을 써 주세요. 45자 이내. 고른 이유의 사실은 그대로 지키고, 위에 없는 사실은 쓰지 않습니다. 날짜와 가격은 화면에 따로 나오니 쓰지 않습니다. 지난 공연도 부산이었을 수 있으니 "이번엔 부산에서"처럼 지역이 바뀐 듯이 쓰지 않습니다."""}], wait=12)  # 연결이 나쁘면 기본 문장으로 빨리 넘어간다
    if got and got.line.strip():
        return {"line": _clean(got.line, 80), "source": "ai"}
    return {"line": plain, "source": "rules"}
