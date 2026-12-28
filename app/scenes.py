"""영상에서 장면 후보를 찾는다.

기준마다 점수가 높은 시점을 순서대로 여러 개 구해 두고, 화면에는 기준마다 하나씩만 보여 준다.
기준에 못 미치면 그 기준의 후보는 비운다. 억지로 채우지 않는다.
떼창과 음악 소리를 확실히 나누지는 못하므로 '소리가 갑자기 커진 순간'이라고만 부른다.
"""
from concurrent.futures import ThreadPoolExecutor

from . import config, media
import cv2
import numpy as np
from scipy.signal import stft

HOP = 0.25            # 소리를 0.25초마다 본다
FACE_MIN = 0.05       # 얼굴 높이가 화면 높이의 5%보다 작으면 '크게 나온 순간'이 아니다
VOICE = (300, 3400)   # 목소리가 주로 있는 높이. 드럼과 베이스가 큰 전주를 후렴으로 착각하지 않으려고 저음을 뺀다
REPEAT_MIN = 0.5      # 같은 가락이 다시 나온다고 볼 최소 비슷함
FACE_CLEAR = 0.15     # 얼굴 높이가 화면의 15%는 되어야 앞면으로 먼저 추천한다
SAME_CHORUS = 0.1     # 후렴 점수 차이가 이 안이면 똑같이 뚜렷한 후렴으로 보고, 가수가 잘 보이는 쪽을 고른다
RISE_MIN_DB = 4.0     # 소리가 갑자기 커졌다고 볼 최소 차이
KEEP = 6              # 기준마다 남겨 둘 후보 수


def _crown(img, found, f):
    """정수리까지 온전히, 배경과 구분되게 보이는 정도 0~1. 포스터 그림으로 오릴 순간을 고를 때 쓴다."""
    x, y, w, h = (float(v) for v in f[:4])
    people = sum(float(o[3]) > 0.45 * h for o in found)
    if h < 0.08 * img.shape[0] or y < 0.75 * h or people > 2:  # 큰 얼굴이 셋 이상이면 관객을 비춘 화면
        return 0.0
    box = cv2.GaussianBlur(img[int(y - 0.75 * h):int(y + h), int(max(0, x)):int(x + w)].max(2), (3, 3), 0)
    if box.shape[1] < 20:
        return 0.0
    box = cv2.resize(box, (41, 175), interpolation=cv2.INTER_AREA).astype(float)  # 얼굴 높이가 100칸, 얼굴 맨 위가 75번째
    light = box[:75, 3:38]
    hair = np.percentile(light[40:70], 30)
    bright = light > hair + 40
    # 열마다 머리카락에서 위로 올라가다 배경이 네 칸 이상 이어서 밝아지는 곳이 정수리 윤곽이다
    tops = []
    for col in bright.T:
        up = next((r for r in range(65, 5, -1) if col[r - 4:r].all()), None)
        if up is None:
            return 0.0
        tops.append(up / 100)
    tops, u = np.array(tops), np.linspace(-0.42, 0.42, 35)
    k = np.polyfit(u, tops, 2)
    if not (0.35 <= k[0] <= 1.8 and abs(k[1]) < 0.5 and 0.2 <= 0.75 - np.median(tops) and np.sqrt(np.mean((np.polyval(k, u) - tops) ** 2)) < 0.05):
        return 0.0  # 화면에 평평하게 잘렸거나, 뒤에 다른 것이 겹쳤다
    contrast = min(1.0, (np.median(light[bright]) - hair) / 130)
    turn = min(1.0, abs(f[8] - (f[4] + f[6]) / 2) / (abs(float(f[4] - f[6])) + 1e-6))
    skin = cv2.resize(cv2.cvtColor(img[int(y):int(y + h), int(max(0, x)):int(x + w)], cv2.COLOR_BGR2GRAY), (96, 128))
    fine = min(1.0, cv2.Laplacian(skin, cv2.CV_32F).var() / 150) * min(1.0, h / (0.13 * img.shape[0]))
    return float(min(1.0, k[0] / 0.7) * contrast * (0.1 + 0.9 * fine) * (1 - 0.4 * turn) * (0.25 if people > 1 else 1))  # 둘이 겹치면 한 사람만 오려지지 않을 때가 많다


def _shape(img, f):
    """얼굴 둘레의 구도를 아주 작게 줄인 것. 두 사진이 비슷한 구도인지 견줄 때 쓴다."""
    x, y, w, h = (float(v) for v in f[:4])
    part = img[int(max(0, y - 0.8 * h)):int(y + 2.4 * h), int(max(0, x - 1.1 * w)):int(x + 2.1 * w)]
    small = cv2.resize(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), (16, 16), interpolation=cv2.INTER_AREA).astype(float)
    return ((small - small.mean()) / (small.std() + 1e-6)).ravel()


def portraits(path, rows):
    """얼굴이 크게 나온 구간만 1초에 네 장씩 다시 보며, 정수리까지 온전한 때를 찾는다."""
    parts = []
    for r in rows:
        if r["face"] >= 0.06:
            if parts and r["t"] - parts[-1][1] <= 1.5 and r["t"] - parts[-1][0] < 12:
                parts[-1][1] = r["t"] + 0.5
            else:
                parts.append([max(0, r["t"] - 0.5), r["t"] + 0.5])

    def see(part):
        face, out = cv2.FaceDetectorYN.create(str(config.FACE_MODEL), "", (320, 320), 0.7), []
        for t, img in media.frames(path, fps=4, start=part[0], length=part[1] - part[0]):
            face.setInputSize(img.shape[1::-1])
            found = face.detect(img)[1]
            if found is not None:
                f = max(found, key=lambda r: r[3])
                crown = _crown(img, found, f)
                if crown >= 0.05:
                    out.append({"t": round(t, 2), "crown": crown, "shape": _shape(img, f)})
        return out

    with ThreadPoolExecutor(4) as pool:
        return [x for got in pool.map(see, parts) for x in got]


def shape_of(photo):
    img = cv2.imdecode(np.fromfile(photo, np.uint8), cv2.IMREAD_COLOR)
    found = cv2.FaceDetectorYN.create(str(config.FACE_MODEL), "", img.shape[1::-1], 0.6).detect(img)[1]
    return None if found is None else _shape(img, max(found, key=lambda r: r[3]))


def art_times(good, shapes=(), most=6):
    """포스터 그림으로 오리기 좋은 때를 좋은 순서로. 장면 사진들(shapes)이나 먼저 고른 것과 구도가 비슷하면 뒤로 미룬다."""
    good, shapes, out = list(good), [s for s in shapes if s is not None], []
    while good and len(out) < most:
        best = max(good, key=lambda g: g["crown"] * (1 - 0.8 * max([0.0, *(float(np.mean(g["shape"] * s)) for s in shapes)])))
        out.append(best["t"])
        shapes.append(best["shape"])
        good = [g for g in good if abs(g["t"] - best["t"]) >= 1.2]
    return out


def look(path):
    """1초에 한 장씩 얼굴 크기, 선명함, 밝기, 색을 잰다."""
    face = cv2.FaceDetectorYN.create(str(config.FACE_MODEL), "", (320, 320), 0.7)
    rows = []
    for t, img in media.frames(path):
        h, w = img.shape[:2]
        face.setInputSize((w, h))
        _, found = face.detect(img)
        size, focus, turn = 0.0, None, 0.0
        if found is not None:
            f = max(found, key=lambda r: r[3])
            size = float(f[3]) / h
            # 고개를 돌리면 코가 두 눈의 가운데에서 벗어난다 (0 정면, 1 옆모습)
            eyes = abs(float(f[4] - f[6])) + 1e-6
            turn = float(min(1.0, abs(f[8] - (f[4] + f[6]) / 2) / eyes))
            focus = [round(float(np.clip((f[0] + f[2] / 2) / w, 0, 1)), 3), round(float(np.clip((f[1] + f[3] / 2) / h, 0, 1)), 3)]
        small = cv2.resize(img, (480, max(2, int(480 * h / w))), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        lit = hsv[:, :, 2] > 60
        rows.append({
            "t": t, "face": size, "focus": focus, "turn": turn,
            "sharp": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
            "bright": float(gray.mean()), "peak": float(np.percentile(gray, 99)),
            "color": float(hsv[:, :, 1][lit].mean()) if lit.mean() > 0.02 else 0.0,
        })
    if rows:
        usual = float(np.median([r["sharp"] for r in rows]))
        for r in rows:
            r["ok"] = not (r["sharp"] < 0.35 * usual or (r["bright"] < 18 and r["peak"] < 90))
    return rows


def _smooth(x, seconds):
    n = max(1, int(round(seconds / HOP)))
    pad = np.pad(x, (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(pad, np.ones(n) / n, "valid")


def listen(x):
    """목소리 높이의 소리 크기(dB), 같은 가락이 다시 나오는 정도, 갑자기 커진 정도를 0.25초마다 구한다."""
    step = int(media.RATE * HOP)
    n = len(x) // step
    if n < 12 or float(np.abs(x).max()) < 1e-3:
        return None
    power = (x[: n * step].reshape(n, step) ** 2).mean(1)
    quick = 10 * np.log10(_smooth(power, 0.75) + 1e-8)

    after, before = int(2 / HOP), int(3 / HOP)
    rise = np.zeros(n)
    for i in range(before, n - after):
        rise[i] = quick[i:i + after].mean() - quick[i - before:i].mean()

    freqs, _, z = stft(x, media.RATE, nperseg=4096, noverlap=4096 - step, boundary=None, padded=False)
    sung = (np.abs(z[(freqs > VOICE[0]) & (freqs < VOICE[1])]) ** 2).sum(0)
    sung = np.interp(np.arange(n), np.arange(len(sung)), sung)
    loud = 10 * np.log10(_smooth(sung, 3) + 1e-10)
    use = (freqs > 80) & (freqs < 2000)
    note = np.round(12 * np.log2(freqs[use] / 440)).astype(int) % 12
    mag = np.abs(z[use])
    chroma = np.stack([mag[note == k].sum(0) for k in range(12)])
    chroma /= np.linalg.norm(chroma, axis=0) + 1e-9
    chroma -= chroma.mean(1, keepdims=True)
    win = int(8 / HOP)
    repeat, pairs = np.zeros(n), []
    m = chroma.shape[1] - win
    gap = int(12 / HOP)
    if m > gap:
        starts = np.arange(0, m, 2)
        vec = np.stack([chroma[:, s:s + win].ravel() for s in starts])
        vec /= np.linalg.norm(vec, axis=1, keepdims=True) + 1e-9
        sim = vec @ vec.T
        sim[np.abs(starts[:, None] - starts[None]) < gap] = -1
        pairs = _pairs(sim, starts * HOP + 4)
        repeat = np.interp(np.arange(n), starts + win // 2, sim.max(1))
    return {"loud": loud, "repeat": repeat, "rise": rise, "pairs": pairs}


def _pairs(sim, at, least=0.62, many=6):
    """가락이 비슷한 두 시점의 짝을 비슷한 순서로."""
    out = []
    for k in np.argsort(-sim, axis=None):
        i, j = divmod(int(k), len(at))
        if sim[i, j] < least or len(out) >= many:
            break
        if i < j and all(abs(at[i] - a) > 5 or abs(at[j] - b) > 5 for a, b, _ in out):
            out.append((float(at[i]), float(at[j]), round(float(sim[i, j]), 2)))
    return out


def _peaks(times, scores, apart):
    """점수가 높은 순서로, 서로 떨어진 시점만 고른다."""
    out = []
    for i in np.argsort(-np.asarray(scores), kind="stable"):
        if not np.isfinite(scores[i]) or len(out) >= KEEP:
            break
        if all(abs(times[i] - o) >= apart for o in out):
            out.append(float(times[i]))
    return out


def _seen(row):
    """가수가 얼마나 잘 보이나. 얼굴이 클수록, 정면일수록 크다."""
    return row["face"] * (1 - 0.5 * row.get("turn", 0))


def _best_view(rows, t):
    return max((_seen(r) for r in rows if abs(r["t"] - t) <= 3 and r["ok"]), default=0)


def face_clear(rows, ranked):
    """가수 얼굴을 앞면으로 추천할 만큼 잘 보이는 영상인가."""
    return bool(ranked["singer"]) and _best_view(rows, ranked["singer"][0]) >= FACE_CLEAR


def _climax(rows, t):
    """클라이맥스다운 정도. 목소리가 클수록, 노래 뒤쪽일수록 크다. 정답이 아니라 짐작이다."""
    voice = [r.get("voice", 0) for r in rows if abs(r["t"] - t) <= 4]
    return (sum(voice) / len(voice) if voice else 0) + 3 * t / max(1, rows[-1]["t"] if rows else 1)


def _by_front(rows, ranked, times):
    """얼굴이 잘 보이는 영상이면 가수가 잘 보이는 후렴부터, 아니면 클라이맥스다운 후렴부터."""
    good = _best_view if face_clear(rows, ranked) else _climax
    return sorted(times, key=lambda t: -good(rows, t))


def order(rows, ranked):
    """앞면으로 추천하는 순서."""
    return ["singer", "crowd", "chorus", "loud"] if face_clear(rows, ranked) else ["chorus", "crowd", "singer", "loud"]


def rank(rows, sound, duration):
    """기준마다 후보 시점을 좋은 순서로 늘어놓는다."""
    apart = min(8.0, max(3.0, duration / 5))
    ranked = {"singer": [], "crowd": [], "chorus": []}
    good = [r for r in rows if r["ok"] and r["face"] >= FACE_MIN]
    if good:  # 가장 큰 장면의 60%도 안 되면 '크게 나온 순간'이라고 부르지 않는다
        best = max(r["face"] for r in good)
        good = [r for r in good if r["face"] >= 0.6 * best]
        usual = np.median([r["sharp"] for r in rows]) + 1e-6
        ranked["singer"] = _peaks([r["t"] for r in good], [_seen(r) * min(1.2, 0.6 + 0.4 * r["sharp"] / usual) for r in good], apart)
    if sound:
        t = np.arange(len(sound["loud"])) * HOP
        above = sound["loud"] - np.median(sound["loud"])
        for r in rows:
            r["voice"] = round(float(above[min(len(above) - 1, int(r["t"] / HOP))]), 1)
        chorus = np.where((above >= 0) & (sound["repeat"] >= REPEAT_MIN), sound["repeat"] + np.clip(above, 0, 4) / 12, -np.inf)
        found = _peaks(t, chorus, apart)
        score = {x: chorus[int(round(x / HOP))] for x in found}
        alike = [x for x in found if score[x] >= score[found[0]] - SAME_CHORUS]
        ranked["chorus"] = _by_front(rows, ranked, alike) + found[len(alike):]
        rise = np.where(sound["rise"] >= RISE_MIN_DB, sound["rise"], -np.inf)
        ranked["crowd"] = [min(duration, x + 1) for x in _peaks(t, rise, apart)]
        if not any(ranked.values()):  # 권할 것이 하나도 없으면 소리가 가장 큰 순간이라도. 찍기 시작하고 끝낼 때의 잡음은 피한다
            edge = min(3, duration / 5)
            ranked["loud"] = _peaks(t, np.where((t >= edge) & (t <= duration - edge), sound["loud"], -np.inf), apart)
    return ranked


def choose(ranked, duration, shown=(), kinds=("singer", "crowd", "chorus", "loud")):
    """기준마다 하나씩, kinds 순서로. 이미 보여 준 시점이나 서로 가까운 시점은 다음 후보로 넘어간다."""
    apart = min(8.0, max(3.0, duration / 5))
    taken, out = list(shown), []
    for kind in kinds:
        for t in ranked.get(kind, ()):
            if all(abs(t - s) >= apart for s in taken):
                taken.append(t)
                out.append({"kind": kind, "t": round(t, 2)})
                break
    return out


def nearby(rows, t, kind="custom"):
    """앞면 그림으로 쓸, 그 순간 가까이에서 가장 또렷한 그림. 직접 고른 시점은 그대로 둔다."""
    if not rows:
        return {"t": t, "face": 0, "focus": None, "sharp": 0, "bright": 0, "color": 0}
    here = min(rows, key=lambda r: abs(r["t"] - t))
    if kind in ("custom", "singer"):
        return {**here, "t": t}
    close = [r for r in rows if abs(r["t"] - t) <= 3 and r["ok"]]
    if kind == "chorus" and close:  # 후렴은 가수가 잘 보이는 그림을 먼저 찾는다
        usual = np.median([r["sharp"] for r in rows]) + 1e-6
        return max(close, key=lambda r: (0.05 + _seen(r)) * (0.6 + 0.4 * min(2, r["sharp"] / usual)))
    return max(close, key=lambda r: r["sharp"] * (1 + r["face"])) if close else here


def style_for(row, short_side):
    """어울리는 티켓 스타일 하나와 그 이유."""
    if short_side < 600 or (row["sharp"] < 60 and row["face"] < 0.12):
        return {"style": "poster", "why": "멀리서 찍었거나 화질이 거친 장면이라 인쇄 느낌이 잘 어울려요"}
    if row["color"] > 120 and row["face"] < 0.3:
        return {"style": "neon", "why": "조명 색이 진한 장면이에요"}
    return {"style": "film", "why": "어둡거나 가까이서 찍은 장면이라 따뜻한 색이 어울려요"}


def in_chorus(rows, ranked, chorus):
    """가사로 확인한 후렴 안에서 고를 시점을 좋은 순서로. 소리로 찾은 후보가 없는 후렴은 가수가 잘 보이거나 목소리가 큰 때를 쓴다."""
    out = [t for t in ranked["chorus"] if any(a <= t <= b for a, b in chorus)]
    for a, b in chorus:
        if not any(a <= t <= b for t in out):
            inner = [r for r in rows if a + 2 <= r["t"] <= b - 1 and r["ok"]]
            good = _seen if face_clear(rows, ranked) else lambda r: r.get("voice", 0)
            out.append(float(max(inner, key=good)["t"]) if any(good(r) for r in inner) else round((a + b) / 2, 1))
    return _by_front(rows, ranked, out)


def analyze(path, info):
    with ThreadPoolExecutor(1) as pool:  # 소리와 그림을 같은 때에 본다
        def hear():
            x = media.audio(path) if info["audio"] else None
            return x, listen(x) if x is not None else None

        ear = pool.submit(hear)
        rows = look(path)
        x, sound = ear.result()
    return rows, rank(rows, sound, info["duration"]), (x, sound["pairs"]) if sound else None
