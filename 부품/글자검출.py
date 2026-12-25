# -*- coding: utf-8 -*-
"""
배운 글자 검출기로 읽는 길 — 글자 상자를 찾고 단 · 열 차례로 묶어 분류기에 넘김.

    import 글자검출 as 검
    망 = 검.불러(<검출기 .onnx>)
    줄 = 검.읽기(mdl, 망, <쪽 그림 경로 또는 PIL>)   → [(글자들, 확신들, 상자들, 열 번호)] · 글자가 없으면 None

차례: 상자찾기(두 번 보기 — 글자 높이를 40px 로 맞춰 다시) → 본문거르기(광곽 틀 밖 상자 뺌 · 못 하면 그대로)
      → 차례(가로 먹줄 · 빈 띠로 단 위 → 아래, 단마다 열 오른쪽 → 왼쪽) → 오릴상자 → 분류기.
⚠ JS 짝: `영역지정/글자검출.js`(본문거르기 · 차례 · 오릴상자 · 상자읽기) — 고치면 둘 다.
"""
import os
import unicodedata
import importlib.util

import numpy as np
from PIL import Image
import 판심

글높이 = 40          # 망이 배운 글자 높이(px)
보폭 = 4
첫긴변 = int(os.environ.get("OCR_검출첫긴변", "1600"))   # 첫 검출(글자 크기 재기)의 긴 변
자름 = os.environ.get("OCR_검출자름", "0") == "1"          # (시험용) 둘째 검출을 첫 검출의 글자 영역만으로
문턱 = float(os.environ.get("OCR_검출문턱", "0.3"))   # 열지도 꼭짓점 문턱
_실 = None


def _실험():
    """torch 길(학습 셈이 든 실험 파일) — 프로젝트 안에서만."""
    global _실
    if _실 is None:
        import 경로
        sp = importlib.util.spec_from_file_location("실험_글자검출", os.path.join(경로.실험, "실험_20261205_글자검출.py"))
        _실 = importlib.util.module_from_spec(sp); sp.loader.exec_module(_실)
        assert (_실.글높이, _실.보폭) == (글높이, 보폭)
    return _실


def 불러(pt, dev=None, 스레드=None, 아레나=None):
    """검출기 → 망. `.onnx` 면 onnxruntime(스레드 기본 `OCR_검출스레드` · 1, 아레나 기본 끔 — `OCR_검출아레나=1` 이면 켬), 아니면 torch."""
    if str(pt).lower().endswith(".onnx"):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = int(스레드 or os.environ.get("OCR_검출스레드", "1")); o.inter_op_num_threads = 1
        o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if 아레나 is None:
            아레나 = os.environ.get("OCR_검출아레나", "0") == "1"
        if not 아레나:                              # 메모리 아레나 끔 — 큰 쪽의 중간값을 셈 뒤 놓아줌
            o.enable_cpu_mem_arena = False; o.enable_mem_pattern = False
        return ("onnx", ort.InferenceSession(str(pt), o, providers=["CPUExecutionProvider"]))
    return _실험().불러(pt, dev)


def _검출np(sess, g, 문턱=0.3, 최대=4000):
    """회색 uint8 [H,W] → [(x0,y0,x1,y1,점수)] — 열지도 꼭짓점(3×3 최대)마다 상자."""
    H, W = g.shape
    ph, pw = (-H) % 32, (-W) % 32
    x = np.pad(g, ((0, ph), (0, pw)), constant_values=int(np.percentile(g, 90))).astype(np.float32)
    x = (x / 255 - 0.5) / 0.5
    hm, wh, of, *점 = sess.run(None, {"x": x[None, None]})
    hm = (1 / (1 + np.exp(-hm[0, 0]))).astype(np.float32)
    p = np.pad(hm, 1, constant_values=-np.inf)
    mx = hm.copy()
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            np.maximum(mx, p[dy:dy + hm.shape[0], dx:dx + hm.shape[1]], out=mx)
    ys, xs = np.nonzero((mx == hm) & (hm > 문턱))
    sc = hm[ys, xs]
    if len(sc) > 최대:
        k = np.argsort(-sc, kind="stable")[:최대]; ys, xs, sc = ys[k], xs[k], sc[k]
    w_ = np.exp(wh[0, 0, ys, xs]) * 글높이; h_ = np.exp(wh[0, 1, ys, xs]) * 글높이
    cx = (xs + of[0, 0, ys, xs]) * 보폭; cy = (ys + of[0, 1, ys, xs]) * 보폭
    out = np.stack([cx - w_ / 2, cy - h_ / 2, cx + w_ / 2, cy + h_ / 2, sc], 1)
    상자 = [tuple(v) for v in out if v[2] <= W + 8 and v[3] <= H + 8]
    if not 점 or not 고리점:
        return 상자
    고 = 점[0][0, 0]                                  # 상자 가운데의 고리점 점수(로짓)
    칸 = lambda a, b, n: min(max(int((a + b) / 2 / 보폭), 0), n - 1)
    return [b + (True,) if 고[칸(b[1], b[3], 고.shape[0]), 칸(b[0], b[2], 고.shape[1])] > 0 else b for b in 상자]


def _찾기(망, g, 배, 틀=None):
    """배율 `배` 로 줄여 검출 → 원래 좌표. 틀 (x0, y0, x1, y1): 그 안만."""
    if 틀 is not None:
        x0, y0, x1, y1 = 틀
        상자 = _찾기(망, g.crop((x0, y0, x1, y1)), 배)
        return [(b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0) + tuple(b[4:]) for b in 상자]
    W, H = g.size
    h = g.resize((max(32, round(W * 배)), max(32, round(H * 배))), Image.BILINEAR)
    if 망[0] == "onnx":
        상자 = _검출np(망[1], np.asarray(h), 문턱=문턱)
    else:
        net, dev = 망
        상자 = _실험().검출(net, np.asarray(h), dev, 문턱=문턱)
    return [tuple(v / 배 for v in b[:4]) + tuple(b[4:]) for b in 상자]


def 상자찾기(망, g, 배짐작=None):
    """회색 PIL → [(x0,y0,x1,y1,점수)]. 긴 변 `첫긴변` 으로 한 번 찾고, 글자 높이 중앙값이 40px 에서 15% 넘게 벗어나면
    40px 로 맞춰 다시(배율 최대 3). 배짐작: (시험용) 앞 쪽 배율로 첫 검출을 대신. 쓴 배율은 `상자찾기.배`."""
    배 = 배짐작 if 배짐작 else 첫긴변 / max(g.size)
    상자 = _찾기(망, g, 배)
    상자찾기.배 = 배
    if len(상자) >= 5:
        hs = np.array([b[3] - b[1] for b in 상자 if b[4] >= 0.5] or [b[3] - b[1] for b in 상자])
        새배 = 글높이 / float(np.median(hs))
        새배 = min(새배, 3.0)
        if abs(새배 / 배 - 1) > 0.15:
            틀 = None
            if 자름:
                A = np.array([b[:4] for b in 상자]); m = 3 * float(np.median(hs))
                틀 = (max(0, int(A[:, 0].min() - m)), max(0, int(A[:, 1].min() - m)),
                     min(g.size[0], int(A[:, 2].max() + m)), min(g.size[1], int(A[:, 3].max() + m)))
            상자 = _찾기(망, g, 새배, 틀)
            상자찾기.배 = 새배
    상자 = _겹침거름(상자)
    상자 = _잡티뺌(상자) if 잡티 else 상자
    상자 = _두열가름(상자) if 두열 else 상자            # ⚠ 큰흐림 빼기 앞 — 합쳐진 상자는 점수가 낮아 먼저 빠짐
    if 큰흐림 and len(상자) >= 10:
        상자 = _큰흐림뺌(상자)
    if 다시 and len(상자) >= 10:
        상자 = 상자 + 다시찾기(망, g, 상자, 상자찾기.배)
    return [b for b in 상자 if len(b) == 5]           # 고리점 상자(여섯째 표지)는 거르기가 다 끝난 뒤에 뺌


잡티 = os.environ.get("OCR_검출잡티", "1") != "0"   # 0 이면 헛상자 빼기 끔
고리점 = os.environ.get("OCR_검출고리점", "1") != "0"   # 넷째 출력(고리점)이 있는 검출기면 고리점 상자를 뺌 · 0 = 끔


# ── 놓친 글자 다시 찾기 — 첫 상자 밖 진한 먹 무리를 다른 배율로 다시 검출(회목 작은 한자 · 국한문 한자)
다시 = os.environ.get("OCR_검출다시", "0") == "1"
다시배율 = (0.4, 2.0)                # 첫 검출 배율에 곱함(작은 글자 · 큰 한자)


def _긴줄(m, L):
    """세로 · 가로로 L 넘게 이어진 먹(광곽 · 계선 · 가름줄)."""
    def 한축(m):
        아래 = np.zeros(m.shape, np.int32); 위 = np.zeros(m.shape, np.int32)
        for i in range(m.shape[0]):
            아래[i] = (아래[i - 1] + 1) * m[i] if i else m[i]
        for i in range(m.shape[0] - 1, -1, -1):
            위[i] = (위[i + 1] + 1) * m[i] if i < m.shape[0] - 1 else m[i]
        return (아래 + 위 - 1) >= L
    return 한축(m) | 한축(m.T).T


def _놓친무리(g, 상자, 배, 칸채움=0.08, 진함=0.35):
    """첫 배율로 줄인 그림의 상자 밖 먹 → 글자 0.6 배 칸 중 먹 든 칸의 무리 → ([(x0,y0,x1,y1, 칸 집합)] 원래 좌표, 칸 크기)."""
    W0, H0 = g.size
    gs = g.resize((max(32, round(W0 * 배)), max(32, round(H0 * 배))), Image.BILINEAR)
    상 = [tuple(v * 배 for v in b[:4]) for b in 상자]
    a = np.asarray(gs, np.float32)
    먹, _ = 먹판(gs, 상)
    A = np.array(상, float)
    h = float(np.median(A[:, 3] - A[:, 1])); w = float(np.median(A[:, 2] - A[:, 0]))
    먹 &= ~_긴줄(먹, max(3, int(2 * h)))
    획 = np.concatenate([a[int(max(0, y0)):int(y1), int(max(0, x0)):int(x1)].ravel() for x0, y0, x1, y1 in 상[:200]])
    바탕 = float(np.percentile(a, 90)); 획진 = float(np.percentile(획, 5))
    진문 = 획진 + 진함 * (바탕 - 획진)              # 비침 · 얼룩(옅음)은 뺌
    c = max(4, int(round(min(h, w) * 0.6)))
    gh, gw = 먹.shape[0] // c, 먹.shape[1] // c
    if gh < 2 or gw < 2:
        return [], c / 배
    m = 먹[:gh * c, :gw * c].reshape(gh, c, gw, c).mean((1, 3))
    후보 = m >= 칸채움
    k, kw = max(1, int(0.02 * gh)), max(1, int(0.02 * gw))   # 스캔 가장자리
    후보[:k] = 후보[-k:] = False; 후보[:, :kw] = 후보[:, -kw:] = False
    for y, x in zip(*np.nonzero(후보)):
        조 = a[y * c:(y + 1) * c, x * c:(x + 1) * c][먹[y * c:(y + 1) * c, x * c:(x + 1) * c]]
        if not len(조) or float(np.percentile(조, 5)) > 진문:
            후보[y, x] = False
    본 = np.zeros_like(후보); out = []
    for y, x in zip(*np.nonzero(후보)):
        if 본[y, x]:
            continue
        더미 = [(y, x)]; 본[y, x] = True; 칸 = []
        while 더미:
            p, q = 더미.pop(); 칸.append((p, q))
            for dp in (-1, 0, 1):
                for dq in (-1, 0, 1):
                    pp, qq = p + dp, q + dq
                    if 0 <= pp < gh and 0 <= qq < gw and 후보[pp, qq] and not 본[pp, qq]:
                        본[pp, qq] = True; 더미.append((pp, qq))
        if len(칸) >= 3:                           # 글자 셋 넘는 무리만 받으므로
            P = np.array(칸)
            out.append((P[:, 1].min() * c / 배, P[:, 0].min() * c / 배, (P[:, 1].max() + 1) * c / 배, (P[:, 0].max() + 1) * c / 배,
                        set(map(tuple, P.tolist()))))
    return out, c / 배


def 다시찾기(망, g, 상자, 배, 점=0.45, 겹=0.3, 최소=3):
    """놓친 글자 상자들 — 첫 상자와 안 겹치고 · 본문 범위 안 · 본문 글자 0.5 배 넘고 · 무리마다 3개 넘게 꼴이 고른 것만."""
    무리, c = _놓친무리(g, 상자, 배)
    if not 무리:
        return []
    A = np.array([b[:4] for b in 상자], float)
    h = float(np.median(A[:, 3] - A[:, 1]))
    본 = (np.percentile(A[:, 0], 1) - h, np.percentile(A[:, 1], 1) - h, np.percentile(A[:, 2], 99) + h, np.percentile(A[:, 3], 99) + h)
    넓 = (A[:, 2] - A[:, 0]) * (A[:, 3] - A[:, 1])
    새 = []
    for x0, y0, x1, y1, 칸 in 무리:
        틀 = (int(max(0, x0 - c)), int(max(0, y0 - c)), int(min(g.size[0], x1 + c)), int(min(g.size[1], y1 + c)))
        여기 = []
        for f in 다시배율:
            for b in _찾기(망, g, 배 * f, 틀):
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                if b[4] < 점 or (int(cy // c), int(cx // c)) not in 칸 or not (본[0] <= cx <= 본[2] and 본[1] <= cy <= 본[3]):
                    continue
                ix = np.maximum(0, np.minimum(b[2], A[:, 2]) - np.maximum(b[0], A[:, 0]))
                iy = np.maximum(0, np.minimum(b[3], A[:, 3]) - np.maximum(b[1], A[:, 1]))
                if (ix * iy > 겹 * np.minimum((b[2] - b[0]) * (b[3] - b[1]), 넓)).any():
                    continue
                여기.append(tuple(float(v) for v in b))
        여기 = [b for b in _겹침거름(여기) if b[3] - b[1] >= 0.5 * h]      # 절 번호 같은 아주 작은 글자는 뺌
        if len(여기) < 최소:                          # 외톨이(얼룩 · 쪽 번호)
            continue
        B = np.array([b[:4] for b in 여기]); bh = B[:, 3] - B[:, 1]; 비 = (B[:, 2] - B[:, 0]) / bh
        고름 = (비 >= 0.75) & (비 <= 1.3) & (np.abs(bh / np.median(bh) - 1) <= 0.3)
        if 고름.mean() >= 0.7:                        # 잡음 무리는 폭 · 크기가 제각각
            새 += [b for b, k in zip(여기, 고름) if k]
    return 새


큰흐림 = os.environ.get("OCR_검출큰흐림", "1") != "0"   # 크고 점수 낮은 상자(도장 · 두 글자를 덮은 상자) 빼기 · 0 = 끔
줄거름 = os.environ.get("OCR_검출줄거름", "1") != "0"   # 글자 열이 보통 자간으로 건너가는 가로줄(비친 줄 · 도장 테)은 단 가름에서 뺌 · 0 = 끔 · JS 짝 `글자줄뺌`


def _글자줄뺌(상자, 줄, 최소=3, 몫=0.2):
    """가로줄 y 마다 위아래 글자 사이 틈을 `최소` 쌍 넘게 모아 아래 25% 가 글자 높이의 `몫` 밑이면 뺌.
    틈은 두 가지로 셈 — 어느 쪽이든 밑이면 뺌: 줄 아래 1.5 자 안 글자마다(겹) ·
    줄을 사이에 둔 바로 이웃끼리만(이웃 · 줄이 글자를 가로지르면 0 · 문턱에 그 쪽 `열안틈` 을 더함)."""
    A = np.array([b[:4] for b in 상자], float); w = A[:, 2] - A[:, 0]
    h = float(np.median(A[:, 3] - A[:, 1])); out = []
    이어짐 = lambda 틈, 문: len(틈) >= 최소 and np.percentile(틈, 25) < 문 * h
    이웃문 = 몫 + 열안틈(A, h)
    for y in 줄:
        겹 = []; 이웃 = []
        위글 = (A[:, 1] < y - 0.3 * h) & (A[:, 3] <= y + 0.3 * h)
        for j in np.flatnonzero((A[:, 1] < y + 1.5 * h) & (A[:, 3] > y - 1.5 * h) & ~위글):
            if A[j, 1] < y - 0.3 * h:
                이웃.append(0.0)
                continue
            ov = np.minimum(A[:, 2], A[j, 2]) - np.maximum(A[:, 0], A[j, 0])
            같 = ov >= 0.5 * np.minimum(w, w[j])
            i = np.flatnonzero(같 & (A[:, 3] <= y + 0.3 * h) & (A[:, 3] > y - 1.5 * h))
            if len(i):
                겹.append(A[j, 1] - A[i, 3].max())
            i = np.flatnonzero(같 & (A[:, 1] < A[j, 1]))
            if len(i):
                k = i[A[i, 3].argmax()]                  # 바로 위 글자
                if 위글[k] and A[k, 3] > y - 1.5 * h:
                    이웃.append(A[j, 1] - A[k, 3])
        if not (이어짐(겹, 몫) or 이어짐(이웃, 이웃문)):
            out.append(y)
    return out


def _큰흐림뺌(상자, 점=0.5, 배=1.6):
    """점수 < `점` 이고 높이나 너비가 본문 글자(점수 0.5 넘는 상자 높이 중앙값)의 `배` 넘는 상자를 뺌."""
    hs = [b[3] - b[1] for b in 상자 if b[4] >= 0.5] or [b[3] - b[1] for b in 상자]
    h = float(np.median(hs))
    return [b for b in 상자 if not (b[4] < 점 and max(b[3] - b[1], b[2] - b[0]) > 배 * h)]


두열 = os.environ.get("OCR_검출두열", "1") != "0"   # 이웃 두 열의 글자를 함께 잡은 상자를 둘로 가름 · 0 = 끔


두열사이 = float(os.environ.get("OCR_검출두열사이", "0.93"))   # 두 열 안쪽 간격이 바깥 이웃 열 간격의 이 배 밑이면 한 열을 나눈 두 줄 글(큰 표제 글자 밑 독음) — 안 가름


def _열사이비(A, cx, w, i, W, H, 벗):
    """상자 i 곁(위아래 4 글자)의 왼 · 오른 열 사이 간격 ÷ 그 두 열과 바깥 이웃 열 사이 간격(이웃 열이 없으면 0)."""
    x0, y0, x1, y1 = A[i]
    x = cx[(w < 1.4 * W) & (A[:, 3] > y0 - 4 * H) & (A[:, 1] < y1 + 4 * H)]
    왼 = x[np.abs(x - x0 - w[i] / 4) < 벗 * W]; 오 = x[np.abs(x - x1 + w[i] / 4) < 벗 * W]
    if not len(왼) or not len(오): return 0.0
    l, r = np.median(왼), np.median(오); 밖 = []
    v = x[(x > r + 0.6 * W) & (x < r + 2.2 * W)]; 밖 += [v.min() - r] if len(v) else []
    v = x[(x < l - 0.6 * W) & (x > l - 2.2 * W)]; 밖 += [l - v.max()] if len(v) else []
    return float((r - l) / np.mean(밖)) if 밖 else 0.0


def _두열한번(상자, W, H, 끝도, 사이, 넓=1.6, 좁=1.4, 벗=0.3, 줄수=8):
    """`_두열가름` 한 바퀴 — W · H = 본문 글자 너비 · 높이. 끝도: 위나 아래에 글자가 없는 자리도 봄 · 사이: 가른 자리의 `_열사이비` 를 더함."""
    A = np.array([b[:4] for b in 상자], float); w = A[:, 2] - A[:, 0]
    cx = (A[:, 0] + A[:, 2]) / 2; cy = (A[:, 1] + A[:, 3]) / 2; out = []
    for i, b in enumerate(상자):
        x0, y0, x1, y1 = A[i]
        if w[i] < 넓 * W or y1 - y0 > 넓 * H: out.append(b); continue
        같 = np.minimum(A[:, 2], x1) - np.maximum(A[:, 0], x0) >= 0.5 * np.minimum(w, w[i]); 같[i] = False
        왼 = 같 & (w < 좁 * W) & (np.abs(cx - x0 - w[i] / 4) < 벗 * W); 오 = 같 & (w < 좁 * W) & (np.abs(cx - x1 + w[i] / 4) < 벗 * W)
        위 = (cy < cy[i]) & (A[:, 3] > y0 - H) & (A[:, 3] < y0 + 0.5 * H); 밑 = (cy > cy[i]) & (A[:, 1] < y1 + H) & (A[:, 1] > y1 - 0.5 * H)
        가 = []; 못 = 빔 = False
        for v in (위, 밑):
            if not (같 & v).any(): 빔 = True
            elif (왼 & v).any() and (오 & v).any(): 가.append((A[왼 & v, 2].max() + A[오 & v, 0].min()) / 2)
            else: 못 = True
        if 못 or not 가 or (빔 and (not 끝도 or min(왼.sum(), 오.sum()) < 줄수 or (같 & (w >= 넓 * W)).any())): out.append(b); continue
        사이.append(_열사이비(A, cx, w, i, W, H, 벗))
        m = min(max(float(np.mean(가)), x0 + 0.35 * w[i]), x1 - 0.35 * w[i])
        out += [(b[0], b[1], m, b[3]) + tuple(b[4:]), (m, b[1], b[2], b[3]) + tuple(b[4:])]
    return out


def _두열가름(상자):
    """너비가 본문 글자의 1.6 배 넘는 상자의 바로 위 · 아래에 보통 글자가 왼쪽 반 · 오른쪽 반에 나란하면 둘로 가름(갈릴 것이 없을 때까지).
    한쪽에 글자가 없으면(쪽 끝) 두 열이 저마다 8자 넘고 다른 넓은 상자가 없을 때만.
    가른 자리의 열 사이 비 중앙값이 `두열사이` 밑인 쪽은 그대로(큰 표제 글자 밑에 독음이 두 줄로 달린 판)."""
    if len(상자) < 10: return 상자
    W = float(np.median([b[2] - b[0] for b in 상자])); H = float(np.median([b[3] - b[1] for b in 상자])); 끝도 = False
    처음, 사이 = 상자, []
    while True:
        n = len(상자); 상자 = _두열한번(상자, W, H, 끝도, 사이)
        if len(상자) == n:
            if 끝도: return 처음 if 사이 and np.median(사이) < 두열사이 else 상자
            끝도 = True


def _잡티뺌(상자, 점=0.4, 몫=0.5):
    """점수 < `점` 이고 가로 · 세로 모두 본문 글자의 `몫` 밑인 상자(가름줄 조각 · 잡티)를 뺌."""
    if len(상자) < 10:
        return 상자
    h = float(np.median([b[3] - b[1] for b in 상자])); w = float(np.median([b[2] - b[0] for b in 상자]))
    return [b for b in 상자 if not (b[4] < 점 and b[3] - b[1] < 몫 * h and b[2] - b[0] < 몫 * w)]


상자찾기.배 = None
_배기억 = {}                                     # (시험용 `OCR_검출배기억=1`) 폴더 → 앞 쪽 배율


def _겹침거름(상자, 문=0.5):
    """점수 높은 차례로, 작은 쪽 넓이의 `문` 넘게 겹치는 상자를 뺌(차례는 그대로)."""
    if not 상자:
        return []
    A = np.array([b[:5] for b in 상자], float)
    x0, y0, x1, y1 = A[:, 0], A[:, 1], A[:, 2], A[:, 3]
    넓 = (x1 - x0) * (y1 - y0)
    남, k = np.empty(len(A), np.intp), 0                 # 남긴 상자 번호(앞 k 개) — 남긴 것 모두와 한 번에 견줌(값은 하나씩 견줄 때와 같음)
    for i in np.argsort(-A[:, 4]):
        if k:
            j = 남[:k]
            ix = np.maximum(0, np.minimum(x1[i], x1[j]) - np.maximum(x0[i], x0[j]))
            iy = np.maximum(0, np.minimum(y1[i], y1[j]) - np.maximum(y0[i], y0[j]))
            if (ix * iy > 문 * np.minimum(넓[i], 넓[j])).any():
                continue
        남[k] = i; k += 1
    return [tuple(A[i]) + tuple(상자[i][5:]) for i in sorted(남[:k])]


def 열묶기(상자):
    """[(x0,y0,x1,y1,s)] → [[상자 번호 …] …] 열마다 읽는 차례(열은 오른쪽 → 왼쪽)."""
    n = len(상자)
    if not n:
        return []
    A = np.array(상자, float)
    부 = list(range(n))

    def 뿌(i):
        while 부[i] != i:
            부[i] = 부[부[i]]; i = 부[i]
        return i
    w = A[:, 2] - A[:, 0]; h = A[:, 3] - A[:, 1]
    ov = np.minimum(A[:, None, 2], A[None, :, 2]) - np.maximum(A[:, None, 0], A[None, :, 0])
    틈 = np.maximum(A[:, None, 1], A[None, :, 1]) - np.minimum(A[:, None, 3], A[None, :, 3])     # 위아래 빈틈(겹치면 음수)
    # 같은 열 = x 가 좁은 쪽 폭의 반 넘게 겹치고 위아래 빈틈이 큰 글자 높이의 1.2 배 안
    겹 = (ov >= 0.5 * np.minimum(w[:, None], w[None, :])) & (틈 <= 1.2 * np.maximum(h[:, None], h[None, :]))
    for i, j in zip(*np.nonzero(np.triu(겹, 1))):
        a, b = 뿌(i), 뿌(j)
        if a != b:
            부[a] = b
    무리 = {}
    for i in range(n):
        무리.setdefault(뿌(i), []).append(i)
    # 같은 x 에서 빈틈으로 끊긴 열 조각을 하나로 — 가운데 x 가 글자 폭의 반 안이고 위아래로 안 겹침
    덩 = sorted(무리.values(), key=lambda v: A[v, 1].min())
    가 = lambda v: float(np.median((A[v, 0] + A[v, 2]) / 2))
    폭 = float(np.median(w))
    합친 = []
    for v in 덩:
        for u in 합친:
            if abs(가(u) - 가(v)) < 0.5 * 폭 and A[v, 1].min() >= A[u, 3].max() - 0.2 * 폭:
                u += v; break
        else:
            합친.append(list(v))
    열들 = sorted(합친, key=lambda v: -가(v))
    out = []
    for v in 열들:
        v = sorted(v, key=lambda i: (A[i, 1] + A[i, 3]) / 2)
        if 협주짝:
            out.append(_협주차례(A, v, 폭 if 협주폭 == 50 else float(np.percentile(w, 협주폭)))); continue
        차례 = []; k = 0
        while k < len(v):
            # 옆으로 나란한 덩이(협주) — 오른쪽 줄 다 → 왼쪽 줄
            e = k
            while e + 1 < len(v) and min(A[v[e], 3], A[v[e + 1], 3]) - max(A[v[e], 1], A[v[e + 1], 1]) > 0.3 * min(A[v[e], 3] - A[v[e], 1], A[v[e + 1], 3] - A[v[e + 1], 1]):
                e += 1
            if e == k:
                차례.append(v[k]); k += 1; continue
            덩 = v[k:e + 1]
            가 = np.median((A[덩, 0] + A[덩, 2]) / 2)
            오 = [i for i in 덩 if (A[i, 0] + A[i, 2]) / 2 >= 가]; 왼 = [i for i in 덩 if (A[i, 0] + A[i, 2]) / 2 < 가]
            차례 += sorted(오, key=lambda i: A[i, 1]) + sorted(왼, key=lambda i: A[i, 1])
            k = e + 1
        out.append(차례)
    return out


협주짝 = os.environ.get("OCR_검출협주", "1") != "0"   # 협주 덩이 = 크기가 비슷한 옆 짝이 있는 작은 글자가 이어진 구간(오른쪽 줄 다 → 왼쪽 줄) · 0 = 끔 · JS 짝 `협주차례`
협주폭 = float(os.environ.get("OCR_검출협주폭", "90"))   # '작은 글자' 를 잴 쪽 상자 너비 백분위(큰 글자 폭 · 50 = 옛 중앙값) — 작은 글자가 많은 쪽(언해 협주)도 두 줄로 봄 · JS 짝 `설정.협주폭`


def _협주차례(A, v, 폭, 작=0.85, 겹=0.2):
    """열 하나(가운데 y 차례 상자 번호) → 읽는 차례. 폭 `작` 배 밑 상자가 옆(x 겹침이 좁은 폭의 `겹` 안)에 위아래 0.3 넘게 겹친 짝이 있으면 협주 —
    이어진 협주 상자를 한 덩이로 모아 x 가운데 가장 큰 틈에서 오른쪽 · 왼쪽 줄로 가름.
    짝 없는 작은 글자도 협주에 이어지고 두 줄 가운데 선을 폭의 `겹` 넘게 안 넘으면 협주에 넣음(옆 글자를 못 잡은 자리 · 줄 끝)."""
    w = A[:, 2] - A[:, 0]; 가운데 = (A[:, 0] + A[:, 2]) / 2
    짝 = []
    for i in v:
        hi = A[i, 3] - A[i, 1]
        짝.append(A[i, 2] - A[i, 0] < 작 * 폭 and any(
            j != i and A[j, 2] - A[j, 0] < 작 * 폭 and min(A[i, 2], A[j, 2]) - max(A[i, 0], A[j, 0]) <= 겹 * min(w[i], w[j])
            and min(A[i, 3], A[j, 3]) - max(A[i, 1], A[j, 1]) > 0.3 * min(hi, A[j, 3] - A[j, 1])
            and 0.6 * max(hi, A[j, 3] - A[j, 1]) <= min(hi, A[j, 3] - A[j, 1]) for j in v))   # 두 줄 글자는 크기가 비슷(큰 한자 곁 구결은 아님)
    if any(짝):
        c = sorted(가운데[i] for i, q in zip(v, 짝) if q); d = int(np.argmax(np.diff(c))) + 1
        선 = (np.median(c[:d]) + np.median(c[d:])) / 2
        for k, i in enumerate(v):
            if not 짝[k] and w[i] < 작 * 폭 and ((k and 짝[k - 1]) or (k + 1 < len(v) and 짝[k + 1])) and min(A[i, 2] - 선, 선 - A[i, 0]) <= 겹 * w[i]:
                짝[k] = True
    차례 = []; k = 0
    while k < len(v):
        e = k
        while e + 1 < len(v) and 짝[e + 1] == 짝[k]:
            e += 1
        if not 짝[k]:                          # 협주 아닌 구간은 옛 규칙 그대로
            차례 += _나란차례(A, v[k:e + 1]); k = e + 1; continue
        덩 = v[k:e + 1]; cx = sorted((A[i, 0] + A[i, 2]) / 2 for i in 덩)
        if len(덩) < 2:
            차례 += 덩; k = e + 1; continue
        d = int(np.argmax(np.diff(cx))); 가 = (cx[d] + cx[d + 1]) / 2
        오 = sorted([i for i in 덩 if (A[i, 0] + A[i, 2]) / 2 > 가], key=lambda i: A[i, 1])
        왼 = sorted([i for i in 덩 if (A[i, 0] + A[i, 2]) / 2 <= 가], key=lambda i: A[i, 1])
        차례 += 오 + 왼
        k = e + 1
    return 차례


def _나란차례(A, v):
    """옛 협주 규칙 — 가운데 y 차례에서 이웃끼리 위아래가 0.3 넘게 겹치면 한 덩이(오른쪽 줄 다 → 왼쪽 줄)."""
    차례 = []; k = 0
    while k < len(v):
        e = k
        while e + 1 < len(v) and min(A[v[e], 3], A[v[e + 1], 3]) - max(A[v[e], 1], A[v[e + 1], 1]) > 0.3 * min(A[v[e], 3] - A[v[e], 1], A[v[e + 1], 3] - A[v[e + 1], 1]):
            e += 1
        if e == k:
            차례.append(v[k]); k += 1; continue
        덩 = v[k:e + 1]
        가 = np.median((A[덩, 0] + A[덩, 2]) / 2)
        차례 += sorted([i for i in 덩 if (A[i, 0] + A[i, 2]) / 2 >= 가], key=lambda i: A[i, 1]) + sorted([i for i in 덩 if (A[i, 0] + A[i, 2]) / 2 < 가], key=lambda i: A[i, 1])
        k = e + 1
    return 차례


def 가로줄(g, 상자, 몫=0.4):
    """가로 먹줄(광곽 윗줄 · 단 사이 가름줄) y 들 — 줄 위아래 글자는 같은 열로 잇지 않음."""
    return [y for y, _, _ in 가로줄들(g, 상자, 몫)]


def _옆불림(m, r):
    """불 배열을 마지막 축으로 r 칸씩 불림(`scipy.ndimage.binary_dilation` 1 차원과 같음)."""
    m = np.asarray(m, bool); out = m.copy()
    for d in range(1, r + 1):
        out[..., d:] |= m[..., :-d]; out[..., :-d] |= m[..., d:]
    return out


def _토막(v):
    """1 차원 불 배열 → (토막 번호 1 … n · 0 = 빈칸, n) — `scipy.ndimage.label` 1 차원과 같음."""
    v = np.asarray(v, bool)
    시작 = v & ~np.concatenate(([False], v[:-1]))
    lab = np.cumsum(시작) * v
    return lab.astype(np.int32), int(시작.sum())


def 먹판(g, 상자):
    """(상자 자리를 지운 먹, 상자 자리). 먹 문턱 = 글자 자리 바탕(75%)과 획(5%)의 가운데."""
    if getattr(g, "mode", "L") != "L":
        g = g.convert("L")
    a = np.asarray(g, np.float32)
    A0 = np.array([b[:4] for b in 상자], float)
    k = lambda v: max(0, int(v))                 # ⚠ 슬라이스 끝도 0 이상(음수면 뒤에서부터 셈)
    안 = a[k(A0[:, 1].min()):k(A0[:, 3].max()), k(A0[:, 0].min()):k(A0[:, 2].max())]
    획 = np.concatenate([a[k(y0):k(y1), k(x0):k(x1)].ravel() for x0, y0, x1, y1, *_ in 상자[:200]])
    먹 = a < (float(np.percentile(안, 75)) + float(np.percentile(획, 5))) / 2 if 안.size and 획.size else a < float(np.percentile(a, 90)) * 0.6
    덮 = np.zeros_like(먹)
    for x0, y0, x1, y1, *_ in 상자:
        덮[k(y0):k(np.ceil(y1)), k(x0):k(np.ceil(x1))] = True
    return 먹 & ~덮, 덮


def 세로줄찾기(먹, x, y0, y1, 창, 바깥=-1):
    """x ± 창 안에서 y0 ~ y1 의 반 넘게 먹이 이어진 세로줄 가운데 가장 바깥 것(−1 = 왼쪽 · +1 = 오른쪽)의 x · 없으면 None."""
    H, W = 먹.shape
    a, b = max(0, int(x - 창)), min(W, int(x + 창) + 1)
    y0, y1 = max(0, int(y0)), min(H, int(y1))
    if b - a < 7 or y1 - y0 < 10:
        return None
    m = _옆불림(먹[y0:y1, a:b], 3)                 # 1° 안팎 기운 줄 · 굵기
    된 = np.flatnonzero(m.mean(0) >= 0.5)
    if not len(된):
        return None
    return a + int(된[0] if 바깥 < 0 else 된[-1])


def 가로줄들(g, 상자, 몫=0.4, 판=None):
    """`가로줄` 과 같되 [(y, x0, x1)] — 줄마다 이어진 가로 구간. 판: 미리 센 `먹판` 결과."""
    if not 상자:
        return []
    a = np.asarray(g, np.float32)
    먹, 덮 = 판 if 판 is not None else 먹판(g, 상자)
    A = np.array([b[:4] for b in 상자], float)
    h = float(np.median(A[:, 3] - A[:, 1]))
    xa, xb = max(0, int(A[:, 0].min())), min(a.shape[1], int(np.ceil(A[:, 2].max())))
    if xb - xa < 4 * h:
        return []
    b = max(2, int(h / 2))                       # 글자 반 높이씩 묶어 봄(기운 줄)
    out = []
    for y in range(0, a.shape[0] - b + 1, max(1, b // 4)):
        m = _옆불림(먹[y:y + b, xa:xb].any(0), 3)
        if not m.any():
            continue
        # 상자 자리는 건너도 됨 — 다만 이은 구간의 반 넘게가 상자 밖 먹이어야
        lab, n = _토막(m | 덮[y:y + b, xa:xb].any(0))
        길 = np.bincount(lab)[1:]; 먹수 = np.bincount(lab[m], minlength=n + 1)[1:]
        두께 = 먹[y:y + b, xa:xb].sum(0)
        if not (두께 > 0).any() or np.median(두께[두께 > 0]) > 0.3 * b:     # 줄은 얇음
            continue
        r = 먹[y:y + b, xa:xb]
        얇 = (r[:-2] | r[1:-1] | r[2:]).mean(1).max() if len(r) > 2 else 0   # 점선 줄은 세 줄 높이 안에 몰림
        긴 = np.flatnonzero((길 >= 몫 * (xb - xa)) & (먹수 >= 0.5 * 길)) + 1
        if len(긴):
            토막 = np.flatnonzero((길 >= 0.15 * (xb - xa)) & (먹수 >= 0.5 * 길)) + 1    # 구간은 끊긴 토막까지
            xs = np.flatnonzero(np.isin(lab, 토막))
            out.append((y + b / 2, xa + int(xs.min()), xa + int(xs.max()) + 1))
        elif m.mean() >= 0.5 and 얇 >= 0.3:          # 끊긴(점선) 가름줄
            xs = np.flatnonzero(m)
            out.append((y + b / 2, xa + int(xs.min()), xa + int(xs.max()) + 1))
    합 = []
    for v in out:                                # 이어진 줄은 하나로
        if 합 and v[0] - 합[-1][-1][0] <= b:
            합[-1].append(v)
        else:
            합.append([v])
    return [(float(np.mean([t[0] for t in v])), min(t[1] for t in v), max(t[2] for t in v)) for v in 합]


틀밖몫 = 0.2      # 광곽 윗줄 위 · 아랫줄 아래에 놓일 수 있는 글자 몫 — 넘으면 그 줄은 틀이 아님
거름한도 = 0.3     # 이보다 많이 빼게 되면 전부 냄(fallback)


def 본문틀(상자, 줄, 먹=None):
    """가로 먹줄(`가로줄들`) 가운데 광곽 윗 · 아랫줄 → 본문 틀 (x0, y0, x1, y1) · 못 찾으면 None.
    왼 · 오른 끝은 두 줄이 다 있을 때만(먹을 주면 세로 옆줄 자리로)."""
    if not 상자 or not 줄:
        return None
    A = np.array([tuple(b[:4]) + (b[4] if len(b) > 4 else 1.0,) for b in 상자], float)     # 점수 없는 상자는 1
    좋 = A[A[:, 4] >= 0.5] if (A[:, 4] >= 0.5).sum() >= 10 else A
    cy = (좋[:, 1] + 좋[:, 3]) / 2; cx = (좋[:, 0] + 좋[:, 2]) / 2
    a, z = np.percentile(cx, 5), np.percentile(cx, 95)
    덮음 = lambda l: (min(z, l[2]) - max(a, l[1])) / max(1.0, z - a)
    모든줄 = 줄
    위 = [l for l in 줄 if (cy < l[0]).mean() <= 틀밖몫 and (cy > l[0]).mean() >= 0.5]
    아래 = [l for l in 줄 if (cy > l[0]).mean() <= 틀밖몫 and (cy < l[0]).mean() >= 0.5]
    # 틀 줄은 본문 너비를 85% 넘게 덮음 — 또는 좌우 끝이 같은 윗 · 아랫줄 짝이면 60%
    짝 = lambda l, 들: any(abs(l[1] - k[1]) <= 0.03 * max(1.0, z - a) and abs(l[2] - k[2]) <= 0.03 * max(1.0, z - a) for k in 들)
    위, 아래 = ([l for l in 위 if 덮음(l) >= 0.85 or (덮음(l) >= 0.6 and 짝(l, 아래))],
              [l for l in 아래 if 덮음(l) >= 0.85 or (덮음(l) >= 0.6 and 짝(l, 위))])
    T = min(위, key=lambda l: l[0]) if 위 else None     # 가장 바깥 줄 — 덜 뺌
    B = max(아래, key=lambda l: l[0]) if 아래 else None
    # 고른 줄 바깥에 다른 가로줄이 있고 사이에 글자(3% 넘게)가 있으면 안쪽 가름줄 — 그쪽은 안 자름
    사이 = lambda y0, y1: ((cy > y0) & (cy < y1)).mean()
    if T is not None and any(l[0] < T[0] and 사이(l[0], T[0]) > 0.03 for l in 모든줄):
        T = None
    if B is not None and any(l[0] > B[0] and 사이(B[0], l[0]) > 0.03 for l in 모든줄):
        B = None
    if T is None and B is None:
        return None
    x0, x1 = -np.inf, np.inf
    if T is not None and B is not None:
        x0 = min(T[1], B[1]); x1 = max(T[2], B[2])
        if 먹 is not None:                         # 끝마다 세로 옆줄 자리로 · 없으면 그쪽은 안 자름
            창 = 2.5 * float(np.median(좋[:, 3] - 좋[:, 1]))
            x0 = 세로줄찾기(먹, x0, T[0], B[0], 창, -1); x1 = 세로줄찾기(먹, x1, T[0], B[0], 창, +1)
            x0 = -np.inf if x0 is None else x0; x1 = np.inf if x1 is None else x1
    return (x0, T[0] if T else -np.inf, x1, B[0] if B else np.inf)


def 옆열지킴(상자, x0, x1, y0, y1, m):
    """좌우 끝으로 빼게 될 열이 본문 열과 보통 열 간격(1.25 배 안)으로 붙어 있으면 그쪽 끝은 안 씀 → (x0, x1)."""
    cx = np.array([(b[0] + b[2]) / 2 for b in 상자]); cy = np.array([(b[1] + b[3]) / 2 for b in 상자])
    hs = np.array([b[3] - b[1] for b in 상자]); w = float(np.median([b[2] - b[0] for b in 상자]))
    세 = (cy >= y0 - m) & (cy <= y1 + m) & (hs >= 0.7 * np.median(hs))     # 큰 글자로만
    xs = np.sort(cx[세])
    if len(xs) < 2:
        return x0, x1
    열 = [[xs[0]]]
    for v in xs[1:]:
        if v - 열[-1][-1] > 0.5 * w:
            열.append([v])
        else:
            열[-1].append(v)
    가 = np.array([np.median(c) for c in 열])
    안 = 가[(가 >= x0 - m) & (가 <= x1 + m)]
    if len(안) < 2:
        return x0, x1
    간격 = float(np.median(np.diff(안)))
    왼 = 가[가 < x0 - m]; 오 = 가[가 > x1 + m]
    if len(왼) and 안.min() - 왼.max() < 1.25 * 간격:
        x0 = -np.inf
    if len(오) and 오.min() - 안.max() < 1.25 * 간격:
        x1 = np.inf
    return x0, x1


def 가로머리줄(상자, 안, 틀, h):
    """틀 밖으로 뺀 상자 가운데 지킬 것 — 틀 윗줄 위의 외딴 가로 한 줄(8자 이상 · 틀 너비 반 넘게 · 촘촘)과
    본문만 하거나 큰 글자."""
    남 = set(map(tuple, 안))
    밖 = sorted((b for b in 상자 if tuple(b) not in 남), key=lambda b: (b[1] + b[3]) / 2)
    xs = [b[0] for b in 상자] + [b[2] for b in 상자]
    너비 = (min(틀[2], max(xs)) - max(틀[0], min(xs)))
    out, 줄 = [], []
    for b in 밖 + [None]:
        if b is not None and (not 줄 or (b[1] + b[3]) / 2 - (줄[0][1] + 줄[0][3]) / 2 <= 0.6 * h):
            줄.append(b); continue
        if len(줄) >= 8:
            너 = max(c[2] for c in 줄) - min(c[0] for c in 줄)
            촘촘 = sum(c[2] - c[0] for c in 줄) / max(1.0, 너)
            c = np.mean([(d[1] + d[3]) / 2 for d in 줄]); 줄s = set(map(tuple, 줄))
            이웃 = sum(1 for d in 밖 if tuple(d) not in 줄s and abs((d[1] + d[3]) / 2 - c) < 1.5 * h)   # 외따로 놓인 줄만
            if 너 >= 0.5 * 너비 and 촘촘 >= 0.4 and 이웃 < 2 and c < 틀[1]:       # 윗줄 위만
                out += 줄
        줄 = [b] if b is not None else []
    된 = set(map(tuple, out))
    out += [b for b in 밖 if tuple(b) not in 된 and (b[1] + b[3]) / 2 < 틀[1] and b[3] - b[1] >= 0.9 * h]
    return out


def 본문거르기(g, 상자, 잰=None):
    """검출 상자 → (남길 상자들, 까닭). 광곽 틀 밖 상자를 뺌 — 틀을 못 찾거나 · 빼는 몫이 `거름한도` 를 넘거나 ·
    남는 글자가 10 개 밑이면 전부 그대로.
    잰: 빈 목록을 주면, 상자가 하나도 안 빠졌을 때 센 가로 먹줄(`가로줄`)을 담아 줌 — `상자읽기(가로=)` 가 다시 안 세게."""
    if len(상자) < 10:
        return 상자, "상자 적음 — 그대로"
    판 = 먹판(g, 상자)
    줄들 = 가로줄들(g, 상자, 판=판)
    if 잰 is not None:
        잰.append([y for y, _, _ in 줄들])
    틀 = 본문틀(상자, 줄들, 판[0])
    if 틀 is None:
        return 상자, "틀 없음 — 그대로"
    x0, y0, x1, y1 = 틀
    h = float(np.median([b[3] - b[1] for b in 상자])); m = 0.3 * h
    x0, x1 = 옆열지킴(상자, x0, x1, y0, y1, m)
    틀 = (x0, y0, x1, y1)
    안 = [b for b in 상자 if x0 - m <= (b[0] + b[2]) / 2 <= x1 + m and y0 - m <= (b[1] + b[3]) / 2 <= y1 + m]
    안 += 가로머리줄(상자, 안, 틀, h)
    뺌 = len(상자) - len(안)
    if 뺌 > 거름한도 * len(상자) or len(안) < 10:
        return 상자, f"틀 밖 {뺌}/{len(상자)} 너무 많음 — 그대로"
    if 잰 is not None and 안 != 상자:
        잰.clear()
    return 안, f"틀 밖 {뺌}/{len(상자)} 뺌"


띠몫 = float(os.environ.get("OCR_검출띠몫", "0.35"))   # 빈 띠가 글자 높이의 이 몫 넘게면 단 경계(가로 먹줄은 늘 경계)
띠자간 = float(os.environ.get("OCR_검출띠자간", "0.15"))  # 또 열 안 글자 사이 틈(아래 25%)보다 글자 높이의 이 몫 넘게 커야(음수면 끔)
띠겹몫 = float(os.environ.get("OCR_검출띠겹몫", "0.04"))  # 걸친 상자가 한 줄 열 수(덮임 90%)의 이 몫 밑이면 빈 띠로 봄(0 = 하나도 없어야)
띠점 = float(os.environ.get("OCR_검출띠점", "0.4"))   # 빈 띠를 셀 때 점수가 이 밑인 상자(계선 조각 · 잡티)는 안 셈 · 0 = 끔 · JS 짝 `설정.띠점`


def 열안틈(A, h, 덩이=128):
    """열 안 위아래 이웃 글자 사이 틈의 아래 25% 값(글자 높이 배) — 가운데 x 차례 덩이마다 그 x 폭 상자하고만 견줌."""
    if h <= 0 or not len(A):
        return 0.0
    A = A[np.argsort((A[:, 0] + A[:, 2]) / 2, kind="stable")]
    w = A[:, 2] - A[:, 0]; 틈 = []
    for s in range(0, len(A), 덩이):
        B = A[s:s + 덩이]; wb = w[s:s + 덩이]
        k = np.flatnonzero((A[:, 2] > B[:, 0].min()) & (A[:, 0] < B[:, 2].max()))
        C = A[k]
        ov = np.minimum(B[:, None, 2], C[None, :, 2]) - np.maximum(B[:, None, 0], C[None, :, 0])
        dy = C[None, :, 1] - B[:, None, 3]
        ok = (ov >= 0.5 * np.minimum(wb[:, None], w[k][None, :])) & (dy > -0.5 * h) & (dy < 1.5 * h)
        ok &= k[None, :] != np.arange(s, s + len(B))[:, None]
        m = np.where(ok, dy, np.inf).min(1)
        틈.append(m[np.isfinite(m)])
    틈 = np.concatenate(틈)
    return float(np.percentile(np.maximum(틈, 0), 25)) / h if len(틈) else 0.0


def 띠나누기(상자, 몫=None, 줄=()):
    """쪽 너비를 가로지르는 빈 띠가 글자 높이의 `몫` 넘게면 단이 갈림 → [[상자 번호 …] …] 위 → 아래.
    단은 위아래 모두 4줄 넘게 · 남은 경계는 열 안 틈보다 `띠자간` 넘게 커야. `줄`: 가로 먹줄 y — 늘 가름."""
    if not 상자:
        return []
    몫 = 띠몫 if 몫 is None else 몫
    A = np.array([b[:4] for b in 상자], float)
    h = float(np.median(A[:, 3] - A[:, 1]))
    y0, y1 = int(A[:, 1].min()), int(np.ceil(A[:, 3].max()))
    덮 = np.zeros(y1 - y0 + 1, np.int32)
    셈 = [k for k, b in enumerate(상자) if len(b) < 5 or b[4] >= 띠점] if 띠점 > 0 else range(len(상자))
    for a, b in zip(A[셈, 1].astype(int) - y0, np.ceil(A[셈, 3]).astype(int) - y0):
        덮[a:b] += 1
    빈 = np.flatnonzero(덮 <= int(띠겹몫 * np.percentile(덮, 90))) if 띠겹몫 > 0 else np.flatnonzero(덮 == 0)
    자름 = []
    if len(빈):
        덩 = [d for d in np.split(빈, np.flatnonzero(np.diff(빈) > 1) + 1) if len(d) >= 몫 * h]
        자름 = [(y0 + (d[0] + d[-1]) / 2, len(d)) for d in 덩]
    while True:                                  # 4줄 규칙 — 짧은 머리 줄로 쪽을 가르지 않게
        끝 = [y0 - 1] + [y for y, _ in 자름] + [y1 + 1]
        나쁜 = [k for k in range(len(자름)) if min(끝[k + 1] - 끝[k], 끝[k + 2] - 끝[k + 1]) < 4 * h]
        if not 나쁜:
            break
        자름.pop(나쁜[0])
    # ⚠ 4줄 규칙 뒤에(경계를 줄이기만) — 먼저 빼면 시의 띄어쓰기 줄이 4줄 규칙을 넘겨 단이 갈림
    if 자름 and 띠자간 >= 0:
        문 = (열안틈(A, h) + 띠자간) * h
        자름 = [(y, n) for y, n in 자름 if n >= 문]
    자름 = [y for y, _ in 자름]
    자름 = sorted(set(자름) | {float(y) for y in 줄})
    cy = (A[:, 1] + A[:, 3]) / 2
    띠 = np.searchsorted(np.array(자름), cy)
    return [list(np.flatnonzero(띠 == k)) for k in range(len(자름) + 1) if (띠 == k).any()]


def 차례(상자, 줄=()):
    """단(띠) 위 → 아래, 단마다 열 오른쪽 → 왼쪽 — [[상자 번호 …] 열마다]. `줄`: 가로 먹줄 y."""
    out = []
    for 띠 in 띠나누기(상자, 줄=줄):
        sub = [상자[i] for i in 띠]
        out += [[띠[j] for j in 열] for 열 in 열묶기(sub)]
    return out


def 오릴상자(상자, 열):
    """열 하나의 상자 번호들 → 분류기에 줄 상자(학습 그림과 같은 채움 가로 0.63 · 세로 0.78 ·
    `crops` 가 사방 4px 을 더 붙이므로 미리 뺌). 크기는 열의 큰 글자(작은 글자는 작은 글자끼리) 중앙값."""
    A = np.array([상자[i][:4] for i in 열], float)
    w = A[:, 2] - A[:, 0]; h = A[:, 3] - A[:, 1]
    큰 = h >= 0.7 * np.median(h)
    out = []
    for k in range(len(열)):
        같 = 큰 if 큰[k] else ~큰
        rw = float(np.median(w[같])); rh = float(np.median(h[같]))
        rw = max(rw, w[k]); rh = max(rh, h[k])
        cx = (A[k, 0] + A[k, 2]) / 2; cy = (A[k, 1] + A[k, 3]) / 2
        hw = rw / 0.63 / 2; hh = rh / 0.78 / 2
        out.append((int(cx - hw) + 4, int(cy - hh) + 4, int(cx + hw) - 4, int(cy + hh) - 4))
    return out


def 칸상자(원):
    """열 하나의 검출 상자(위 → 아래) → 띄어쓰기 셈(`align.띄울자리`)에 줄 칸 — 가로는 검출 상자,
    위아래는 이웃 글자와의 가운데(열 끝은 빈틈 중앙값의 반만큼)."""
    틈 = [원[k + 1][1] - 원[k][3] for k in range(len(원) - 1)]
    반 = max(0.0, float(np.median(틈)) / 2) if 틈 else 0.0
    out = []
    for k, b in enumerate(원):
        y0 = (원[k - 1][3] + b[1]) / 2 if k else b[1] - 반
        y1 = (b[3] + 원[k + 1][1]) / 2 if k + 1 < len(원) else b[3] + 반
        out.append((int(b[0]), int(y0), int(np.ceil(b[2])), int(np.ceil(y1))))
    return out


def 읽기(mdl, 망, ip, 본문만=None, 원상자=False, 방점=False, 판심뺌=False):
    """쪽 그림 경로(또는 PIL) → 줄(열마다 (글자들, 확신들, 상자들, 열 번호)) · 글자가 없으면 None.
    본문만: 광곽 틀 밖 상자를 뺌 — None 이면 `OCR_검출본문`(기본 켬). 원상자: 줄 끝에 검출 상자들도. 까닭은 `읽기.까닭`.
    방점: 방점 머리가 있는 모델(중세)이면 한글 음절 뒤에 〮 · 〯 를 붙임(읽은 결과용 — 전사대조는 끔).
    판심뺌: 옆 끝 열의 책 이름 · 쪽 번호, 본문 위 책 이름, 옆 쪽 글, 글이 아닌 열을 뺌(읽은 결과용 — 전사대조는 전사문이 가려 주므로 끔)."""
    g = ip if isinstance(ip, Image.Image) else Image.open(ip)
    if g.mode != "L":
        g = g.convert("L")
    열쇠 = os.path.dirname(os.path.abspath(ip)) if isinstance(ip, str) and os.environ.get("OCR_검출배기억", "0") == "1" else None
    상자 = 상자찾기(망, g, _배기억.get(열쇠) if 열쇠 else None)
    if 열쇠:
        _배기억[열쇠] = 상자찾기.배
    if 본문만 is None:
        본문만 = os.environ.get("OCR_검출본문", "1") != "0"
    읽기.까닭 = "끔" if not 본문만 else "상자 없음"
    잰 = []
    if 상자 and 본문만:
        상자, 읽기.까닭 = 본문거르기(g, 상자, 잰)
    줄 = 상자읽기(mdl, g, 상자, True, *잰)
    if 줄 and 본문만 and getattr(mdl, "작은글자뺌", True):     # 모델이 끄면(중세 — 독음 · 협주가 작은 글자) 남김
        줄 = 작은글자뺌(줄) or None
    if 줄 and 본문만 and 판심뺌:
        줄 = 판심.옆쪽빼기(판심.빼기(줄))
        if getattr(mdl, "작은글자뺌", True):               # 중세는 흐려도 맞는 글이 많아 남김
            줄 = 판심.엉터리빼기(줄)
    if 줄 and 방점:
        줄 = 방점붙이기(mdl, g, 줄)
    return [z if 원상자 else z[:4] for z in 줄] if 줄 else None


읽기.까닭 = None
방점표 = {1: "〮", 2: "〯"}


def 방점붙이기(mdl, g, 줄):
    """줄(z[2] = 모델에 준 상자)의 한글 음절 뒤에 방점(〮 한 점 · 〯 두 점) — 방점 머리가 없는 모델이면 그대로. JS 짝 `방점붙이기`."""
    bj = mdl.방점(g, [b for z in 줄 for b in z[2]]) if getattr(mdl, "방점있음", False) is True else None
    if bj is None:
        return 줄
    k = 0; out = []
    for z in 줄:
        글 = list(z[0])
        for i in range(len(글)):
            if bj[k] in 방점표 and _한글음절(글[i]):
                글[i] += 방점표[int(bj[k])]
            k += 1
        out.append((글,) + tuple(z[1:]))
    return out

# 본문만 읽을 때 — 쪽 검출 상자 높이 · 너비 중앙값의 (앞, 뒤) 몫 밑인 상자(절 번호 · 독음 · 난외 작은 글자)를 읽은 뒤 뺌.
#   반복 부호 · 동그라미(작은남김)는 남김. None = 끔. JS 짝 `작은글자뺌`
작은글자 = None if os.environ.get("OCR_검출작은", "1") == "0" else (0.6, 0.7)
작은남김 = ("々", "○")
# 한두 글자뿐인 열의 상자가 모두 쪽 상자 너비 중앙값의 이 몫 밑으로 좁으면 그 열을 뺌(열 사이에 낀 절 번호 — 포갠 작은 한자 숫자). 0 = 끔 · JS 짝 `좁은열`
좁은열 = float(os.environ.get("OCR_검출좁은열", "0.6"))
# 작은 글자라도 열 안에서 위아래 보통 글자 사이에 이 몫(× 상자 높이 중앙값) 밑의 틈으로 이어지면 본문(작게 찍은 토)이라 남김. 0 = 끔 · JS 짝 `이음틈`
이음틈 = float(os.environ.get("OCR_검출작은이음", "0.5"))
이음확신 = 0.9      # 그중 온전한 한글 음절이고 확신이 이 값 이상인 것만(절 번호 한자 숫자 · 부호 조각은 안 됨) · JS 짝


def _한글음절(c):
    """초성 + 중성이 다 있는 한글 음절(옛 자모 포함) — 채움 중성(ᅠ)뿐인 조각 · 한자 · 부호는 아님."""
    d = unicodedata.normalize("NFD", c)
    return len(d) >= 2 and 0x1100 <= ord(d[0]) <= 0x115E and 0x1161 <= ord(d[1]) <= 0x11A7


def _이어진작은(b, 작은표, hm, wm, 글=None, 확=None):
    """한 열의 작은 글자 덩이 가운데 위(와 아래 — 열 끝이면 위만) 보통 글자에 바로 이어진 것의 번호(열 머리 · 옆으로 비낀 것은 아님)."""
    n, 남, j = len(b), set(), 0
    while j < n:
        if not 작은표[j]:
            j += 1
            continue
        e = j
        while e + 1 < n and 작은표[e + 1]:
            e += 1
        if j > 0:
            덩 = list(range(j - 1, min(e + 2, n)))
            이웃 = [j - 1] + ([e + 1] if e < n - 1 else [])
            cx = sum((b[t][0] + b[t][2]) / 2 for t in 이웃) / len(이웃)
            if (all(b[덩[t + 1]][1] - b[덩[t]][3] < 이음틈 * hm for t in range(len(덩) - 1))
                    and abs(sum((b[t][0] + b[t][2]) / 2 for t in range(j, e + 1)) / (e + 1 - j) - cx) < 0.5 * wm):   # 덩이 가운데(한 칸에 나란한 두 줄 토)
                남.update(t for t in range(j, e + 1) if 글 is None or (_한글음절(글[t]) and 확[t] >= 이음확신))
        j = e + 1
    return 남


def 작은글자뺌(줄):
    """줄(열마다 (글자들, 확신들, 상자들, 열 번호, 원상자들)) → 작은 글자를 뺀 줄(빈 열은 뺌)."""
    if not 작은글자:
        return 줄
    원 = [b for z in 줄 for b in z[4]]
    if len(원) < 10:
        return 줄
    A = np.array([b[:4] for b in 원], float)
    hm, wm = float(np.median(A[:, 3] - A[:, 1])), float(np.median(A[:, 2] - A[:, 0]))
    out = []
    for z in 줄:
        작은표 = [c not in 작은남김 and b[3] - b[1] < 작은글자[0] * hm and b[2] - b[0] < 작은글자[1] * wm for c, b in zip(z[0], z[4])]
        이음 = _이어진작은(z[4], 작은표, hm, wm, z[0], z[1]) if 이음틈 else set()
        k = [j for j in range(len(z[0])) if not 작은표[j] or j in 이음]
        if k and 좁은열 and len(k) <= 2 and all(z[0][j] not in 작은남김 and z[4][j][2] - z[4][j][0] < 좁은열 * wm for j in k):
            continue
        if k:
            out.append(([z[0][j] for j in k], [z[1][j] for j in k], [z[2][j] for j in k], z[3], [z[4][j] for j in k]))
    return out


def 상자읽기(mdl, g, 상자, 원상자=False, 가로=None):
    """찾은 상자 → 줄(`읽기` 와 같은 꼴) · 상자가 없으면 None. 원상자: 줄마다 5번째로 검출 상자(x0, y0, x1, y1, 점수).
    가로: 이 상자들로 이미 센 `가로줄`(`본문거르기` 의 `잰`) — 없으면 셈."""
    if not 상자:
        return None
    가로 = 가로줄(g, 상자) if 가로 is None else 가로
    열들 = 차례(상자, _글자줄뺌(상자, 가로) if 줄거름 and 가로 else 가로)
    모두 = []; 자리 = []; 원 = []
    for c, 열 in enumerate(열들):
        b = 오릴상자(상자, 열)
        모두 += b; 자리 += [c] * len(b); 원 += [tuple(상자[i]) for i in 열]
    L, V, T, cf = mdl.read(g, 모두)
    줄 = [([], [], [], c, []) for c in range(len(열들))]
    for k, (l, v, t, f) in enumerate(zip(L, V, T, cf)):
        c = 자리[k]
        줄[c][0].append(mdl.letter(l, v, t)); 줄[c][1].append(float(f)); 줄[c][2].append(tuple(int(x) for x in 모두[k]))
        줄[c][4].append(원[k])
    return [z if 원상자 else z[:4] for z in 줄 if z[0]]
