"""서버에 올릴 묶음을 만든다: python deploy/pack.py  → dist/ticket.tar.gz

올릴 것만 골라 담는다. 내 티켓과 영상(data/app.db, data/media, data-public), 로그인 정보, 시험 파일은 들어가지 않는다.
"""
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAKE = ["app", "static", "run.py", "data/concerts.csv", "data/artist_words.csv", "models/face_detection_yunet_2023mar.onnx",
        "deploy/Dockerfile", "deploy/models.py", "deploy/requirements.txt", "deploy/requirements-heavy.txt"]


def files():
    for name in TAKE:
        p = ROOT / name
        for f in sorted(p.rglob("*")) if p.is_dir() else [p]:
            if f.is_file() and "__pycache__" not in f.parts:
                yield f


def clean(info):
    info.uid = info.gid = 0
    info.uname = info.gname = ""  # 내 컴퓨터의 사용자 이름을 남기지 않는다
    return info


def pack(out):
    out.parent.mkdir(exist_ok=True)
    with tarfile.open(out, "w:gz") as tar:
        for f in files():
            tar.add(f, "ticket/" + f.relative_to(ROOT).as_posix(), filter=clean)
    return out


if __name__ == "__main__":
    made = pack(ROOT / "dist" / "ticket.tar.gz")
    print(f"{made}  {made.stat().st_size / 1048576:.1f}MB")
