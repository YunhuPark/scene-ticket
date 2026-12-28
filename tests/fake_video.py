"""시험용 가짜 공연 영상. 실제 공연이나 사람이 아니라 코드로 그린 그림과 합성한 소리다.

정답: 가수 얼굴이 가장 큰 때 28~32초, 큰 후렴 14~24초와 38~48초, 갑작스러운 함성 53초.
"""
import subprocess
import wave

from app import config, media
import cv2
import numpy as np

W, H, FPS, SEC = 1080, 608, 4, 60


def draw_face(img, cx, cy, h):
    w = int(h * .74)
    skin, dark = (150, 180, 224), (35, 35, 50)
    cv2.ellipse(img, (cx, cy - h // 10), (int(w * .62), int(h * .62)), 0, 0, 360, (22, 22, 30), -1, cv2.LINE_AA)
    cv2.rectangle(img, (cx - w // 5, cy + h // 3), (cx + w // 5, cy + int(h * .75)), (130, 158, 200), -1)
    cv2.ellipse(img, (cx, cy), (w // 2, h // 2), 0, 0, 360, skin, -1, cv2.LINE_AA)
    for s in (-1, 1):
        ex, ey = cx + s * int(w * .21), cy - int(h * .07)
        cv2.ellipse(img, (ex, ey), (max(1, int(w * .1)), max(1, int(h * .04))), 0, 0, 360, (240, 240, 240), -1, cv2.LINE_AA)
        cv2.circle(img, (ex, ey), max(1, int(h * .035)), dark, -1, cv2.LINE_AA)
        cv2.ellipse(img, (ex, ey - int(h * .09)), (int(w * .13), max(1, int(h * .025))), 0, 180, 360, dark, max(1, h // 45), cv2.LINE_AA)
    cv2.line(img, (cx, cy - int(h * .02)), (cx - int(w * .05), cy + int(h * .12)), (110, 140, 185), max(1, h // 50), cv2.LINE_AA)
    cv2.ellipse(img, (cx, cy + int(h * .13)), (int(w * .08), max(1, int(h * .02))), 0, 0, 180, (100, 130, 175), max(1, h // 60), cv2.LINE_AA)
    cv2.ellipse(img, (cx, cy + int(h * .26)), (int(w * .17), max(1, int(h * .045))), 0, 0, 360, (80, 80, 185), -1, cv2.LINE_AA)
    cv2.GaussianBlur(img, (3, 3), 0, dst=img)


def picture(t):
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (46, 18, 34)
    for i, c in enumerate([(255, 60, 170), (60, 120, 255), (255, 190, 40), (90, 60, 255)]):
        x = int(W * (i + .5) / 4 + 90 * np.sin(t * .7 + i))
        beam = np.zeros((H // 8, W // 8, 3), np.uint8)
        cv2.fillPoly(beam, [np.array([[x, 0], [x - 130, H], [x + 130, H]]) // 8], c)
        img = cv2.addWeighted(img, 1, cv2.resize(cv2.GaussianBlur(beam, (0, 0), 2.5), (W, H)), .45, 0)
    size = 190 if 28 <= t < 33 else 60
    draw_face(img, W // 2 + int(20 * np.sin(t)), H // 2 - 30, size)
    cv2.rectangle(img, (W // 2 - size, H // 2 + int(size * .65)), (W // 2 + size, H), (70, 40, 90), -1)
    rng = np.random.default_rng(3)
    for x in range(0, W, 46):
        cv2.circle(img, (x, H - 14 + int(8 * np.sin(t * 5 + x))), 27, tuple(int(v) for v in rng.integers(8, 26, 3)), -1, cv2.LINE_AA)
    return img


def sound():
    sr = media.RATE
    rng = np.random.default_rng(1)
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    verse_a = [57, 60, 64, 62, 57, 55, 53, 55]
    verse_b = [50, 58, 61, 56, 51, 63, 54, 49]
    chorus = [60, 67, 72, 71, 65, 69, 67, 64, 62, 65]
    out = np.zeros(SEC * sr)

    def play(start, notes, gain):
        for i, m in enumerate(notes):
            n = np.arange(sr) / sr
            tone = sum(np.sin(2 * np.pi * hz(m) * k * n) / k for k in (1, 2, 3)) * np.minimum(1, (1 - n) * 8)
            a = int((start + i) * sr)
            out[a:a + sr] += gain * tone
    play(0, verse_a, .05); play(8, verse_b[:6], .05)
    play(14, chorus, .16); play(24, verse_b, .05); play(32, verse_a[2:], .05)
    play(38, chorus, .16); play(48, [45, 46, 44, 47, 43], .03)
    out += rng.normal(0, .004, len(out))
    out[53 * sr:57 * sr] += rng.normal(0, .16, 4 * sr)
    return np.clip(out, -1, 1)


def make(path):
    wav = path.with_suffix(".wav")
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(media.RATE)
        f.writeframes((sound() * 32767).astype(np.int16).tobytes())
    p = subprocess.Popen([config.FFMPEG, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], stdin=subprocess.PIPE)
    for i in range(SEC * FPS):
        p.stdin.write(picture(i / FPS).tobytes())
    p.stdin.close()
    p.wait()
    wav.unlink()
    return path


if __name__ == "__main__":
    import sys
    from pathlib import Path
    print(make(Path(sys.argv[1])))
