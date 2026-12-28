"""ffmpeg으로 영상을 읽고 자른다."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import config
import numpy as np

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RATE = 16000


UNREADABLE = "영상으로 읽을 수 없는 파일이에요. 휴대폰으로 찍은 mp4나 mov 파일을 올려 주세요."


class MediaError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 문장을 담는다."""


def _run(args, timeout=240):
    return subprocess.run([config.FFMPEG, "-hide_banner", "-nostdin", *args], capture_output=True, timeout=timeout, creationflags=_FLAGS)


def probe(path):
    text = _run(["-i", str(path)], 30).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    size = re.search(r"Stream #.*Video:.*?[ ,](\d{2,5})x(\d{2,5})", text)
    if not m or not size:
        raise MediaError(UNREADABLE)
    seconds = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    return {"duration": seconds, "short_side": min(int(size[1]), int(size[2])), "audio": "Audio:" in text}


def _read_exact(pipe, n):
    parts = []
    while n:
        b = pipe.read(n)
        if not b:
            return None
        parts.append(b)
        n -= len(b)
    return b"".join(parts)


def frames(path, side=960, fps=1, start=0, length=None):
    """start초부터 length초 동안 1초에 fps장씩 (초, BGR 그림). n번째 그림은 start + n/fps초 시점이다."""
    vf = f"fps={fps}:round=up,scale=w='min({side},iw)':h='min({side},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
    p = subprocess.Popen(
        [config.FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", *(["-ss", f"{start:.2f}"] if start else []),
         "-i", str(path), *(["-t", f"{length:.2f}"] if length else []), "-an", "-sn", "-vf", vf, "-f", "image2pipe", "-c:v", "ppm", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_FLAGS,
    )
    try:
        n = 0
        while p.stdout.readline().strip() == b"P6":
            w, h = map(int, p.stdout.readline().split())
            p.stdout.readline()
            raw = _read_exact(p.stdout, w * h * 3)
            if raw is None:
                break
            yield start + n / fps if fps != 1 or start else n, np.frombuffer(raw, np.uint8).reshape(h, w, 3)[:, :, ::-1].copy()
            n += 1
    finally:
        p.stdout.close()
        p.terminate()
        p.wait()


def audio(path):
    r = _run(["-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"])
    return np.frombuffer(r.stdout[: len(r.stdout) // 2 * 2], np.int16).astype(np.float32) / 32768


def _make(args, out, timeout):
    """임시 폴더에서 다 만든 뒤 옮긴다. 만들다 만 파일이 화면에 나오지 않고, 클라우드 저장소에도 한 번에 들어간다."""
    with tempfile.TemporaryDirectory(prefix="tk") as d:
        made = Path(d) / out.name
        if _run([*args, str(made)], timeout).returncode or not made.exists():
            return False
        shutil.copyfile(made, out)
        return True


def still(path, t, out):
    fit = "scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
    if not _make(["-loglevel", "error", "-y", "-ss", f"{max(t, 0):.2f}", "-i", str(path), "-frames:v", "1", "-vf", fit, "-q:v", "3"], out, 60):
        raise MediaError("이 시점의 장면을 꺼내지 못했어요. 조금 앞이나 뒤를 골라 주세요.")


def clip(path, start, length, out):
    """start부터 length초. 어느 브라우저에서나 열리는 형식으로 바꿔 저장한다."""
    fit = "scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
    done = _make(["-loglevel", "error", "-y", "-ss", f"{start:.2f}", "-i", str(path), "-t", f"{length:.2f}", "-vf", fit,
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
              "-movflags", "+faststart"], out, 120)
    if not done:
        raise MediaError("장면을 저장하지 못했어요. 다시 한번 시도해 주세요.")
    return round(length, 2)
