"""장면 사진에서 사람을 오려 낸다. 티켓 앞면의 포스터 그림에 쓴다.

이 컴퓨터 안에서만 돌고(BiRefNet, onnxruntime), 사진은 밖으로 나가지 않는다.
한 장에 십몇 초쯤 걸려서 뒤에서 한 장씩 한다. 결과는 사진 옆에 p번호.webp로, 오릴 사람이 없으면 p번호.none으로 남긴다.
머리 끝이 잘린 장면은 q번호.webp로 남기고, 티켓에서 위쪽 끝에 걸치게 크게 놓는다.
"""
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import config
import cv2
import numpy as np

log = logging.getLogger("ticket.cutout")
SIDE = 1024
TALL = 900                 # 저장하는 그림의 최대 높이
hands = ThreadPoolExecutor(1)
busy, _model = set(), None


def off():
    return os.environ.get("TICKET_CUTOUT", "").lower() == "off"


def names(photo):
    """오린 그림의 이름 둘: 온전한 것(p), 머리가 잘려 크게 당긴 것(q)."""
    out = photo.with_name("p" + photo.stem[1:] + ".webp")
    return out, out.with_name("q" + out.name[1:])


def ready():
    return not off() and config.CUTOUT.exists() and config.has("onnxruntime")


def load():
    global _model
    if _model is None:
        config.has("onnxruntime")
        import onnxruntime

        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads = config.THREADS
        o.enable_cpu_mem_arena = o.enable_mem_pattern = False  # 메모리를 미리 잡아 두지 않는다. 결과는 같다. 그래도 오리는 순간에는 6~7GB까지 쓴다
        _model = onnxruntime.InferenceSession(str(config.CUTOUT), o, providers=["CPUExecutionProvider"])


def _mask(img):
    """사람일 가능성 0~1. 학습할 때와 같은 크기와 색 기준으로 넣는다."""
    load()
    x = cv2.resize(img, (SIDE, SIDE), interpolation=cv2.INTER_AREA)[:, :, ::-1].astype(np.float32) / 255
    x = ((x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]).astype(np.float32).transpose(2, 0, 1)[None]
    y = _model.run(None, {_model.get_inputs()[0].name: x})[0][0, 0]
    return cv2.resize(1 / (1 + np.exp(-y)), (img.shape[1], img.shape[0]))


def _around_face(img):
    """가장 큰 얼굴과 몸이 들어가게 자른 그림과, 그 안에서 얼굴의 (x, y, 너비, 높이)."""
    h, w = img.shape[:2]
    face = cv2.FaceDetectorYN.create(str(config.FACE_MODEL), "", (w, h), 0.6)
    found = face.detect(img)[1]
    if found is None:
        return img, None
    x, y, fw, fh = (float(v) for v in max(found, key=lambda r: r[3])[:4])
    top, bottom, cx = int(max(0, y - 0.9 * fh)), int(min(h, y + 4.6 * fh)), x + fw / 2
    half = max(bottom - top, 3.4 * fh) * 0.75
    left, right = int(max(0, cx - half)), int(min(w, cx + half))
    return img[top:bottom, left:right], (x - left, y - top, fw, fh)


def cropped_head(alpha, face):
    """정수리가 둥글게 다 나왔으면 None, 잘렸거나 덜 오려졌으면 머리가 꽉 차기 시작하는 높이."""
    x, y, w, h = face
    cols = np.linspace(x + 0.08 * w, x + 0.92 * w, 41).round().astype(int)
    cols = cols[(cols >= 0) & (cols < alpha.shape[1])]
    if len(cols) < 20:
        return None
    body = alpha[:max(1, int(y + 0.5 * h)), cols] > 0.5
    tops = np.where(body.any(0), body.argmax(0), body.shape[0])
    u = (cols - x - w / 2) / w
    line = np.polyfit(u, tops / h, 2)  # 첫 값은 둥글수록 크고, 평평하면 0에 가깝다
    rough = np.sqrt(np.mean((np.polyval(line, u) - tops / h) ** 2))
    if (y - np.median(tops)) / h >= 0.2 and 0.25 <= line[0] <= 1.8 and abs(line[1]) < 0.5 and rough < 0.05:
        return None
    return int(np.clip(np.percentile(tops, 90), 0, y + 0.12 * h))


def close_up(rgba, top, cx, tall):
    """잘린 정수리 위를 덜어 내고, 얼굴(높이 tall)이 크게 가운데에 오게 아래와 양옆을 맞춘다."""
    rgba = rgba[top:top + int(2.7 * tall)]
    half = int(rgba.shape[0] * 0.62)
    left = max(0, int(cx) - half)
    rgba = rgba[:, left:int(cx) + half].copy()
    if left:
        soft = max(1, rgba.shape[1] // 7)
        rgba[:, :soft, 3] = (rgba[:, :soft, 3] * np.linspace(0, 1, soft)).astype(np.uint8)
    return rgba


def trim(mask, face=None):
    """가수 한 덩어리만 남기고 가장자리를 다듬는다. 오릴 만한 사람이 없으면 None. (투명도, 자를 네모)"""
    h, w = mask.shape
    n, parts, stats, _ = cv2.connectedComponentsWithStats((mask > 0.5).astype(np.uint8))
    if n < 2:
        return None
    k = int(parts[min(h - 1, int(face[1] + face[3] / 2)), min(w - 1, int(face[0] + face[2] / 2))]) if face else 0
    k = k or 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, bw, bh, area = (int(v) for v in stats[k])
    if not 0.04 < area / (h * w) < 0.92:
        return None
    body = (parts == k).astype(np.uint8)
    # 머리카락 결은 남기고, 몸 안의 작은 구멍은 메운다
    outline = cv2.findContours(body, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)[0]
    solid = body.copy()
    for c in outline:
        if cv2.contourArea(c) < 0.004 * area:
            cv2.drawContours(solid, [c], -1, 1, -1)
    alpha = np.maximum(mask * cv2.dilate(body, np.ones((7, 7), np.uint8)), (solid > body) * 1.0)
    if y + bh < h - 2:
        bh = int(bh * 0.95)  # 화면이나 무대에 잘린 아랫단은 삐뚤어서 조금 덜어 낸다
    alpha = alpha[y:y + bh, x:x + bw].astype(np.float32)
    if x <= 2:  # 왼쪽이 사진 끝에서 잘렸으면 칼로 자른 듯 보이지 않게 흐린다
        soft = max(1, int(bw * 0.14))
        alpha[:, :soft] *= np.linspace(0, 1, soft, dtype=np.float32)
    return alpha, (x, y, bw, bh)


def make(photo, out):
    """오린 그림을 저장하고 그 경로를 돌려준다. 오릴 사람이 없으면 None."""
    img, face = _around_face(cv2.imdecode(np.fromfile(photo, np.uint8), cv2.IMREAD_COLOR))
    got = trim(_mask(img), face)
    if got is None:
        return None
    alpha, (x, y, w, h) = got
    rgba = np.dstack([img[y:y + h, x:x + w], (alpha.clip(0, 1) * 255).astype(np.uint8)])
    top = cropped_head(alpha, (face[0] - x, face[1] - y, *face[2:])) if face else None
    if top is not None:
        rgba, out = close_up(rgba, top, face[0] - x + face[2] / 2, face[3]), out.with_name("q" + out.name[1:])
    h, w = rgba.shape[:2]
    if h > TALL:
        rgba = cv2.resize(rgba, (round(w * TALL / h), TALL), interpolation=cv2.INTER_AREA)
    cv2.imencode(".webp", rgba, [cv2.IMWRITE_WEBP_QUALITY, 88])[1].tofile(out)
    return out


def working(place):
    return any(b.parent == place for b in list(busy))


def _best(photo, out):
    """장면 사진에서 머리가 잘렸으면, 머리가 온전한 다른 순간의 사진(x번호.jpg)을 하나 꺼내 쓴다. 다 안 되면 얼굴을 크게 당겨 쓴다."""
    done = make(photo, out)
    if done == out:
        return done
    close = done.read_bytes() if done else None
    for one in sorted(photo.parent.glob("x*.jpg")):
        got = make(one, out)
        one.unlink(missing_ok=True)  # 한 번 쓴 사진은 다른 장면에 또 쓰지 않는다
        if got == out:
            if done:
                done.unlink(missing_ok=True)
            return out
        if got:
            got.unlink(missing_ok=True)
    if close:
        done.write_bytes(close)
    return done


def _work(photo, out):
    global _model
    try:
        if photo.exists():
            done = _best(photo, out)
            if not done and photo.exists():
                out.with_suffix(".none").touch()
            if done and not photo.exists():  # 오리는 사이에 지운 장면
                done.unlink(missing_ok=True)
    except Exception:
        log.exception("사람 오리기 실패")
        if photo.exists():
            out.with_suffix(".none").touch()
    finally:
        busy.discard(out)
        if not working(photo.parent) and not any(photo.parent.glob("o.*")):  # 티켓이 된 뒤에는 남은 후보가 필요 없다
            for one in photo.parent.glob("x*.jpg"):
                one.unlink(missing_ok=True)
        if not busy:
            _model = None  # 다 오렸으면 메모리를 돌려준다


def rest(limit=60):
    """오리던 것이 끝날 때까지 기다린다."""
    end = time.monotonic() + limit
    while busy and time.monotonic() < end:
        time.sleep(0.2)


def want(photo):
    """(오린 그림 또는 None, 오리는 중인가). 아직이면 뒤에서 오리기 시작한다."""
    out, close = names(photo)
    if out in busy:
        return None, True
    for ready_one in (out, close):
        if ready_one.exists():
            return ready_one, False
    if not ready() or not photo.exists() or out.with_suffix(".none").exists():
        return None, False
    busy.add(out)
    hands.submit(_work, photo, out)
    return None, True
