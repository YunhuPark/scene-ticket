"""폴더 위치와 공통 설정. 다른 모듈보다 먼저 불러온다."""
import importlib.util
import os
from datetime import date
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "lib"
if LIB.is_dir() and str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

def today():
    """오늘 날짜. 시험이나 시연 때는 TICKET_TODAY=2027-02-01 처럼 바꿔 볼 수 있다."""
    return date.fromisoformat(os.environ.get("TICKET_TODAY") or date.today().isoformat()).isoformat()


DATA = Path(os.environ.get("TICKET_DATA", ROOT / "data"))
MEDIA = DATA / "media"
PUBLIC = os.environ.get("TICKET_PUBLIC") == "1"   # 여러 사람이 쓰는 공개 주소로 켰는가
HOSTS = [h for h in os.environ.get("TICKET_HOSTS", "").split(",") if h]
DB = DATA / "app.db"
# Google Cloud에 올렸을 때: 무거운 일은 따로 켜지는 서버에 맡기고(SPLIT), 기록은 Firestore에 둔다(DOCS). 둘 다 비어 있으면 이 컴퓨터 한 대로 다 한다
SPLIT = os.environ.get("TICKET_SPLIT", "")   # 무거운 서버의 주소. 내 컴퓨터에서 시험할 때는 local
QUEUE = os.environ.get("TICKET_QUEUE", "")   # 무거운 서버에 보낼 일을 세우는 줄 projects/…/queues/…
SENDER = os.environ.get("TICKET_SENDER", "") # 무거운 서버가 문을 열어 주는 계정
DOCS = os.environ.get("TICKET_DOCS", "")     # Google Cloud 프로젝트 이름
SHARED = bool(SPLIT) or os.environ.get("TICKET_HELPER") == "1"   # 여러 프로그램이 같은 기록을 쓰는가
CONCERTS = Path(os.environ.get("TICKET_CONCERTS", ROOT / "data" / "concerts.csv"))
WORDS = Path(os.environ.get("TICKET_WORDS", ROOT / "data" / "artist_words.csv"))
STATIC = ROOT / "static"
FACE_MODEL = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
WHISPER = ROOT / "models" / "whisper-medium"   # 노래 가사 받아 적기
CUTOUT = ROOT / "models" / "cutout" / "birefnet-tiny.onnx"   # 사진에서 사람 오리기
LIB_ASR = ROOT / "lib-asr"
THREADS = int(os.environ.get("TICKET_THREADS", 8))   # 가사 듣기와 사람 오리기에 쓰는 CPU 수
def _ffmpeg():
    mine = ROOT / "bin" / "ffmpeg.exe"
    if mine.exists():
        return str(mine)
    try:  # GitHub에서 받은 폴더에는 bin이 없다. requirements.txt로 설치한 것을 쓴다
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return str(mine)


FFMPEG = os.environ.get("TICKET_FFMPEG") or _ffmpeg()

# 티켓에는 장면마다 10초만 남으므로 노래 한 곡이면 충분하다. 용량은 4K로 찍은 한 곡이 들어갈 만큼.
MAX_SECONDS = 7 * 60
MAX_BYTES = (1 if PUBLIC else 2) * 1024 ** 3
MAX_PART = 16 * 1024 ** 2   # 영상은 조각으로 나눠 받는다. 공개 주소는 큰 파일을 한 번에 못 보낸다
MAX_SHORT_SIDE = 2200       # 4K까지

# 공개로 켰을 때만 쓰는 한도. 하루가 지나거나 앱을 다시 켜면 새로 센다
KEEP_DAYS = 30              # 티켓을 두는 날
WAITING = 8                 # 한꺼번에 올리거나 살펴보는 영상
VIDEOS_A_DAY, MY_VIDEOS_A_DAY = 150, 10
AI_A_DAY, MY_AI_A_DAY = 300, 40
JOB_LIMIT = 900             # 무거운 서버 한 번에 최대 15분
JOB_GUESS = 300             # 영상 하나에 걸릴 것으로 보는 시간
FREE_SECONDS = int(os.environ.get("TICKET_FREE_SECONDS", 18000))   # 한 달 무료 사용량(CPU 8개로 22,500초)에서 가벼운 서버 몫을 뺀 값. 넘으면 새 영상을 받지 않는다
CLIP_HALF = 5.0  # 장면마다 앞뒤 5초. 가사로 확인한 후렴은 가사 첫머리부터 10초


def has(name):
    """가사 듣기나 사람 오리기에 쓰는 도구가 있나. 이 컴퓨터에서는 lib-asr 폴더에, 서버에서는 파이썬에 바로 설치돼 있다."""
    if LIB_ASR.is_dir():
        path = "\\\\?\\" + str(LIB_ASR) if os.name == "nt" else str(LIB_ASR)  # 폴더 경로가 길어도 열리게
        if path not in sys.path:
            sys.path.append(path)
    return importlib.util.find_spec(name) is not None


GENRES = ["인디", "록", "발라드", "힙합", "R&B", "K-pop", "재즈", "포크", "EDM", "트로트", "클래식", "뮤지컬", "국악"]
MOODS = ["떼창", "신남", "가까움", "잔잔함", "감동", "몽환", "야외", "함께"]
STYLES = ["film", "neon", "poster"]
PRICES = ["free", "under30000", "any"]

# 장면 종류. 앞면 추천 순서는 scenes.order. play = 이어서 재생하는 순서
KINDS = {
    "singer": {"label": "가수가 크게 나온 순간", "reason": "가수가 제일 크게 보여요", "next": "여기도 가수가 크게 보여요", "play": 0, "mood": "가까움"},
    "crowd": {"label": "소리가 갑자기 커진 순간", "reason": "소리가 갑자기 확 커졌어요", "next": "여기서도 소리가 갑자기 커져요", "play": 2, "mood": "떼창"},
    "chorus": {"label": "되풀이되는 부분", "reason": "같은 가락이 크게 다시 나와요", "next": "여기서도 같은 가락이 다시 나와요", "play": 1, "mood": "신남"},
    # 가사를 듣고 후렴으로 확인되면 이 이름으로 바꾼다 (kind는 그대로 chorus)
    # 위 셋이 하나도 없는 영상(짧거나 멀리서 찍은 것)에만 쓴다
    "loud": {"label": "소리가 가장 큰 순간", "reason": "이 영상에서 소리가 가장 커요", "next": "여기도 소리가 커요", "play": 2, "mood": None},
    "custom": {"label": "직접 고른 순간", "reason": "직접 고른 장면이에요", "next": "직접 고른 장면이에요", "play": 3, "mood": None},
}
CHORUS_SURE = {"label": "큰 후렴", "reason": "가사를 듣고 확인한 후렴이에요"}
