# -*- coding: utf-8 -*-
"""
스캔 쪽 — 이미지에서 열을 찾고, 열을 몇 칸으로든 자를 수 있게 준비한다.

여기서는 '몇 칸으로 자를지'를 정하지 않는다. 그것은 align.py 가 정한다.
이 파일이 하는 일은 자를 자리의 후보를 만들어 주는 것까지다.
"""
import contextlib
import hashlib
import os
import threading
import numpy as np
from PIL import Image, ImageFile
ImageFile.LOAD_TRUNCATED_IMAGES = True

_그림기억, _그림기억수, _그림잠금 = {}, 6, threading.Lock()


def _쪽그림(path):
    """쪽 그림 파일 → {"그림": PIL 회색조, …} — 같은 파일은 최근 몇 장만 한 번 디코드(쪽에 딸린 셈도 이 항목에 둠).
    ⚠ 그림은 여러 기하가 함께 씀(고치지 말 것). 배열은 `_쪽배열` 로 사본을 받을 것."""
    try:
        st = os.stat(path)
        열쇠 = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    except (TypeError, ValueError, OSError):
        return {"그림": _종이만(Image.open(path).convert("L"))}
    with _그림잠금:
        항목 = _그림기억.pop(열쇠, None)
        if 항목 is not None:
            _그림기억[열쇠] = 항목
            return 항목
    항목 = {"그림": _종이만(Image.open(path).convert("L"))}
    with _그림잠금:
        _그림기억[열쇠] = 항목
        while len(_그림기억) > _그림기억수:
            _그림기억.pop(next(iter(_그림기억)))
    return 항목


def _쪽배열(path):
    """`np.array(_종이만(Image.open(path).convert("L")))` 와 같은 배열(새 사본)."""
    return np.array(_쪽그림(path)["그림"])


PAPER_BAND = (60, 0.6, 0.04, 0.08)   # (아주 어두움, 줄의 어두운 몫, 덩이 넓이, 가장자리 가까이) — None = 끔


def _가장자리띠(띠, 넓이, 가까이):
    """검은 줄 띠 가운데 가장자리 가까이에서 시작하는 넓은 덩이만 스캐너 바탕으로 보고 그 안쪽 [a, b) — 판심 · 광곽은 안 셈."""
    n = len(띠); a, b = 0, n
    i = 0
    while i < n:
        if 띠[i]:
            j = i
            while j < n and 띠[j]:
                j += 1
            if j - i >= 넓이 * n:
                if i <= 가까이 * n:
                    a = max(a, j)
                if j >= (1 - 가까이) * n:
                    b = min(b, i)
            i = j
        else:
            i += 1
    return (a, b) if b - a > 0.3 * n else (0, n)


def _종이만(im):
    """스캐너 검은 띠(종이 밖)를 흰색으로 — 띠가 없으면 그림 그대로(같은 객체). 흰 테두리 → 검은 띠 → 종이 꼴 스캔에서
    검은 띠가 열 찾기를 망치지 않게."""
    if not PAPER_BAND:
        return im
    문턱, 몫, 넓이, 가까이 = PAPER_BAND
    g = np.asarray(im)
    어 = g < 문턱
    y0, y1 = _가장자리띠(어.mean(1) > 몫, 넓이, 가까이)
    x0, x1 = _가장자리띠(어[y0:y1].mean(0) > 몫, 넓이, 가까이)
    if (y0, y1, x0, x1) == (0, g.shape[0], 0, g.shape[1]):
        return im
    out = np.full_like(g, 255)
    out[y0:y1, x0:x1] = g[y0:y1, x0:x1]
    return Image.fromarray(out)

INK = 120           # 이보다 어두우면 잉크로 본다
YX_RATIO = 0.867    # 세로 자간 ÷ 가로 자간 기본값
GLYPH = 0.35        # 글자가 있는 줄은 열 폭의 이만큼 이상이 잉크다
# 읽을 때 구간 끝의 가는 글자 이어 붙이기 (_이어잡기)
SPAN_EXTEND = True
SPAN_LOW = 0.15     # 열 폭의 이만큼 넘는 줄을 잇는다
SPAN_REACH = 1.5    # 구간 밖으로 이 자간까지만
SPAN_GAP = 0.4      # 빈 줄이 이 자간 넘게 이어지면 멈춤
# (읽을 때만) 끝맞춤 — 꽉 찬 열의 위 · 아래 끝이 열 중앙값보다 세로 자간의 이 범위만큼 짧으면 중앙값까지 늘림(`_끝맞추기`). 0 = 끔
SPAN_ALIGN = (0.3, 1.5)
SPAN_ALIGN_Q = 75       # 맞출 끝: 아래는 열 끝들의 이 백분위, 위는 (100 − 이것) 백분위
# (읽을 때만) 격자 후보 — 판짜임 열 간격으로 묶인 열 가르기 · 빠진 열 끼우기(`격자기하`) (넓음, 틈, 잉크몫). None = 끔.
#   `geo["격자"]` 로 붙이고 `align.잉크골라` 가 확신으로 고름. JS 짝 `격자기하` · 설정 `격자`
GRID = (1.15, 1.5, 0.01)
# (읽을 때만) 흐린 열 머리 — 이웃 열보다 늦게 시작한 열을 이 밝기 미만(옅은 잉크)으로 위로 다시 찾음(`_연한머리잇기`).
#   0 = 끔. JS 짝 `연한머리잇기` · 설정 `연한머리`
SPAN_FAINT = 160
# (읽을 때만) 아래쪽 꼬리선(쪽번호 줄 · 휜 아래 광곽선) 빼기를 끄는 '세로줄 판' — 이웃 열 사이 세로줄(`세로줄있나`)이
#   열 쌍의 이 몫 넘게 있을 때만 끔. 0 = 한 쌍만 있어도 끔. JS 짝 `쪽기하` · 설정 `꼬리선판`
TAIL_RULED = 0.5
# (읽을 때 · 꼬리선을 볼 때) 본문과 3 자간 넘게 떨어진 쪽 아래 20% 안 덩이의 높이가 (최대, 최소, 몫)의 최소 이상 · 최대 미만 자간이고
#   그 높이에 잉크가 있는 다른 열이 몫 이하면 쪽 번호로 보고 뺌. None = 끔. JS 짝 `글자구간` · 설정 `꼬리번호`
TAIL_NUMBER = (1.0, 0.2, 0.2)
# (같은 때) 꽉 차지 않은 가는 꼬리(높이 < 첫 값 × 자간 — 끊긴 · 물결진 아래 광곽)도 빼되, 본문과의 빈 틈이 열 가운데 ± 0.45 가로 자간
#   띠에서 `SPAN_LOW` 넘는 줄이 둘째 값 이하일 때만(기운 쪽은 글자가 열 밖으로 비켜나 열 안만 보면 빈 틈). None = 끔. JS 짝 · 설정 `꼬리선토막`
TAIL_LINE = (0.2, 2)
# (같은 때) 쪽 머리 제목 글자 떼기 — 열 시작의 (몫) 넘게가 가운데값 ± (띠) 자간에 모였는데 어떤 열만 (위) 자간 넘게 위에서 시작하고,
#   그 머리와 본문 사이에 (틈) 자간 넘는 빈 줄이 있으면 본문부터. (위, 틈, 띠, 몫) · None = 끔. JS 짝 `머리떼기` · 설정 `머리떼기`
HEAD_DROP = (0.8, 0.7, 0.3, 0.6)
_머리떼기끔 = threading.local()             # `머리떼기없이` — 이 스레드에서만 HEAD_DROP 을 끔


@contextlib.contextmanager
def 머리떼기없이():
    """이 스레드의 기하 계산에서만 `HEAD_DROP` 을 끔(전역값은 그대로 — 서버는 여러 요청을 함께 셈). 대조 `책머리` 후보용."""
    옛 = getattr(_머리떼기끔, "켬", False)
    _머리떼기끔.켬 = True
    try:
        yield
    finally:
        _머리떼기끔.켬 = 옛


# 읽을 때 광곽 높이를 열마다 따로 (_열광곽) — 기운·휜 광곽 대비
FRAME_LOCAL = True
FRAME_LOCAL_FILL = 0.6    # 열 + 안쪽 고랑 띠의 이만큼이 잉크인 줄을 광곽 가로줄로
FRAME_LOCAL_REACH = 0.35  # 쪽 광곽 줄에서 세로 자간의 이만큼 안에서만 찾음
FRAME_LOCAL_EDGE = 8      # 찬 줄에서 이 px 까지 흐린 줄(열 폭의 GLYPH 넘는 줄)도 광곽 줄로 친다
# (읽을 때만) 휜 위 광곽 가로줄 — 쪽 광곽(`_frame_read`)을 못 찾은 쪽에서 열마다 쪽 T 근처의 옅은(이 밝기 미만) 가로줄을
#   기울어도 찾아 그 아래에서 열을 시작(`_휜광곽`). 0 = 끔. JS 짝 `휜광곽` · 설정 `휜광곽`
FRAME_CURVE = 160
FRAME_CURVE_BAND = 0.08          # 띠 높이(세로 자간 몫) — 줄이 이만큼 기울어도 찬 것으로
FRAME_CURVE_FILL = (0.8, 0.6)    # 열 띠 · 양옆 고랑(있는 것 모두)을 이만큼 덮어야 광곽 줄
FRAME_CURVE_REACH = 1.0          # 쪽 T 에서 세로 자간의 이만큼 위아래만 찾음
FRAME_CURVE_JUMP = 0.3           # 가장 가까운 찾은 열(양옆)과 모두 이 자간 넘게 다르면 버림
FRAME_CURVE_BG = 0.75            # 잉크 문턱 = min(FRAME_CURVE, 띠 밝기 중앙값(종이) × 이것) — 회색 종이 대비
# (읽을 때만) 흐린 잉크 쪽 — 잉크 문턱을 min(쪽 가운데 잉크(1 백분위) + 앞 값, 종이(90 백분위) − 뒤 값)까지 올림(`연한잉크문턱`).
#   기본 문턱 기하와 둘 중 고르기는 `align.잉크골라`. None = 끔. JS 짝 `연한잉크문턱` · 설정 `연한잉크`
INK_FAINT = (70, 45)


# (읽을 때만) 어두운 종이 — (가운데 종이 중앙값 − 앞 값)이 INK − 뒤 값 이하이면 그 값을 문턱으로(밝게 한 잉크그림 · `align.잉크골라` 가
#   기본 문턱 기하와 고름). None = 끔. JS 짝 `연한잉크문턱` · 설정 `어두운종이`
INK_DARK = (40, 6)


def 연한잉크문턱(g):
    """이 쪽의 잉크 문턱 — 흐린 쪽이면 `INK_FAINT` 로 올린 값, 종이가 어두우면 `INK_DARK` 로 내린 값, 아니면 `INK`."""
    if not INK_FAINT and not INK_DARK:
        return INK
    H, W = g.shape
    c = g[int(H * 0.1):int(H * 0.9), int(W * 0.1):int(W * 0.9)]
    if not c.size:                        # 한 변이 아주 짧은 그림 — JS 짝처럼 기본값
        return INK
    if INK_DARK:
        문 = int(float(np.percentile(c, 50)) - INK_DARK[0])
        if 문 <= INK - INK_DARK[1]:
            return 문
    if not INK_FAINT:
        return INK
    종이, 잉크 = np.percentile(c, 90), np.percentile(c, 1)
    return int(max(INK, min(잉크 + INK_FAINT[0], 종이 - INK_FAINT[1])))

# ── 열 찾기 ──────────────────────────────────────────────────────────
def _columns_at(ink, W, th, 얇음=0):
    """한 문턱으로 잉크 덩어리를 잡아 (덩어리들, 자간). 쓸 만하지 않으면 None. `find_columns` 의 ①② 부분.
    얇음: 이 폭(px) 안 되는 덩어리를 먼저 버림(점선 계선). 0 = 끔."""
    runs, s = [], None
    for x, v in enumerate(ink):
        if v > th and s is None:
            s = x
        elif v <= th and s is not None:
            if x - s > 10: runs.append([s, x])
            s = None
    if s is not None and W - s > 10: runs.append([s, W])
    if 얇음:
        runs = [r for r in runs if r[1] - r[0] >= 얇음]
    if len(runs) < 3: return None

    wmed = np.median([b - a for a, b in runs])          # ② 폭이 절반도 안 되면 여백
    runs = [r for r in runs if (r[1] - r[0]) > wmed * 0.55]
    if len(runs) < 3: return None

    cen = [(a + b) / 2 for a, b in runs]
    d = [gg for gg in np.diff(cen) if gg > 40]
    if not d: return None
    return runs, float(np.median(d))


PITCH_OFF, PITCH_ON = 0.15, 0.12     # 표준 자간에서 이 몫 넘게 벗어나면 / 이 몫 안인 다른 문턱으로 바꿈(읽을 때만)
PITCH_MORE = 1.5    # 간격이 표준 근처라도 다른 문턱이 열을 이 배 넘게 더 찾으면(간격은 PITCH_ON 안) 바꿈. 0 = 끔
# (읽을 때만) 위 두 문턱으로도 표준에서 PITCH_OFF 넘게 벗어나면(점선 계선 · 붙은 열) 가는 덩어리(표준 자간의 PITCH_THIN 미만 폭)를
#   버리고, 더 높은 문턱(최대값의 PITCH_SCAN 배)도 시험해 PITCH_ON 안인 첫 것을 씀. () = 끔.
#   JS 짝 `열찾기` · 설정 `열다시찾기` · `열가는덩이`
PITCH_SCAN = (0.2, 0.3, 0.4, 0.5)
PITCH_THIN = 0.25
# (읽을 때만) 빠진 열 칸수: 잰 간격으로 센 간격이 표준에서 PITCH_ON 넘게 벗어나고 표준으로 센 간격은 그 안이면 그 칸수로.
#   잰 간격 > 표준 × 이 값이면 안 함. 0 = 끔. JS 짝 `열찾기` · 설정 `빈자리표준`
PITCH_FILL = 1.6
# 조각 문턱 — 고른 간격이 표준에서 PITCH_ON 넘게(PITCH_OFF 안) 벗어났을 때, 열 수(`_열수`)가 ±1 안이고 간격이 표준의 이 몫 안인
#   다른 문턱으로 바꿈. 0 = 끔. JS 짝 `열찾기` · 설정 `조각문턱`
#   ⚠ 읽는 경로에는 꺼 둠 — 전사대조만 `find_columns(…, 조각=0.12)` 를 후보 기하로 씀(`대조.조각문턱`).
PITCH_NEAR = 0.0
INK_EDGE = 0.0      # 스캔 양 끝 이 몫에 걸친 진한 띠(제본 그림자)를 열 찾기 전에 지움 — 판심떼기=True 일 때만. 0 = 끔
                    # ⚠ 늘 켜지 말 것 — 전사대조만 `find_columns(…, 끝띠=True)` 로 후보 하나로 씀
EDGE_ZONE = 0.03    # `끝띠=True` 로 부를 때의 그 몫
STRIP_FILL = 0.6    # 그 띠: 띠 높이의 이 몫 넘게 잉크인 세로줄


def _끝띠지우기(ink, 높이, W, 몫):
    """스캔 양 끝 `몫` 안에 걸친 진한 띠(`STRIP_FILL`)와 그 바깥을 0 으로 — 띠에 붙은 본문 열은 남는다."""
    e = int(W * 몫)
    if e <= 0:
        return ink
    진 = ink > 높이 * STRIP_FILL
    out = ink.copy()
    왼 = np.flatnonzero(진[:e])
    if 왼.size:
        b = int(왼[-1])
        while b < W and 진[b]:
            b += 1
        out[:b] = 0
    오 = np.flatnonzero(진[W - e:])
    if 오.size:
        a = W - e + int(오[0])
        while a >= 0 and 진[a]:
            a -= 1
        out[a + 1:] = 0
    return out


def find_columns(g, 판심떼기=True, 표준자간=None, 끝띠=None, 정보=None, 조각=None):
    """
    활자 조판이라 열 간격이 일정하다는 성질을 쓴다.
    ① 잉크로 대략 열을 잡고 ② 여백의 쪽번호를 폭으로 걸러내고
    ③ 쪼개진 열은 합치고 ④ 흐려서 빠진 열은 간격에 맞춰 끼워 넣는다.
    반환: (가로 자간, [(x0, x1), …])  — 오른쪽 열부터 읽는 순서대로

    판심떼기=False 는 읽을 때(한 단 판형) — 대신 양 끝 후보 열(`_가장자리후보`)을 확신도로 가린다.
    표준자간: 문헌 표준 가로 자간(읽을 때만). 끝띠: None 이면 INK_EDGE, True 면 EDGE_ZONE 로 끝 띠 지우기.
    조각: 이 호출만 PITCH_NEAR 대신. 정보: dict 면 빠진 열을 다듬은 범위를 담아 줌.
    """
    H, W = g.shape
    ink = (g[int(H*0.12):int(H*0.88), :] < INK).sum(axis=0).astype(float)
    # 끝 띠 지우기(`_끝띠지우기`) — 판심떼기=True 일 때만.
    몫 = INK_EDGE if 끝띠 is None else (EDGE_ZONE if 끝띠 else 0.0)
    if 몫 and 판심떼기:
        ink = _끝띠지우기(ink, int(H*0.88) - int(H*0.12), W, 몫)
    if ink.max() <= 0:
        return None, []
    # 문턱은 최대값의 0.12. 잡은 덩어리 폭이 자간의 0.18 이하면 90 백분위 기준 문턱으로 다시.
    #   ⚠ 문턱을 늘 낮추면 멀쩡한 쪽에 없던 열이 생긴다.
    골랐 = None
    잡은 = []
    for 문턱 in (ink.max() * 0.12, float(np.percentile(ink, 90)) * 0.25):
        got = _columns_at(ink, W, 문턱)
        잡은.append(got)
        if got is None:
            continue
        if 골랐 is None:
            골랐 = got                       # 둘 다 통과 못 하면 첫 번째를 쓴다
        r, p = got
        if np.median([b - a for a, b in r]) > p * 0.18:
            골랐 = got; break
    if 골랐 is None:
        return None, []
    # 읽을 때만 — 고른 자간이 표준에서 PITCH_OFF 넘게 벗어나거나 다른 문턱이 열을 PITCH_MORE 배 넘게 더 찾으면,
    #   자간이 표준의 PITCH_ON 안인 다른 문턱으로 바꾼다.
    if 표준자간:
        r0, p0 = 골랐
        멀다 = abs(p0 - 표준자간) > 표준자간 * PITCH_OFF
        if 멀다 or PITCH_MORE:
            if len(잡은) < 2:                         # 위 반복이 첫 문턱에서 끝났으면 둘째도 잡아 본다
                잡은.append(_columns_at(ink, W, float(np.percentile(ink, 90)) * 0.25))
            for got in 잡은:
                if got is not None and got is not 골랐 and \
                        abs(got[1] - 표준자간) <= 표준자간 * PITCH_ON and \
                        (멀다 or len(got[0]) >= len(r0) * PITCH_MORE):
                    골랐 = got; break
        근처 = PITCH_NEAR if 조각 is None else 조각     # 조각: 이 호출만 PITCH_NEAR 대신(전사대조 후보 '조각')
        if 근처 and abs(골랐[1] - 표준자간) > 표준자간 * PITCH_ON:
            n0 = _열수(*골랐)
            for got in 잡은:
                if got is not None and got is not 골랐 and abs(got[1] - 표준자간) <= 표준자간 * 근처 \
                        and abs(_열수(*got) - n0) <= 1:
                    골랐 = got; break
        if PITCH_SCAN and abs(골랐[1] - 표준자간) > 표준자간 * PITCH_OFF:
            얇 = 표준자간 * PITCH_THIN
            문턱들 = [ink.max() * 0.12, float(np.percentile(ink, 90)) * 0.25] + [ink.max() * f for f in PITCH_SCAN]
            시험 = [(t, 얇) for t in 문턱들[:2]] + [(t, 0) for t in 문턱들[2:]] + [(t, 얇) for t in 문턱들[2:]]
            넓다, n0 = 골랐[1] > 표준자간, _열수(*골랐)
            for t, w in 시험:
                got = _columns_at(ink, W, t, w)
                # 간격이 넓게 잡혔던 쪽은 열이 줄어드는 후보를 받지 않음
                if got is not None and abs(got[1] - 표준자간) <= 표준자간 * PITCH_ON and                         not (넓다 and _열수(*got) < n0):
                    골랐 = got; break
    runs, pitch = 골랐

    merged = [runs[0]]                                   # ③ 쪼개진 열 합치기
    for r in runs[1:]:
        if (r[0]+r[1])/2 - (merged[-1][0]+merged[-1][1])/2 < pitch * 0.6:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    cen = [(a + b) / 2 for a, b in merged]
    if len(cen) > 2: pitch = float(np.median(np.diff(cen)))
    원자간 = pitch
    pitch = _빠진열자간(cen, pitch, 표준자간)

    wmed2 = float(np.median([b - a for a, b in merged]))
    boxes = [tuple(merged[0])]                           # ④ 사이에 빠진 열 채우기
    for r in merged[1:]:
        c = (r[0] + r[1]) / 2
        prev_c = (boxes[-1][0] + boxes[-1][1]) / 2
        k = max(1, int(round((c - prev_c) / pitch)))
        if 표준자간 and PITCH_FILL and pitch <= 표준자간 * PITCH_FILL and k >= 2 and \
                abs((c - prev_c) / k - 표준자간) > 표준자간 * PITCH_ON:
            k2 = max(1, int(round((c - prev_c) / 표준자간)))
            if abs((c - prev_c) / k2 - 표준자간) <= 표준자간 * PITCH_ON:
                k = k2
        for t in range(1, k):
            mid = prev_c + (c - prev_c) * t / k
            boxes.append((int(mid - wmed2/2), int(mid + wmed2/2)))
        boxes.append(tuple(r))
    out = []
    for a, b in boxes:                                   # 지나치게 넓어진 열은 가운데만
        if b - a > pitch * 0.8:
            c = (a + b) / 2; a, b = int(c - wmed2/2), int(c + wmed2/2)
        out.append((max(0, a), min(W, b)))

    if pitch != 원자간:
        out, 범위, 짧은열 = _빠진열다듬기(g, out, merged, pitch)
        if 정보 is not None and 범위:
            정보["본문범위"] = 범위
            정보["짧은열"] = [out[i] for i in 짧은열]

    # ⑤ 판심 걸러내기 — 양 끝에서 이웃과 간격이 확 벌어진 열(판심)을 뗀다.
    if 판심떼기:
        out = _drop_margin_column(out)
    return pitch, list(reversed(out))


def _빠진열자간(cen, pitch, standard):
    """열 사이 거리가 표준 간격의 정수 배로 모이면 빠진 열을 감안해 간격을 잰다."""
    if not standard or len(cen) < 4 or abs(pitch - standard) <= standard * 0.15:
        return pitch
    gaps = np.diff(cen)
    k = np.maximum(1, np.rint(gaps / standard))
    normalized = gaps / k
    good = np.abs(normalized - standard) <= standard * 0.12
    if np.count_nonzero(good) < 3 or np.mean(good) < 0.8 or not np.any(k[good] >= 2):
        return pitch
    return float(np.median(normalized[good]))


def _빠진열다듬기(g, cols, merged, pitch):
    """끼워 넣은 열의 잉크 중심을 긴 본문 열의 높이 안에서 다시 찾는다."""
    H, W = g.shape
    T, B = page_frame(g, merged, True)
    bounds = []
    for (a, b), p in zip(merged, ink_profile(g, merged)):
        ys = np.flatnonzero(p[T:B] > (b - a) * GLYPH)
        if len(ys) and ys[-1] - ys[0] > pitch * 3:
            bounds.append((T + int(ys[0]), T + int(ys[-1]) + 1))
    if len(bounds) < 3:
        return cols, None, []
    top = max(T, int(np.median([a for a, b in bounds]) - pitch * 0.75))
    bottom = min(B, max(b for a, b in bounds))
    ink = (g[top:bottom] < INK).sum(axis=0)
    out, recovered = [], []
    for i, (a, b) in enumerate(cols):
        if (a, b) in [tuple(c) for c in merged]:
            out.append((a, b)); continue
        c = (a + b) / 2
        lo, hi = max(0, int(c - pitch * 0.4)), min(W, int(c + pitch * 0.4))
        band = ink[lo:hi]
        peak = float(band.max()) if len(band) else 0
        if peak < pitch * 0.15:
            out.append((a, b)); continue
        runs = []
        for y in np.flatnonzero(band > peak * 0.12):
            if runs and y - runs[-1][1] <= pitch * 0.08:
                runs[-1][1] = int(y)
            else:
                runs.append([int(y), int(y)])
        runs = [r for r in runs if r[1] - r[0] >= pitch * 0.2]
        if not runs:
            out.append((a, b)); continue
        r = min(runs, key=lambda r: abs(lo + (r[0] + r[1]) / 2 - c))
        out.append((lo + r[0], lo + r[1] + 1))
        recovered.append(i)
    return out, (top, bottom), recovered


def _열수(runs, pitch):
    """`find_columns` ③④ 를 거친 뒤의 열 수(합치고 빠진 열 끼운 뒤) — 후보를 견줄 때만."""
    merged = [list(runs[0])]
    for r in runs[1:]:
        if (r[0]+r[1])/2 - (merged[-1][0]+merged[-1][1])/2 < pitch * 0.6:
            merged[-1][1] = r[1]
        else:
            merged.append(list(r))
    cen = [(a + b) / 2 for a, b in merged]
    if len(cen) > 2: pitch = float(np.median(np.diff(cen)))
    return 1 + sum(max(1, int(round((b - a) / pitch))) for a, b in zip(cen, cen[1:]))


def _drop_margin_column(cols, ratio=1.18):
    """양 끝에서, 이웃과의 거리가 자간보다 훨씬 먼 열을 떼어낸다."""
    for _ in range(2):
        if len(cols) < 5:
            break
        cen = [(a + b) / 2 for a, b in cols]
        gaps = [cen[i+1] - cen[i] for i in range(len(cen) - 1)]
        med = float(np.median(gaps))
        if med <= 0:
            break
        if gaps[0] > med * ratio:
            cols = cols[1:]
        elif gaps[-1] > med * ratio:
            cols = cols[:-1]
        else:
            break
    return cols


def _가장자리후보(cols, pitch, W):
    """
    읽을 때 양 끝에 후보 열을 붙인다 — 버릴지는 `align.가장자리다듬기` 가 확신도로 정한다.
    한쪽에 둘: 제자리(둘째 열에서 자간 하나 바깥) · 한 칸 더 바깥(못 찾은 열).
    그림 밖 후보와 이미 있는 열과 똑같은 후보는 붙이지 않는다(동점이 CUDA · WASM 에서 갈림).
    ⚠ 자를 때는 쓰지 말 것.
    """
    w = int(np.median([b - a for a, b in cols]))
    c = lambda ab: (ab[0] + ab[1]) / 2
    def 상자(x):
        a, b = int(x - w / 2), int(x + w / 2)
        return (a, b) if a >= 0 and b <= W and (a, b) not in cols else None
    오른 = [상자(c(cols[0]) + pitch)]
    왼 = [상자(c(cols[-1]) - pitch)]
    if len(cols) > 2:
        오른.append(상자(c(cols[1]) + pitch))     # 제자리
        왼.insert(0, 상자(c(cols[-2]) - pitch))
    out = [x for x in 오른 if x] + list(cols) + [x for x in 왼 if x]
    out.sort(key=lambda ab: -(ab[0] + ab[1]))    # 오른쪽 → 왼쪽 (같으면 붙인 차례)
    return out


def _첫글자잇기(prof, cols, spans, Ts, pitch):
    """이웃 열의 시작 높이와 맞는 가는 첫 글자를 빈 줄 너머에서 복구한다."""
    real = [s[0] for s in spans if s]
    if len(real) < 3:
        return spans
    anchor = float(np.median(real))
    for i, s in enumerate(spans):
        if not s or not anchor + pitch * 0.6 < s[0] <= anchor + pitch * 1.5:
            continue
        p, w, end = prof[i], cols[i][1] - cols[i][0], s[0]
        for y in range(s[0] - 1, max(Ts[i], int(s[0] - 1.5 * pitch)) - 1, -1):
            if p[y] > w * SPAN_LOW:
                end = y
            elif end - y > 0.8 * pitch:
                break
        if abs(end - anchor) <= pitch * 0.35 and np.count_nonzero(p[end:s[0]] > w * SPAN_LOW) >= max(3, pitch * 0.1):
            spans[i] = (end, s[1])
    return spans


def _연한머리잇기(faint, cols, spans, Ts, pitch):
    """
    이웃 열보다 늦게 시작한 열(위쪽 글자가 흐림)을 옅은 잉크 무늬 `faint`(`SPAN_FAINT` 미만)로 위로 다시 잇는다.
    빈 줄 한 자간까지 `SPAN_LOW` 를 넘는 줄을 따라 올라가 이웃 열 시작(위에서 1/4) 0.5 자간 안에 닿고,
    그 사이 줄의 30% 넘게 `SPAN_LOW` 를 넘을 때만(뒷면 비침 거름).
    """
    real = sorted(s[0] for s in spans if s)
    if len(real) < 3:
        return spans
    anchor = real[(len(real) - 1) // 4]     # 위에서 1/4 — 흐린 열이 반 넘어도 성한 열 높이를 기준으로
    for i, s in enumerate(spans):
        if not s or s[0] <= anchor + pitch * 0.6:
            continue
        p, w, end = faint[i], cols[i][1] - cols[i][0], s[0]
        for y in range(s[0] - 1, max(Ts[i], int(anchor - pitch * 0.5)) - 1, -1):
            if p[y] > w * SPAN_LOW:
                end = y
            elif end - y > pitch:
                break
        if abs(end - anchor) > pitch * 0.5:
            continue
        if np.count_nonzero(p[end:s[0]] > w * SPAN_LOW) < (s[0] - end) * 0.3:
            continue
        # 이웃 열 시작까지 올림 — 맨 첫 글자는 옅은 문턱으로도 안 잡힐 수 있음
        a = max(Ts[i], min(end, anchor))
        spans[i] = (Ts[i] if a - Ts[i] < pitch * 0.5 else a, s[1])
    return spans


def 칸모양(g, b):
    """
    상자 b=(x0,y0,x1,y1) 안 잉크의 (가로 폭 비율, 한 행이 폭을 채운 최대 비율).
    잉크가 없으면 (0, 0). `align.열마다읽기` 가 '글자가 아닌 칸' 을 가릴 때 쓴다.
    """
    c = g[b[1]:b[3], b[0]:b[2]] < INK
    if c.size == 0 or not c.any():
        return 0.0, 0.0
    xs = np.where(c.any(axis=0))[0]
    return (xs[-1] - xs[0] + 1) / c.shape[1], float(c.sum(axis=1).max()) / c.shape[1]


FRAME_SEG, FRAME_FILL, FRAME_AGREE = 300, 0.85, 0.6
FRAME_GUTTER_CUT = 0.6     # 자르는 경로(교정서버 · 자동 라벨 · 데이터셋)의 `FRAME_GUTTER` — 0 = 끔
# (읽을 때만) 위 · 아래 둘 다 기본값(6% · 95%)으로 떨어진 쪽만 한쪽씩 다시 찾음(쪽 머리 줄 · 쪽 번호 줄표).
#   False = 끔. JS 짝 `광곽` · 설정 `광곽한쪽`
FRAME_ONESIDE = True
FRAME_GUTTER = 0.6        # (읽을 때만) 옛 `_frame` 이 열마다 찾은 줄은 옆 고랑의 이 몫 넘게 찬 것만 광곽으로(0 = 끔 · `page_frame`)


EDGE_MOVE = True 
EDGE_MOVE_GAP = 0.45     # 줄 안쪽 가장자리에서 자간의 이만큼 들어간 자리로
EDGE_MOVE_MIN = 0.6      # 안쪽 이웃과는 적어도 자간의 이만큼 떨어뜨린다
EDGE_MOVE_INK = 0.45     # 옮길 자리의 잉크가 가운데 열들의 이만큼은 돼야 옮긴다


def 세로줄자리(g, xa, xb, T, B, 토막=FRAME_SEG, 덮개=FRAME_FILL, 합의=FRAME_AGREE):
    """
    `세로줄있나` 와 같되 줄이 있으면 (줄 왼끝, 줄 오른끝) — 토막마다 잡힌 x 들의
    가장 왼쪽·가장 오른쪽의 중앙값. 없으면 None.
    """
    xa, xb = int(min(xa, xb)), int(max(xa, xb))
    if xb - xa < 3:
        return None
    칸, 왼, 오 = 0, [], []
    for y in range(T, B - 토막 // 2, 토막):
        blk = g[y:min(B, y + 토막), xa:xb] < INK
        칸 += 1
        xs = np.where(blk.sum(axis=0) >= 덮개 * blk.shape[0])[0]
        if len(xs):
            왼.append(xa + int(xs[0])); 오.append(xa + int(xs[-1]))
    if 칸 == 0 or len(왼) < 칸 * 합의:
        return None
    return float(np.median(왼)), float(np.median(오))


def _줄에서비키기(g, cols, xpitch, T, B, 최대=3):
    """
    읽을 때 쪽 끝 후보 열 상자 안으로 세로줄(광곽·제본 골 띠)이 지나면 그 열을 줄 안쪽으로 옮긴다
    — 덩어리가 띠에 끌려 띠 위에 잡힌 열. 줄 안쪽 가장자리에서 자간의 `EDGE_MOVE_GAP` 만큼 들어간 자리로,
    안쪽 이웃과는 `EDGE_MOVE_MIN` 보다 가까워지지 않게(더 가까우면 `가장자리다듬기` 가 겹친 열로 봄).
    cols 는 오른쪽 → 왼쪽 차례. 한쪽에서 `최대` 열까지만 본다.
    """
    cols = list(cols)
    n = len(cols)
    if n < 6:
        return cols
    w = int(np.median([b - a for a, b in cols]))
    가 = lambda ab: (ab[0] + ab[1]) / 2
    잉크 = lambda a, b: float((g[T:B, max(0, a):max(0, b)] < INK).mean()) if b > a else 0.0
    기준잉크 = float(np.median([잉크(a, b) for a, b in cols[3:-3]])) if n > 6 else 0.0
    for k in list(range(min(최대, n // 2))) + list(range(n - 1, n - 1 - min(최대, n // 2), -1)):
        a, b = cols[k]
        줄 = 세로줄자리(g, a, b, T, B)
        if 줄 is None:
            continue
        오른끝 = k < n // 2                       # 쪽 오른쪽 끝 → 안쪽은 왼쪽(x 작은 쪽)
        안 = cols[k + 1] if 오른끝 else cols[k - 1]
        if 오른끝:
            c = max(줄[0] - xpitch * EDGE_MOVE_GAP, 가(안) + xpitch * EDGE_MOVE_MIN)
            if c >= 가((a, b)):
                continue                             # 안쪽으로 가는 것이 아니면 둔다
        else:
            c = min(줄[1] + xpitch * EDGE_MOVE_GAP, 가(안) - xpitch * EDGE_MOVE_MIN)
            if c <= 가((a, b)):
                continue
        새 = (int(c - w / 2), int(c + w / 2))
        if 잉크(*새) < 기준잉크 * EDGE_MOVE_INK:
            continue                                 # 옮길 자리가 빈 여백이면 둔다
        cols[k] = 새
    return cols


def 세로줄있나(g, xa, xb, T, B, 토막=FRAME_SEG, 덮개=FRAME_FILL, 합의=FRAME_AGREE):
    """
    x 가 [xa, xb) 인 띠에 끊기지 않은 세로줄(광곽 선·제본 골의 검은 띠)이 있는가 — `align.가장자리다듬기` 가 씀.

    [T, B) 를 `토막` px 씩 나눠, 토막마다 어느 x 한 줄이라도 잉크가 `덮개` 이상이면
    그 토막에 줄이 있다고 본다. 토막의 `합의` 이상에 있으면 참.
    토막으로 나누는 까닭 — 쪽이 휘어 줄이 기운다. 글자 획은 글자 사이가 비어 토막을 덮지 못한다.
    """
    xa, xb = int(min(xa, xb)), int(max(xa, xb))
    if xb - xa < 3:
        return False
    칸 = 맞 = 0
    for y in range(T, B - 토막 // 2, 토막):
        blk = g[y:min(B, y + 토막), xa:xb] < INK
        칸 += 1
        맞 += int((blk.sum(axis=0) >= 덮개 * blk.shape[0]).any())
    return 칸 > 0 and 맞 >= 칸 * 합의


# ── 열 안에서 글자가 있는 구간 찾기 ──────────────────────────────────
def _frame(g, x0, x1, 한쪽=False):
    """이 열에서 광곽(테두리) 가로줄의 위·아래. 못 찾으면 None. 한쪽=True 면 (위 또는 None, 아래 또는 None)."""
    H = g.shape[0]
    p = (g[:, x0:x1] < INK).sum(axis=1).astype(float)
    hits = np.where(p >= (x1 - x0) * 0.90)[0]      # 테두리는 열 폭을 거의 다 채운다
    top = [y for y in hits if y < H * 0.25]
    bot = [y for y in hits if y > H * 0.75]
    if 한쪽:
        return (top[0] + 6 if top else None, bot[-1] - 6 if bot else None)
    if not top or not bot:
        return None
    return top[0] + 6, bot[-1] - 6


def _고랑찬몫(g, 순, c, y0, y1):
    """열 c 의 양옆 고랑(순 = x 로 늘어놓은 열들)에서 y0..y1 줄 중 가장 많이 찬 줄의 잉크 몫 — 둘 중 큰 쪽."""
    j, 몫 = 순.index(c), 0.0
    for k in (j - 1, j + 1):
        if 0 <= k < len(순):
            x0, x1 = (순[k][1], c[0]) if k < j else (c[1], 순[k][0])
            if x1 - x0 < 3 or y1 <= max(0, y0):
                continue
            띠 = g[max(0, y0):y1, x0:x1] < INK
            몫 = max(몫, float(띠.mean(axis=1).max()))
    return 몫


# (읽을 때만) `_frame_read` 가 모은 광곽 후보 줄 중 첫 열 ~ 끝 열 폭의 이 몫 넘게 찬 줄만 씀(좁은 열을 채운 글자 가로획을 광곽으로 잡지 않게).
#   넘는 줄이 없으면 옛 줄 그대로. None = 끔. JS 짝 `광곽합의` · 설정 `광곽무리폭`
FRAME_READ_SPAN = 0.4


def _frame_read(g, cols, fill=0.90, agree=0.30):
    """
    광곽(테두리) 안쪽 위·아래를 '열들의 합의'로 찾는다. 못 찾으면 None. 읽을 때만(`page_frame(읽기=True)`).

    행마다 열 폭의 `fill` 넘게 찬 열의 비율이 `agree` 이상인 줄을 모아,
    위 30% · 아래 30% 에서 가장 안쪽 줄의 안쪽을 쓴다(쌍줄의 바깥 줄 · 스캔 가장자리 띠를 피함).
    """
    H = g.shape[0]
    표 = np.zeros(H)
    for x0, x1 in cols:
        표 += ((g[:, x0:x1] < INK).sum(axis=1) >= (x1 - x0) * fill)
    표 /= len(cols)
    줄, ys = [], np.where(표 >= agree)[0].tolist()
    for y in ys:                                   # 이어진 행 = 굵은 선 하나
        if 줄 and y - 줄[-1][1] <= 3: 줄[-1][1] = y
        else: 줄.append([y, y])
    줄 = [r for r in 줄 if r[0] > H * 0.01 and r[1] < H * 0.99]   # 스캔 가장자리
    위 = [r for r in 줄 if r[1] < H * 0.30]
    아래 = [r for r in 줄 if r[0] > H * 0.70]
    if not 위 or not 아래:
        return None
    if FRAME_READ_SPAN:                            # 글자 무리 폭을 넘게 찬 줄만(글자 가로획 거름) — 없으면 옛 줄
        a, b = int(min(c[0] for c in cols)), int(max(c[1] for c in cols))
        찬 = lambda r: float((g[r[0]:r[1] + 1, a:b] < INK).mean(axis=1).max()) >= FRAME_READ_SPAN
        위 = [r for r in 위 if 찬(r)] or 위
        아래 = [r for r in 아래 if 찬(r)] or 아래
    T, B = 위[-1][1] + 4, 아래[0][0] - 4            # 가장 안쪽 줄의 안쪽
    return (T, B) if B - T > H * 0.4 else None


def page_frame(g, cols, 읽기=False):
    """
    이 쪽의 광곽(테두리) 안쪽 위·아래.

    읽을 때와 자를 때가 일부러 다르다:
      · 읽기 — `_frame_read` 로 광곽 안쪽까지 바짝.
      · 자르기 — `_frame` 중앙값으로 넉넉하게.
    ⚠ 자르는 쪽에 `_frame_read` 를 쓰지 말 것 — 띠가 글자를 물어 상자가 밀린다.
    """
    if 읽기:
        got = _frame_read(g, cols)
        if got:
            return got
    H = g.shape[0]
    frames = [_frame(g, x0, x1) for x0, x1 in cols]
    got = [f for f in frames if f]
    T기본 = B기본 = False
    if len(got) < max(2, len(cols) // 3):
        T, B = int(H * 0.06), int(H * 0.95)
        T기본 = B기본 = True
    else:
        T = int(np.median([f[0] for f in got]))
        B = int(np.median([f[1] for f in got]))
        문턱 = FRAME_GUTTER if 읽기 else FRAME_GUTTER_CUT
        if 문턱:
            # 열마다 찾은 줄 중 옆 고랑까지 찬 것만 광곽으로(굵은 글자 획 거름). 위 · 아래 따로, 둘 미만이면 기본값.
            순 = sorted(cols)
            위 = [f[0] for f, c in zip(frames, cols) if f and _고랑찬몫(g, 순, c, f[0] - 10, f[0] - 2) >= 문턱]
            아래 = [f[1] for f, c in zip(frames, cols) if f and _고랑찬몫(g, 순, c, f[1] + 2, f[1] + 10) >= 문턱]
            T = int(np.median(위)) if len(위) >= 2 else int(H * 0.06)
            B = int(np.median(아래)) if len(아래) >= 2 else int(H * 0.95)
            T기본, B기본 = len(위) < 2, len(아래) < 2
    if 읽기 and FRAME_ONESIDE and FRAME_GUTTER and T기본 and B기본:
        순 = sorted(cols)
        한쪽 = [_frame(g, x0, x1, True) for x0, x1 in cols]
        if T기본:
            위 = [f[0] for f, c in zip(한쪽, cols) if f[0] is not None and _고랑찬몫(g, 순, c, f[0] - 10, f[0] - 2) >= FRAME_GUTTER]
            if len(위) >= 2:
                T = int(np.median(위))
        if B기본:
            아래 = [f[1] for f, c in zip(한쪽, cols) if f[1] is not None and _고랑찬몫(g, 순, c, f[1] + 2, f[1] + 10) >= FRAME_GUTTER]
            if len(아래) >= 2:
                B = int(np.median(아래))
    if 읽기 and FRAME_GUTTER_LINE:
        위, 아래 = _고랑줄(g, cols, FRAME_GUTTER_LINE)
        if 위 is not None and T < 위 < T + H * 0.1:
            T = 위
        if 아래 is not None and B - H * 0.1 < 아래 < B:
            B = 아래
    if (읽기 or CUT_EDGE_OPEN) and B기본:
        # 기본 아래끝을 여러 본문 열이 가로지르면 마지막 글자를 함께 읽는다.
        w = max(1, int(np.median([b - a for a, b in cols])))
        near = 0
        for a, b in cols:
            p = (g[:, a:b] < INK).sum(axis=1)
            near += int(np.count_nonzero(p[max(T, B - w):B] > (b - a) * BOTTOM_OPEN_LINE) >= w * 0.15 and np.count_nonzero(p[B:min(H, B + w)] > (b - a) * BOTTOM_OPEN_LINE) >= w * 0.15)
        if near >= max(3, len(cols) * 0.3):
            B = _아래멈춤(g, cols, B) if BOTTOM_STOP else H
    if (읽기 or CUT_EDGE_OPEN) and T기본 and TOP_OPEN_GAP and T == int(H * 0.06):
        T = _위풀기(g, cols, T, B)
    if B - T < H * 0.4:
        T, B = int(H * 0.06), int(H * 0.95)
    return T, B


# (읽을 때만) 쌍줄 광곽의 가는 안쪽 줄 — `_frame`(90%)에 안 걸리는 줄. 열 폭의 이 몫 + 옆 고랑의 이 몫을 함께 채운 줄이
#   열의 30% 넘게 같은 높이에 있으면 광곽 줄로 봄. 옛 경계보다 조금 안쪽(쪽 높이 10% 안)일 때만 옮김. 0 = 끔
FRAME_GUTTER_LINE = 0.6

# (읽을 때만) 기본 아래끝(H × 0.95)을 풀지 볼 때 세는 줄 — 열 폭의 이 몫 넘게 잉크인 줄(옛 값 GLYPH).
BOTTOM_OPEN_LINE = SPAN_LOW
# 풀 때 옛 아래끝 밑 첫 광곽 줄에서 멈춤 — 열과 옆 고랑을 함께 이 몫 넘게 채운 줄이 열의 30% 넘게. 0 = 그림 끝까지(옛 동작)
BOTTOM_STOP = 0.5
BOTTOM_STOP_REACH = 12   # 기운 · 휜 줄 — 열마다 찬 줄을 위아래 이 화소만큼 번지게 해 같은 높이로 셈


# (읽을 때만) 기본 위끝(H × 0.06)을 여러 열의 글자가 가로지르면 글자 머리까지 올림 — 열 폭의 이 몫 넘는 빈 줄에서 멈춤. 0 = 끔
TOP_OPEN_GAP = 0.5

# 자를 때도 위 두 풀기 + 풀린 쪽에 꼬리 규칙(`TAIL_NUMBER` · `TAIL_LINE`)을 씀. False = 옛 자르기(시험 중 — JS 짝 없음)
CUT_EDGE_OPEN = False


def _위풀기(g, cols, T, B):
    """T 위아래로 글자 줄(`SPAN_LOW`)이 이어지는 열마다 위로 따라 올라가 빈 틈 앞 마지막 글자 줄 → 열의 30% 넘으면 그 중앙값. 읽기.js `위풀기` 짝."""
    w = max(1, int(np.median([b - a for a, b in cols])))
    틈 = max(3, int(w * TOP_OPEN_GAP))
    꼭대기 = []
    for a, b in cols:
        p = (g[:, a:b] < INK).sum(axis=1) > (b - a) * SPAN_LOW
        if np.count_nonzero(p[max(0, T - w):T]) < w * 0.15 or np.count_nonzero(p[T:min(B, T + w)]) < w * 0.15:
            continue
        y, 빈, top = T - 1, 0, T
        while y >= 0 and 빈 <= 틈:
            if p[y]:
                top, 빈 = y, 0
            else:
                빈 += 1
            y -= 1
        if y >= 0 or 빈 > 틈:                  # 그림 끝까지 이어진 열(스캔 가장자리)은 안 믿음
            꼭대기.append(top)
    if len(꼭대기) >= max(3, len(cols) * 0.3):
        return max(0, int(np.median(꼭대기)) - 2)
    return T


def _아래멈춤(g, cols, B, agree=0.3):
    """B 밑에서 처음으로 여러 열이 고랑까지 가로지르는 줄(광곽) 바로 위 — 없으면 그림 끝. 읽기.js `아래멈춤` 짝."""
    H = g.shape[0]
    순 = sorted(cols)
    ink = g[B:H] < INK
    n, r = H - B, BOTTOM_STOP_REACH
    표 = np.zeros(n)
    for k, (x0, x1) in enumerate(순):
        if x1 - x0 < 3:
            continue
        고랑찬 = np.zeros(n, dtype=bool)
        for j in (k - 1, k + 1):
            if 0 <= j < len(순):
                a, b = (순[j][1], x0) if j < k else (x1, 순[j][0])
                if b - a >= 3:
                    고랑찬 |= ink[:, a:b].mean(axis=1) >= BOTTOM_STOP
        찬 = (ink[:, x0:x1].mean(axis=1) >= BOTTOM_STOP) & 고랑찬
        if r:
            c = np.concatenate([[0], np.cumsum(찬)])
            i = np.arange(n)
            찬 = (c[np.minimum(i + r + 1, n)] - c[np.maximum(i - r, 0)]) > 0
        표 += 찬
    hit = np.flatnonzero(표 >= max(2, len(순) * agree))
    return B + int(hit[0]) - 2 if len(hit) else H


def _고랑줄(g, cols, fill, agree=0.3):
    """열 폭 · 옆 고랑을 함께 채운 가로줄이 여러 열에 걸친 높이 — (위 안쪽, 아래 안쪽), 없으면 None."""
    H = g.shape[0]
    순 = sorted(cols)
    if len(순) < 3:
        return None, None
    ink = g < INK
    표 = np.zeros(H)
    for k, (x0, x1) in enumerate(순):
        if x1 - x0 < 3:
            continue
        열찬 = ink[:, x0:x1].mean(axis=1) >= fill
        고랑찬 = np.zeros(H, dtype=bool)
        for j in (k - 1, k + 1):
            if 0 <= j < len(순):
                a, b = (순[j][1], x0) if j < k else (x1, 순[j][0])
                if b - a >= 3:
                    고랑찬 |= ink[:, a:b].mean(axis=1) >= fill
        표 += 열찬 & 고랑찬
    표 /= len(순)
    줄, ys = [], np.where(표 >= agree)[0].tolist()
    for y in ys:
        if 줄 and y - 줄[-1][1] <= 3: 줄[-1][1] = y
        else: 줄.append([y, y])
    줄 = [r for r in 줄 if r[0] > H * 0.01 and r[1] < H * 0.99]
    위 = [r for r in 줄 if r[1] < H * 0.30]
    아래 = [r for r in 줄 if r[0] > H * 0.70]
    return (위[-1][1] + 4 if 위 else None), (아래[0][0] - 4 if 아래 else None)


def _열광곽(g, cols, T, B, xpitch, pitch):
    """
    열마다 광곽 안쪽 위·아래 — 읽을 때만, `_frame_read` 가 쪽 광곽을 찾았을 때만.
    반환: (Ts, Bs) 열마다. 쪽 값보다 안쪽으로만 옮긴다(기운 광곽 줄이 끝 열 띠 안에 들어온 것).

    쪽 광곽 줄(T−4 · B+4) 근처 `FRAME_LOCAL_REACH` 자간 안에서, 열마다 열 + 쪽 가운데 쪽 고랑을
    합친 띠가 `FRAME_LOCAL_FILL` 넘게 찬 줄을 찾는다 — 고랑까지 가로지르는 것은 광곽뿐.
    못 찾은 열은 x 로 양옆(찾은 열)을 곧게 잇는다(`잇기`).
    """
    W = g.shape[1]
    R = max(6, int(FRAME_LOCAL_REACH * pitch))
    쪽가운데 = np.mean([(a + b) / 2 for a, b in cols])
    위, 아래, xs = [], [], []
    for x0, x1 in cols:
        고랑 = max(0, int(xpitch - (x1 - x0)))
        if (x0 + x1) / 2 < 쪽가운데: a, b = x0, min(W, x1 + 고랑)
        else:                        a, b = max(0, x0 - 고랑), x1
        찬 = (g[:, a:b] < INK).sum(axis=1) >= (b - a) * FRAME_LOCAL_FILL
        획 = (g[:, x0:x1] < INK).sum(axis=1) > (x1 - x0) * GLYPH      # `spans_between` 이 글자 줄로 세는 줄
        y0 = max(0, T - 4 - R)
        윗줄 = np.where(찬[y0:T - 4 + R])[0]
        if len(윗줄):
            y = y0 + int(윗줄[-1])                                 # 줄 한가운데(찬 줄) → 흐린 가장자리까지
            e = y
            while e + 1 < len(획) and e + 1 - y <= FRAME_LOCAL_EDGE and 획[e + 1]: e += 1
            위.append(max(y + 4, e + 2))
        else:
            위.append(None)
        y0 = max(0, B + 4 - R)
        아랫줄 = np.where(찬[y0:min(len(찬), B + 4 + R)])[0]
        if len(아랫줄):
            y = y0 + int(아랫줄[0])
            e = y
            while e - 1 >= 0 and y - (e - 1) <= FRAME_LOCAL_EDGE and 획[e - 1]: e -= 1
            아래.append(min(y - 4, e - 2))
        else:
            아래.append(None)
        xs.append((x0 + x1) / 2)

    def 잇기(v, 쪽값, 안쪽):
        """못 찾은 열은 x 로 가장 가까운 양옆(찾은 열)을 곧게 잇는다 — 한쪽뿐이면 그 값. `읽기.js` 짝이라 손으로."""
        있 = [i for i, t in enumerate(v) if t is not None]
        if not 있:
            return [쪽값] * len(v)
        out = []
        for i, t in enumerate(v):
            if t is None:
                왼 = [j for j in 있 if xs[j] <= xs[i]]
                오 = [j for j in 있 if xs[j] >= xs[i]]
                l = max(왼, key=lambda j: xs[j]) if 왼 else None
                r = min(오, key=lambda j: xs[j]) if 오 else None
                if l is None or r is None or xs[r] == xs[l]:
                    t = v[l if r is None else r]
                else:
                    t = int(np.floor(v[l] + (v[r] - v[l]) * (xs[i] - xs[l]) / (xs[r] - xs[l])))
            out.append(안쪽(쪽값, t))
        return out
    return 잇기(위, T, max), 잇기(아래, B, min)


def _휜광곽(g, cols, T, pitch):
    """
    열마다 휜 위 광곽 가로줄 아래 — 읽을 때만, 쪽 광곽(`_frame_read`)을 못 찾은 쪽에서(`FRAME_CURVE`).
    반환: 열마다 시작 높이 목록(쪽 T 보다 안쪽으로만), 못 찾으면 None.

    열 띠와 양옆 고랑(있는 것 모두)을 함께 덮는 줄을 쪽 T ± `FRAME_CURVE_REACH` 자간에서 아래부터 찾는다.
    줄이 기울어도 되게 `FRAME_CURVE_BAND` 자간 높이 띠 안의 x 마다 '잉크가 있나' 로 덮개를 잼.
    양옆 가장 가까운 찾은 열과 모두 `FRAME_CURVE_JUMP` 자간 넘게 다르면 버림. 찾은 열이 셋 · 열의 30% 미만이면 None.
    못 찾은 열은 양옆 찾은 열 사이면 x 로 곧게 잇고, 바깥이면 쪽 T 그대로.
    """
    H = g.shape[0]
    h = max(3, int(FRAME_CURVE_BAND * pitch))
    lo, hi = max(0, int(T - FRAME_CURVE_REACH * pitch)), min(H - h, int(T + FRAME_CURVE_REACH * pitch))
    if hi <= lo or len(cols) < 3:
        return None
    s0, s1 = max(0, lo - h), min(H, hi + 2 * h)
    문턱 = min(FRAME_CURVE, float(np.median(g[lo:hi])) * FRAME_CURVE_BG)
    ink = (g[s0:s1] < 문턱).astype(np.int32)
    cs = np.vstack([np.zeros((1, ink.shape[1]), np.int32), np.cumsum(ink, axis=0)])
    띠 = (cs[h:] - cs[:-h]) > 0                     # 띠[y - s0, x] = 줄 y..y+h-1 에 잉크가 있나
    순 = sorted(cols)
    f열, f고랑 = FRAME_CURVE_FILL
    ys = np.arange(lo, hi)
    R = len(띠)
    v = []
    for x0, x1 in cols:
        k = 순.index((x0, x1))
        고랑 = []
        for j in (k - 1, k + 1):
            if 0 <= j < len(순):
                a, b = (순[j][1], x0) if j < k else (x1, 순[j][0])
                if b - a >= 3:
                    고랑.append((a, b))
        y찾음 = None
        if 고랑:
            # 줄마다 덮개(참 칸 수 ÷ 폭 — `.mean()` 과 같은 값)를 한 번에. 아래부터 첫 자리 = 가장 큰 y
            된다 = 띠[ys - s0, x0:x1].sum(axis=1) / (x1 - x0) >= f열
            for a, b in 고랑:
                줄 = 띠[:, a:b].sum(axis=1) / (b - a)
                최대 = np.full(len(ys), -np.inf)
                for d in range(-h, h + 1):           # 창 [y−h, y+h] 의 최댓값(그림 밖은 뺌)
                    r = ys - s0 + d
                    안 = (r >= 0) & (r < R)
                    최대[안] = np.maximum(최대[안], 줄[r[안]])
                된다 &= 최대 >= f고랑
            if 된다.any():
                y찾음 = int(ys[np.flatnonzero(된다)[-1]])
        v.append(y찾음)
    xs = [(a + b) / 2 for a, b in cols]
    차례 = sorted(range(len(cols)), key=lambda i: xs[i])
    J = FRAME_CURVE_JUMP * pitch
    남김 = list(v)
    for n, i in enumerate(차례):
        if v[i] is None:
            continue
        이웃 = []
        for 방향 in (차례[n - 1::-1] if n > 0 else [], 차례[n + 1:]):
            for j in 방향:
                if v[j] is not None:
                    이웃.append(v[j]); break
        if 이웃 and all(abs(v[i] - u) > J for u in 이웃):
            남김[i] = None
    있 = [i for i in 차례 if 남김[i] is not None]
    if len(있) < max(3, len(cols) * 0.3):
        return None
    out = []
    for i in range(len(cols)):
        t = 남김[i]
        if t is None:
            왼 = [j for j in 있 if xs[j] < xs[i]]
            오 = [j for j in 있 if xs[j] > xs[i]]
            if not 왼 or not 오:
                out.append(T); continue
            l, r = 왼[-1], 오[0]
            t = int(np.floor(남김[l] + (남김[r] - 남김[l]) * (xs[i] - xs[l]) / (xs[r] - xs[l])))
        out.append(max(T, t + h))
    return out


def ink_profile(g, cols):
    """열마다 '그 줄에 잉크가 몇 픽셀인가'. 뒤 계산이 모두 이것을 돌려쓴다."""
    return [(g[:, x0:x1] < INK).sum(axis=1).astype(float) for x0, x1 in cols]


def _이어잡기(p, a, b, w, T, B, pitch, 틈=None, 거리=None):
    """
    구간 끝의 가는 글자를 이어 붙인다 — 읽을 때만 (`SPAN_EXTEND`).
    구간 밖 `SPAN_REACH` 자간 안에서 `SPAN_LOW` 를 넘는 줄을, 빈 줄이 `SPAN_GAP` 자간 넘게 끊기기 전까지 잇는다.
    """
    reach = SPAN_REACH if 거리 is None else 거리
    gap = SPAN_GAP if 틈 is None else 틈
    lim, 끝 = max(T, int(a - reach * pitch)), a
    for y in range(a - 1, lim - 1, -1):
        if p[y] > w * SPAN_LOW: 끝 = y
        elif 끝 - y > gap * pitch: break
    a = 끝
    lim, 끝 = min(B, int(b + reach * pitch)), b
    for y in range(b, lim):
        if p[y] > w * SPAN_LOW: 끝 = y + 1
        elif y - 끝 > gap * pitch: break
    return a, 끝


def _넓은띠(g, cols, xpitch):
    """열마다 (가운데 ± 0.45 가로 자간 띠의 줄마다 잉크 수, 띠 폭) — 자르는 상자 폭. 읽기.js `넓은띠` 짝."""
    h, W, out = xpitch * 0.45, g.shape[1], []
    for a, b in cols:
        x0, x1 = max(0, int((a + b) / 2 - h)), min(W, int((a + b) / 2 + h))
        out.append(((g[:, x0:x1] < INK).sum(axis=1) if x1 > x0 else np.zeros(g.shape[0], dtype=int), x1 - x0))
    return out


def _머리떼기(prof, cols, out, pitch):
    """다른 열보다 훨씬 위에서 시작하고 빈 틈 뒤에 본문이 오는 열의 머리(쪽 머리 제목 글자)를 뗀 구간들 — `HEAD_DROP`."""
    위, 틈, 띠, 몫 = HEAD_DROP
    시작 = [s[0] for s in out if s]
    if len(시작) < 4:
        return out
    med = float(np.median(시작))
    if sum(1 for a in 시작 if abs(a - med) <= 띠 * pitch) < len(시작) * 몫:
        return out
    new = list(out)
    for i, s in enumerate(out):
        if not s or s[0] >= med - 위 * pitch:
            continue
        빈 = prof[i] <= (cols[i][1] - cols[i][0]) * SPAN_LOW
        y, run, 끝 = min(int(med + 띠 * pitch), s[1]) - 1, 0, None
        while y > s[0]:                          # 본문 머리께에서 위로 — 처음 만나는 긴 빈 줄 덩이
            if 빈[y]:
                run += 1
                if run >= 틈 * pitch:
                    끝 = y + run
                    break
            else:
                run = 0
            y -= 1
        if 끝 is not None:
            while 끝 < s[1] and 빈[끝]:
                끝 += 1
            if 끝 < s[1]:
                new[i] = (끝, s[1])
    return new


def spans_between(prof, cols, T, B, pitch, 이어=False, 첫글자=False, 꼬리선=False, 연한=None, 넓은=None):
    """
    T~B 안에서 열마다 글자가 실제로 시작하고 끝나는 y 범위.

    열 폭의 `GLYPH` 이상이 잉크인 줄만 글자 줄로 본다(뒷면 비침 · 계선 거름).
    `이어=True`(읽을 때) 면 구간 끝의 가는 글자를 `_이어잡기` 로 붙인다.
    T · B 는 열마다의 목록이어도 된다(`_열광곽` — 읽을 때).
    연한: 열마다 옅은 잉크 무늬(읽을 때 · `SPAN_FAINT`) — 주면 흐린 열 머리를 `_연한머리잇기` 로 잇는다.
    꼬리선: 본문과 멀리 떨어진 아래쪽 가는 가로줄을 뺀다. 첫글자: `_첫글자잇기` 도 한다.
    넓은: 열마다 (넓은 띠의 줄마다 잉크 수, 띠 폭) — 주면 `TAIL_LINE` 도 본다(`_넓은띠`).
    """
    Ts = list(T) if isinstance(T, (list, tuple)) else [T] * len(cols)
    Bs = list(B) if isinstance(B, (list, tuple)) else [B] * len(cols)
    spans = []
    for i, (x0, x1) in enumerate(cols):
        p, t, b = prof[i], Ts[i], Bs[i]
        hit = np.where(p[t:b] > (x1 - x0) * GLYPH)[0]
        if 꼬리선 and len(hit) > 1:
            gaps = np.flatnonzero(np.diff(hit) > pitch * 3)
            if len(gaps):
                k = int(gaps[-1]) + 1
                tail = hit[k:]
                if t + tail[0] > len(p) * 0.8 and tail[-1] - tail[0] < pitch * 0.15 and np.mean(p[t + tail]) > (x1 - x0) * 0.8:
                    hit = hit[:k]
                elif TAIL_NUMBER and t + tail[0] > len(p) * 0.8 and pitch * TAIL_NUMBER[1] <= tail[-1] - tail[0] < pitch * TAIL_NUMBER[0] \
                        and sum(1 for j in range(len(cols)) if j != i and np.any(prof[j][t + tail[0]:t + tail[-1] + 1] > (cols[j][1] - cols[j][0]) * GLYPH)) \
                        <= max(1, len(cols) * TAIL_NUMBER[2]):
                    hit = hit[:k]                 # 쪽 번호 — 다른 열은 빈 높이의 짧은 외딴 덩이
                elif TAIL_LINE and 넓은 is not None and t + tail[0] > len(p) * 0.8 and tail[-1] - tail[0] < pitch * TAIL_LINE[0] \
                        and (넓은[i][1] < 3 or np.count_nonzero(넓은[i][0][t + hit[k - 1] + 1:t + hit[k]] > 넓은[i][1] * SPAN_LOW) <= TAIL_LINE[1]):
                    hit = hit[:k]                 # 끊긴 · 물결진 아래 광곽 토막 — 넓은 띠에서도 빈 틈 뒤
        s = None if len(hit) == 0 else (t + int(hit[0]), t + int(hit[-1]) + 1)
        if s and 이어 and SPAN_EXTEND:
            s = _이어잡기(p, s[0], s[1], x1 - x0, t, b, pitch)
        spans.append(s)
    real = [s for s in spans if s]
    if not real:
        return None
    Emax = max(e for _, e in real)
    out = []
    for i, s in enumerate(spans):
        if s is None:
            out.append(None); continue
        a, b = s
        if a - Ts[i] < pitch * 0.5:   a = Ts[i]        # 첫 글자가 흐릿해도 위에서 시작한 것으로
        if Emax - b < pitch * 0.6:    b = min(Emax, Bs[i])   # 끝도 마찬가지 (열 광곽 너머로는 안 감)
        out.append((a, b))
    if 첫글자 and 이어 and SPAN_EXTEND:
        out = _첫글자잇기(prof, cols, out, Ts, pitch)
    if 첫글자 and 연한 is not None:
        out = _연한머리잇기(연한, cols, out, Ts, pitch)
    if 꼬리선 and HEAD_DROP and not getattr(_머리떼기끔, "켬", False):
        out = _머리떼기(prof, cols, out, pitch)
    return out


def _끝맞추기(spans, Ts, Bs, pitch):
    """
    꽉 찬 열끼리 위 · 아래 끝을 맞춘다 — 획이 가는 첫 · 끝 글자를 구간이 놓친 열(읽을 때만, `SPAN_ALIGN`).
    끝이 중앙값보다 `SPAN_ALIGN` 범위만큼 짧은 열만 중앙값까지 늘림(줄이지 않음 · 짧은 열 · 열 광곽 너머는 그대로).
    대조.열끝맞춤기하 와 같은 규칙.
    """
    real = [s for s in spans if s]
    if len(real) < 4:
        return spans
    lo, hi = pitch * SPAN_ALIGN[0], pitch * SPAN_ALIGN[1]
    위 = int(np.percentile([a for a, _ in real], 100 - SPAN_ALIGN_Q))
    아래 = int(np.percentile([b for _, b in real], SPAN_ALIGN_Q))
    out = []
    for i, s in enumerate(spans):
        if s is None or s[0] > 위 + hi or s[1] < 아래 - hi:
            out.append(s)
            continue
        a = max(위, Ts[i]) if lo < s[0] - 위 <= hi else s[0]
        b = min(아래, Bs[i]) if lo < 아래 - s[1] <= hi else s[1]
        out.append((min(a, s[0]), max(b, s[1])))
    return out


def 격자기하(geo, 표준, 넓음=None, 틈=None, 잉크몫=None):
    """
    판짜임 열 간격(`표준`)으로 열 찾기를 바로잡은 기하(한 단만) — 바뀐 것이 없으면 None.
    ① 간격의 `넓음` 배를 넘는 열(이웃 열과 묶인 것)을 간격대로 가르고 ② 이웃 열 사이가 간격의 `틈` 배를 넘으면 그 사이에,
    ③ 광곽 안이면 잡힌 열 바깥으로도 간격대로 열을 끼움(띠의 잉크 몫이 `잉크몫` 넘을 때만)
    ④ 잰 열 간격이 표준에서 `PITCH_OFF` 넘게 벗어났으면 글자 간격 · 그림자 · 짐작 칸수도 표준대로.
    값을 안 주면 `GRID`. 전사대조 `대조.격자기하` · 읽는 경로 `page_geometry`(`geo["격자"]`). JS 짝 `격자기하`.
    """
    넓음, 틈, 잉크몫 = (GRID[0] if 넓음 is None else 넓음, GRID[1] if 틈 is None else 틈,
                      GRID[2] if 잉크몫 is None else 잉크몫)
    if geo is None or not 표준 or geo["단"] != 1 or len(geo["cols"]) < 2:
        return None
    g = geo.get("잉크그림")
    g = np.asarray(geo["image"]) if g is None else g
    h, w = g.shape
    폭들 = [b - a for a, b in geo["cols"]]
    한폭 = float(np.median([x for x in 폭들 if x <= 표준] or [표준 * 0.6]))
    rows = (g[int(h * 0.1):int(h * 0.9)] < INK)
    잉크 = rows.sum(0)

    def 다듬기(c):                                # 짐작한 가운데를 그 근처 잉크 무게 중심으로
        a, b = int(max(0, c - 표준 * 0.35)), int(min(w, c + 표준 * 0.35))
        s = 잉크[a:b]
        return (a + float((s * np.arange(len(s))).sum() / s.sum())) if s.sum() > 0 else c

    새 = []                                       # (x0, x1, 옛 번호 | None) — 오른쪽부터
    for i, (a, b) in enumerate(geo["cols"]):
        k = int(round((b - a - 한폭) / 표준)) + 1
        if b - a <= 표준 * 넓음 or k < 2:
            새.append((a, b, i)); continue
        for j in range(k):                         # 묶인 열 — 오른쪽 끝 열부터 간격대로
            c = 다듬기(b - 한폭 / 2 - j * 표준)
            새.append((int(c - 한폭 / 2), int(c + 한폭 / 2), None))
    채운 = []
    for (a0, b0, i0), (a1, b1, _) in zip(새, 새[1:]):
        채운.append((a0, b0, i0))
        사이 = (a0 + b0) / 2 - (a1 + b1) / 2
        m = int(round(사이 / 표준)) - 1
        if 사이 <= 표준 * 틈 or m < 1:
            continue
        for j in range(1, m + 1):
            c = 다듬기((a0 + b0) / 2 - 사이 * j / (m + 1))
            x0, x1 = int(c - 한폭 / 2), int(c + 한폭 / 2)
            if 잉크[max(0, x0):x1].sum() > (x1 - x0) * rows.shape[0] * 잉크몫:
                채운.append((x0, x1, None))
    채운.append(새[-1])
    # 광곽 안이면 잡힌 열 바깥으로도 간격대로 — 끝 쪽 짧은 열을 열 찾기가 놓친 쪽
    줄 = (g[int(h * 0.2):int(h * 0.8)] < 160).mean(0)
    선 = np.flatnonzero(줄 >= 0.4)
    덩 = [z for z in np.split(선, np.flatnonzero(np.diff(선) > 1) + 1) if len(z) >= 3] if len(선) else []
    가 = [(a + b) / 2 for a, b, _ in 채운]
    왼 = [z for z in 덩 if z[-1] < min(가) - 표준 * 0.4]
    오 = [z for z in 덩 if z[0] > max(가) + 표준 * 0.4]
    for 끝, 쪽, 벽 in ((len(채운) - 1, -1, int(왼[-1][-1]) if 왼 else None), (0, 1, int(오[0][0]) if 오 else None)):
        if 벽 is None:
            continue
        c = (채운[끝][0] + 채운[끝][1]) / 2 + 쪽 * 표준
        덧 = []
        while (c - 벽) * -쪽 > 표준 * 0.4:
            c2 = 다듬기(c)
            x0, x1 = int(c2 - 한폭 / 2), int(c2 + 한폭 / 2)
            if 잉크[max(0, x0):x1].sum() > (x1 - x0) * rows.shape[0] * 잉크몫:
                덧.append((x0, x1, None))           # 빈 띠는 건너뛰고 광곽까지
            c += 쪽 * 표준
        채운 = 채운 + 덧 if 쪽 < 0 else 덧[::-1] + 채운
    if all(i is not None for *_, i in 채운):
        return None
    cols = [(max(0, a), min(w, b)) for a, b, _ in 채운]
    T, B = page_frame(g, cols, True)
    if not (0 <= T < B <= h):
        return None
    고칠간격 = abs(geo["xpitch"] - 표준) > 표준 * PITCH_OFF
    pitch = geo["pitch"] * 표준 / geo["xpitch"] if 고칠간격 else geo["pitch"]
    Ts, Bs = _열광곽(g, cols, T, B, 표준, pitch)
    out = geo.copy()
    끝 = geo.get("끝맞춤") if isinstance(geo.get("끝맞춤"), list) else None
    out["끝맞춤"] = [] if 끝 is not None else None
    for key in ("cols", "crop_cols", "spans", "sm", "est"):
        out[key] = []
    for n, ((x0, x1), (_, _, i)) in enumerate(zip(cols, 채운)):
        if i is not None:
            for key in ("cols", "crop_cols", "spans", "sm", "est"):
                out[key].append(geo[key][i])
            if 끝 is not None:
                out["끝맞춤"].append(끝[i])
            continue
        p = ink_profile(g, [(x0, x1)])[0]
        hit = np.flatnonzero(p[Ts[n]:Bs[n]] > (x1 - x0) * GLYPH)
        if not len(hit):
            continue                               # 글자 줄이 없는 띠 — 버림
        span = _이어잡기(p, Ts[n] + int(hit[0]), Ts[n] + int(hit[-1]) + 1, x1 - x0, Ts[n], Bs[n], pitch)
        c = (x0 + x1) / 2
        out["cols"].append((x0, x1))
        out["crop_cols"].append((max(0, int(c - 표준 * 0.45)), min(w, int(c + 표준 * 0.45))))
        out["spans"].append(span)
        out["sm"].append(smooth(p, max(2, pitch / 9)))
        out["est"].append(max(1, int(round((span[1] - span[0]) / pitch))))
        if 끝 is not None:
            out["끝맞춤"].append(None)
    if 고칠간격:                                   # 잘못 잰 열 간격에서 나온 글자 간격 · 그림자 · 짐작 칸수도 판짜임대로
        out["xpitch"], out["pitch"] = 표준, pitch
        out["sm"] = [smooth(p, max(2.0, pitch / 9)) for p in ink_profile(g, out["cols"])]
        out["est"] = [0 if sp is None else max(1, int(round((sp[1] - sp[0]) / pitch))) for sp in out["spans"]]
        out["끝맞춤"] = None
    out.pop("격자", None)
    return out if len(out["cols"]) > len(geo["cols"]) else None


# ── 두 단짜리 판형 ───────────────────────────────────────────────────
def tier_peak(g, cols, lo=0.30, hi=0.70):
    """
    쪽 가운데 띠에서 **열들이 가장 많이 합의하는 가로줄**. (합의도, y, 위, 아래).
    합의도는 '그 줄이 열 폭을 거의 다 채운 열의 비율'이다.

    ⚠ 열 하나만 보면 획이나 계선도 '열 폭을 채운 가로줄'로 잡히므로 열들의 합의로 본다.
    """
    H = g.shape[0]
    if len(cols) < 3:
        return None
    hit = np.zeros(H)
    for x0, x1 in cols:
        p = (g[:, x0:x1] < INK).sum(axis=1)
        hit += (p >= (x1 - x0) * 0.90)
    frac = hit / len(cols)
    y0, y1 = int(H * lo), int(H * hi)
    band = frac[y0:y1]
    if len(band) == 0:
        return None
    k = int(np.argmax(band)) + y0
    peak = float(frac[k])
    th = max(0.10, peak * 0.6)                  # 줄에 두께가 있으니 위아래로 넓힌다
    a = b = k
    while a > y0 and frac[a-1] >= th:
        a -= 1
    while b + 1 < y1 and frac[b+1] >= th:
        b += 1
    return peak, k / H, a, b + 1


def tier_divider(g, cols, agree=0.70):
    """단을 가르는 가운데 가로줄의 (위, 아래). 합의도가 모자라면 None."""
    r = tier_peak(g, cols)
    if r is None or r[0] < agree:
        return None
    return r[2], r[3]


def tier_measure(path):
    """
    이 쪽에서 (가운데 가로줄의 합의도, 쪽 높이에서의 자리). 못 재면 None.
    문헌이 두 단인지 정할 때 쓴다(`page.doc_tiers`).
    """
    g = _쪽배열(path)
    xpitch, cols = find_columns(g)
    if not cols:
        return None
    r = tier_peak(g, cols)
    return None if r is None else (r[0], r[1])


# ── 가름줄 판형 (신문처럼 가로줄로 단을 여럿 나눈 것) ──────────────────
# `단` 자리에 가름줄 높이 목록(쪽 높이에 대한 비율)이 오면 이 갈래를 탄다.
# 잣대는 열 사이 고랑 — 글자 획은 고랑에서 끊기지만 가름줄은 고랑까지 가로지른다.
# ⚠ 쪽 하나로는 못 가른다 — 문헌 단위로 높이를 먼저 정하고(`가름줄판정`) 쪽에서는 그 근처만 찾는다.
def 고랑곡선(g, cols, 띠=4, 채움=0.8):
    """행마다, 열 사이 고랑 중 **가로로 잉크가 꽉 찬** 것의 비율. 위아래 `띠` 줄을 함께 본다(기울기)."""
    ink = (g < INK).astype(np.int32)
    H, W = ink.shape
    cs = np.vstack([np.zeros((1, W), np.int32), np.cumsum(ink, 0)])
    y = np.arange(H)
    any_ = (cs[np.minimum(y + 띠 + 1, H)] - cs[np.maximum(y - 띠, 0)]) > 0
    cx = np.hstack([np.zeros((H, 1), np.int32), np.cumsum(any_, 1)])
    c = sorted(cols)
    고랑 = [(c[i][1], c[i + 1][0]) for i in range(len(c) - 1) if c[i + 1][0] - c[i][1] >= 4]
    G = np.zeros(H)
    for a, b in 고랑:
        G += (cx[:, b] - cx[:, a]) >= (b - a) * 채움
    return G / max(1, len(고랑))


def _줄덩이(G, 문턱=0.15):
    """곡선이 문턱을 넘는 이어진 행들 → [(시작, 끝, 최대값), …]"""
    out, y, H = [], 0, len(G)
    while y < H:
        if G[y] >= 문턱:
            e = y
            while e + 1 < H and G[e + 1] >= 문턱:
                e += 1
            out.append((y, e + 1, float(G[y:e + 1].max())))
            y = e + 1
        else:
            y += 1
    return out


def 가름줄측정(path):
    """(쪽 안쪽의 가장 센 봉우리, [(가운데 높이 비율, 세기), …]). 못 재면 None."""
    g = _쪽배열(path)
    H = g.shape[0]
    xp, cols = find_columns(g)
    if not cols:
        return None
    T, B = page_frame(g, cols, True)
    a, b = int(T + 3 * xp), int(B - 3 * xp)
    if b <= a:
        return None
    # ⚠ 판정은 채움 0.6(가늘고 끊긴 가름줄), 쪽을 자를 때는 0.8(`_가름판_geometry` — 느슨하면 글자 잡음이 줄이 됨).
    G = 고랑곡선(g, cols, 채움=0.6)
    덩 = [((s + e) / 2 / H, m) for s, e, m in _줄덩이(G) if a <= (s + e) / 2 < b]
    return float(G[a:b].max()), 덩


def 가름줄판정(paths, 문턱=0.5, 센줄=0.4, 모음=0.03):
    """
    문헌이 가름줄 판형이면 **가름줄 높이 비율 목록**, 아니면 None.
    쪽들의 봉우리 중앙값이 `문턱` 이상이어야 하고, 가름줄은 쪽의 **절반 넘게**
    같은 높이(±`모음`)에 `센줄` 이상으로 나와야 한다. 쪽 위아래 20% 는 안 본다(제호·날짜 상자 줄).
    """
    return 가름줄정하기([가름줄측정(p) for p in paths], 문턱, 센줄, 모음)


def 최소쪽(n):
    """판정에 쓸 쪽이 몇 개는 있어야 하나. 보통 4, **쪽이 적은 파일**(신문 한 호 3~4쪽)은 있는 만큼 — 단 2 이상."""
    return max(2, min(4, n))


def 가름줄정하기(잰것들, 문턱=0.5, 센줄=0.4, 모음=0.03):
    """`가름줄판정` 의 뒤 절반 — 쪽마다 `가름줄측정` 한 것(못 잰 쪽은 None)을 받는다. 읽기.js 짝."""
    got = [v for v in 잰것들 if v]
    if len(got) < 최소쪽(len(잰것들)) or float(np.median([v[0] for v in got])) < 문턱:
        return None
    점 = sorted((p, k) for k, (_, 덩) in enumerate(got) for p, m in 덩
               if m >= 센줄 and 0.2 <= p <= 0.8)
    줄 = []                                  # 이웃 점과 `모음` 안으로 붙은 것끼리 한 무리
    for p, k in 점:
        if 줄 and p - 줄[-1][-1][0] <= 모음:
            줄[-1].append((p, k))
        else:
            줄.append([(p, k)])
    out = [round(float(np.median([p for p, _ in z])), 4) for z in 줄
           if len({k for _, k in z}) * 2 > len(got)]
    return out or None


# 읽을 때 — 문헌이 정한 가름줄 높이 근처에 이 쪽은 줄이 없을 때도 그 높이에서 자르나. False 면 안 자름(가름줄 없는 한 단 쪽)
#   자르는 경로(학습 라벨)는 그대로 자름 · JS 짝 `가름판기하`
GAREUM_MISS_CUT = False


# 읽을 때 — 가름줄 판형 단마다 광곽 좌우 세로줄(단 높이의 GAREUM_FRAME[0] 넘게 잉크인 x — 글자 열 'ㅣ' 획이 몰리면 0.57 까지(개역) · 옅은 광곽은 쪽마다 0.6 넘는 자리가 있음(사민필지 0.64 ~) — 쪽 왼쪽 · 오른쪽 GAREUM_FRAME[1] 안)
#   바깥(안쪽으로 열 간격의 GAREUM_FRAME[2] 까지)에 가운데가 있는 열을 뺌 — 판심 글씨 · 테두리 선을 'ㅣ · 아' 로 읽지 않게.
#   광곽 = 양쪽에서 **가장 바깥** 긴 줄 덩이(안쪽 줄은 계선일 수 있음 — 독립신문 · 개역) · 스캔 가장자리(1%)에 닿은 덩이는 뺌.
#   이 판형은 `가장자리다듬기` 를 안 타서(가장자리=False) 끝 열을 뗄 데가 없었음. None = 끔 · JS 짝 `광곽밖뗌`
GAREUM_FRAME = (0.6, 0.3, 0.3)


def _광곽밖뗌(g, cols, xp):
    채움, 몫, 안 = GAREUM_FRAME
    W = g.shape[1]
    긴 = np.flatnonzero((g < INK).mean(axis=0) > 채움)
    덩 = np.split(긴, np.flatnonzero(np.diff(긴) > 1) + 1) if len(긴) else []
    덩 = [d for d in 덩 if d[0] > W * 0.01 and d[-1] < W * 0.99]
    왼 = [d for d in 덩 if d[-1] < W * 몫]
    오 = [d for d in 덩 if d[0] > W * (1 - 몫)]
    lo = 왼[0][-1] + 안 * xp if 왼 else -1e9
    hi = 오[-1][0] - 안 * xp if 오 else 1e9
    남 = [c for c in cols if lo < (c[0] + c[1]) / 2 < hi]
    return 남 if len(남) >= 3 else cols


def _가름판_geometry(path, g, ratio, 가름, 읽기=False):
    """가름줄 판형의 쪽 기하 — 단을 가르고 **단마다 열을 따로** 찾는다(단끼리 열 자리가 어긋난다)."""
    H, W = g.shape
    xp0, cols0 = find_columns(g)
    if not cols0:
        return None
    덩 = _줄덩이(고랑곡선(g, cols0))
    자름 = []
    for p in 가름:                                     # 문헌이 정한 높이 근처의 가장 센 줄
        y = p * H
        곁 = [d for d in 덩 if abs((d[0] + d[1]) / 2 - y) <= 2 * xp0]
        if 곁:
            d = max(곁, key=lambda d: d[2]); 자름.append((d[0], d[1]))
        elif GAREUM_MISS_CUT or not 읽기:
            자름.append((int(y) - 4, int(y) + 4))
    자름 += [(s, e) for s, e, m in 덩 if m >= 0.9]      # 광곽·제호 상자처럼 꽉 찬 줄
    자름.sort()
    구간, 끝 = [], 0
    for s, e in 자름:
        if s > 끝:
            구간.append((끝, s))
        끝 = max(끝, e)
    구간.append((끝, H))
    키 = max(b - a for a, b in 구간)
    구간 = [(a, b) for a, b in 구간 if b - a >= max(6 * xp0, 0.4 * 키)]   # 제호·날짜 줄 버림

    단들 = []
    for a, b in 구간:
        xp, cols = find_columns(g[a:b])
        if cols and xp and 읽기 and GAREUM_FRAME:
            cols = _광곽밖뗌(g[a:b], cols, xp)
        if cols and xp:
            단들.append((a, b, xp, cols))
    if not 단들:
        return None
    xpitch = float(np.median([d[2] for d in 단들]))
    pitch = xpitch * ratio
    half = xpitch * 0.45
    cols_all, spans_all, sm_all = [], [], []
    for a, b, _, cols in 단들:
        prof = ink_profile(g, cols)
        sp = spans_between(prof, cols, a + 2, b - 2, pitch)
        if sp is None:
            continue
        cols_all += cols; spans_all += sp
        sm_all += [smooth(p, max(2.0, pitch / 9)) for p in prof]
    if not cols_all:
        return None
    est = [0 if s is None else max(1, int(round((s[1] - s[0]) / pitch))) for s in spans_all]
    crop_cols = [(max(0, int((a + b) / 2 - half)), min(W, int((a + b) / 2 + half)))
                 for a, b in cols_all]
    return dict(cols=cols_all, crop_cols=crop_cols, spans=spans_all, sm=sm_all, pitch=pitch,
                xpitch=xpitch, est=est, 단=len(단들), 가장자리=False, 본열수=len(cols0),
                image=_쪽그림(path)["그림"])


# ── 자를 자리 후보 ───────────────────────────────────────────────────
# ── 분주(열 안의 두 줄) 후보 (`분주후보`) ─────────────────────────────────
# 열 가운데는 비고 좌우 양쪽에 잉크가 있는 가로 띠가 이어진 구간. 판정은 느슨하게 — 받을지는 `align.분주읽기` 가 모델 확신으로 정함.
BUNJU_BAND = 0.25    # 가로 띠 높이(세로 자간의 몫)
BUNJU_WIDE = 1.25    # 열 가운데에서 좌우로 글자 폭의 이 배까지 봄(분주 글자는 열 밖으로 삐져나옴)
BUNJU_MID = 0.3      # 두 줄 사이 빈틈을 열 가운데에서 글자 폭의 ± 이 몫 안에서 찾음
BUNJU_GAP = 3        # 그 빈틈은 적어도 이 px
BUNJU_SIDE = 0.3     # 좌우 잉크가 각각 글자 폭의 이 몫은 넘어야
BUNJU_MIN = 0.6      # 구간이 세로 자간의 이 배는 돼야


def _가름자리(occ, m0, m1, cx):
    """occ 의 [m0, m1) 안 빈 자리 중 cx 에 가장 가까운 빈틈(BUNJU_GAP 넘는)의 가운데 — 없으면 None."""
    best, x = None, m0
    while x < m1:
        if occ[x]:
            x += 1; continue
        e = x
        while e < m1 and not occ[e]:
            e += 1
        if e - x >= BUNJU_GAP:
            c = (x + e) / 2
            if best is None or abs(c - cx) < abs(best - cx):
                best = c
        x = e
    return best


def 분주후보(g, cols, i, sp, pitch):
    """열 i 의 글자 구간 sp 에서 분주처럼 보이는 [(y0, y1, 왼끝, 가름 x, 오른끝)] — `cols` 는 열 잉크 덩어리(글자 폭)."""
    c0, c1 = cols[i]
    w = c1 - c0
    if w < 8 or not sp:
        return []
    cx = (c0 + c1) / 2
    lo, hi = cx - w * BUNJU_WIDE, cx + w * BUNJU_WIDE
    for j in (i - 1, i + 1):                         # 이웃 열과의 가운데를 넘지 않게
        if 0 <= j < len(cols):
            n = (cols[j][0] + cols[j][1]) / 2
            if abs(n - cx) < 1:
                continue
            if n > cx: hi = min(hi, (cx + n) / 2)
            else: lo = max(lo, (cx + n) / 2)
    lo, hi = int(max(0, lo)), int(min(g.shape[1], hi))
    y0, y1 = sp
    blk = g[y0:y1, lo:hi] < INK
    c = cx - lo
    m0, m1 = int(max(1, c - w * BUNJU_MID)), int(min(blk.shape[1] - 1, c + w * BUNJU_MID))
    if m1 - m0 < BUNJU_GAP:
        return []
    h = max(2, int(pitch * BUNJU_BAND))
    상태, 가름 = [], []
    시작 = np.arange(0, blk.shape[0], h)
    띠들 = np.logical_or.reduceat(blk, 시작, axis=0) if len(시작) and blk.shape[1] else blk[:0]   # 띠마다 any(axis=0)
    빈띠 = ~띠들.any(axis=1) if len(띠들) else np.ones(len(시작), bool)
    for k in range(len(시작)):
        if 빈띠[k]:
            상태.append(0); 가름.append(None); continue
        occ = 띠들[k]
        x = _가름자리(occ, m0, m1, c)
        if x is None:
            상태.append(-1); 가름.append(None); continue
        왼 = np.flatnonzero(occ[:int(x)]); 오 = np.flatnonzero(occ[int(x) + 1:])
        wl = (x - 왼[0]) if len(왼) else 0
        wr = (오[-1] + 1) if len(오) else 0
        ok = wl >= w * BUNJU_SIDE and wr >= w * BUNJU_SIDE
        # 가운데가 비고 한쪽 줄에만 글자가 있는 띠(두 줄 길이가 다름)는 끊지 않음
        상태.append(1 if ok else 0); 가름.append(x if ok else None)
    out, k = [], 0
    while k < len(상태):
        if 상태[k] != 1:
            k += 1; continue
        e, n1 = k, 0
        while e < len(상태) and 상태[e] != -1:
            n1 += 상태[e] == 1; e += 1
        while e > k and 상태[e - 1] == 0:
            e -= 1
        if n1 >= 2 and (e - k) * h >= pitch * BUNJU_MIN:
            xs = [v for v in 가름[k:e] if v is not None]
            out.append((y0 + k * h, y0 + min(e * h, blk.shape[0]), lo, int(round(lo + float(np.median(xs)))), hi))
        k = max(e, k + 1)
    return out


def smooth(a, s):
    k = np.exp(-0.5 * (np.arange(-3*s, 3*s+1) / s) ** 2); k /= k.sum()
    if len(k) <= len(a):
        return np.convolve(a, k, 'same')
    if not len(a):
        return np.zeros(0)
    o = (len(k) - 1) // 2                 # 커널이 더 길면 'same' 이 커널 길이를 냄 — `읽기.js` `고르기` 처럼 a 의 길이로
    return np.convolve(a, k, 'full')[o:o + len(a)]


def cut_points(sp, y0, y1, pitch):
    """글자 사이 골짜기(잉크가 적은 자리)를 자를 자리 후보로 삼는다."""
    a, b = y0 + 1, min(y1 - 1, len(sp) - 1)
    if isinstance(sp, np.ndarray) and b > a:
        ys = np.arange(a, b)
        v = sp[ys]
        c = ys[(v <= sp[ys - 1]) & (v < sp[ys + 1])].tolist()
    else:
        c = [y for y in range(a, b) if sp[y] <= sp[y-1] and sp[y] < sp[y+1]]
    if len(c) < 4:
        c = list(range(y0 + int(pitch*0.5), y1 - int(pitch*0.5), max(4, int(pitch/6))))
    return c


def split_column(sp, y0, y1, n, cands, lam=1.2):
    """
    한 열을 정확히 n 칸으로 가른다.
    비용 = 자른 자리의 잉크량 + lam × (칸 높이가 고르지 못한 정도)
    반환: (자른 y 좌표 n+1 개, 비용). 못 하면 (None, 큰 값)
    """
    INF = 1e9
    if n <= 0: return None, INF
    span = y1 - y0
    pitch = span / n
    if n == 1: return [y0, y1], 0.0
    pts = [y0] + [c for c in cands if y0 < c < y1] + [y1]
    m = len(pts)
    if m < n + 1: return None, INF
    mx = max(1.0, sp[y0:min(y1, len(sp))].max())
    lo, hi = pitch * 0.45, pitch * 2.0
    열쇠 = None
    if (type(pitch) is float and type(lam) in (float, int) and isinstance(sp, np.ndarray)
            and sp.dtype == np.float64 and all(type(p) is int for p in pts)):
        # 같은 띠 · 후보 · 칸수는 한 번만 셈함(전사대조가 같은 열을 기하마다 다시 가름)
        h = hashlib.blake2b(np.array([m] + pts, dtype=np.int64).tobytes(), digest_size=16)
        h.update(sp[y0:y1 + 1].tobytes())
        열쇠 = (h.digest(), n, lam)
        본 = _가름기억.get(열쇠)
        if 본 is not None:
            return (list(본[0]) if 본[0] is not None else None), 본[1]
        dp, prev = _split_dp(sp, n, lam, pts, pitch, lo, hi, mx, INF)
    else:
        dp, prev = _split_dp_loop(sp, n, lam, pts, pitch, lo, hi, mx, INF)
    if dp[n][m-1] >= INF:
        답 = (None, INF)
    else:
        out, c, j = [], n, m - 1
        while c > 0:
            out.append(pts[j]); j = prev[c][j]; c -= 1
        out.append(pts[0])
        답 = (sorted(out), float(dp[n][m-1]))
    if 열쇠 is not None:
        if len(_가름기억) >= _가름기억수:
            _가름기억.clear()
        _가름기억[열쇠] = (tuple(답[0]) if 답[0] is not None else None, 답[1])
    return 답


_가름기억, _가름기억수 = {}, 4000     # `split_column` 의 (띠 · 후보 · 칸수) → (자른 자리, 비용)


def _split_dp(sp, n, lam, pts, pitch, lo, hi, mx, INF):
    """`_split_dp_loop` 와 같은 값(비트까지)을 행렬로. 행 = j, 칸 = i 를 j-1 부터 거꾸로.
    ⚠ 칸 높이 벌점은 원래 식(파이썬 `**`)으로 높이마다 한 번 — numpy 제곱은 비트가 다를 수 있음."""
    m = len(pts)
    P = np.array(pts, dtype=np.int64)
    j = np.arange(1, m)
    imin = np.searchsorted(P, P[1:] - hi, "left") - 1           # 한 칸 넉넉히 — 참 경계는 아래 정수 비교가 정함
    W = int(max(1, (j - np.maximum(imin, 0)).max()))
    I = j[:, None] - 1 - np.arange(W)[None, :]
    Ic = np.maximum(I, 0)
    H = P[1:, None] - P[Ic]
    ok = (I >= 0) & (H >= lo) & (H <= hi)
    hs = np.unique(H[ok])
    PEN = np.full(H.shape, np.inf)
    if len(hs):
        pen = np.array([((h - pitch) / pitch) ** 2 * lam for h in hs.tolist()], dtype=np.float64)
        PEN[ok] = pen[np.searchsorted(hs, H[ok])]
    A = (sp[np.minimum(P[1:], len(sp) - 1)] / mx)[:, None]
    rows = np.arange(m - 1)
    B = np.empty((n + 1, m - 1)); K = np.empty((n + 1, m - 1), dtype=np.intp)
    D = np.full(m, np.inf); D[0] = 0.0                           # dp[c-1] — 못 가는 자리는 inf
    for c in range(1, n + 1):
        cost = D[Ic]
        cost += PEN
        if c < n:
            cost += A
        k = cost.argmin(1)                                       # 같은 값이면 앞 칸(큰 i) — `cost < best` 와 같음
        K[c] = k
        D[1:] = B[c] = cost[rows, k]
        D[0] = np.inf
    dp = np.full((n + 1, m), INF)
    prev = np.full((n + 1, m), -1, dtype=int)
    dp[0][0] = 0.0
    good = B[1:] < np.inf
    dp[1:, 1:][good] = B[1:][good]
    prev[1:, 1:][good] = Ic[np.broadcast_to(rows, (n, m - 1)), K[1:]][good]
    return dp, prev


def _split_dp_loop(sp, n, lam, pts, pitch, lo, hi, mx, INF):
    m = len(pts)
    dp = np.full((n + 1, m), INF)
    prev = np.full((n + 1, m), -1, dtype=int)
    dp[0][0] = 0.0
    for c in range(1, n + 1):
        for j in range(1, m):
            yj = pts[j]
            best, bi = INF, -1
            for i in range(j - 1, -1, -1):
                h = yj - pts[i]
                if h < lo: continue
                if h > hi: break
                if dp[c-1][i] >= INF: continue
                cost = dp[c-1][i] + ((h - pitch) / pitch) ** 2 * lam
                if c < n: cost += sp[min(yj, len(sp) - 1)] / mx
                if cost < best: best, bi = cost, i
            dp[c][j], prev[c][j] = best, bi
    return dp, prev


# ── 그림만으로 세로 자간 재기 ────────────────────────────────────────
def _fold_contrast(prof, y0, y1, period):
    """
    글자가 period 간격으로 늘어서 있다면, 그 간격으로 접었을 때
    '글자 자리'와 '글자 사이'가 또렷하게 갈린다. 그 또렷함을 점수로 준다.
    """
    P = int(round(period))
    if P < 8:
        return -1.0
    seg = np.asarray(prof[y0:y1], dtype=float)
    k = len(seg) // P
    if k < 4:
        return -1.0
    # 자리마다 k 개씩 차례로 더한 평균 · 표준편차 ÷ 평균(`np.bincount` · `std` · `mean` 과 같은 값)
    curve = np.add.reduce(seg[:k * P].reshape(k, P), axis=0) / k
    평균 = np.add.reduce(curve) / P
    d = curve - 평균
    return float(np.sqrt(np.add.reduce(d * d) / P) / max(1e-6, 평균))


# 참 간격의 두 배로 접어도 또렷해서 두 배를 집을 수 있다 — 열마다 고른 t 의 절반으로 접은 점수가
# 최고 점수의 이 몫 이상이면 t/2 (절반이 lo 안일 때만). None = 끔
RATIO_HALF = 0.9
# 열에서 고른 주기가 글자 폭(`글자폭몫` × 상자 폭)의 RATIO_FIT_OVER 배를 넘으면 그 열만 글자 폭의 RATIO_FIT 배 안에서 다시 찾음
#   — 행간이 넓은 책에서 두세 글자 주기를 고르는 것. 그때는 `RATIO_HALF` 를 안 봄. None = 끔
RATIO_FIT = (1.0, 1.7)
RATIO_FIT_OVER = 2.0


RATIO_HI = 1.45   # `page_ratio` 가 훑는 자간비의 위쪽 끝
RATIO_RECHECK = (1.15, 1.1)   # **문헌 중앙값**이 앞 값을 넘으면(둘 · 세 글자 주기) 뒤 값을 위쪽 끝으로 다시 잼. None = 끔


def page_ratio(path, lo=0.55, hi=None, steps=120, 단=1):
    """
    이 쪽의 '세로 자간 ÷ 가로 자간'을 **그림만 보고** 잰다. 전사문이 필요 없다.
    열마다 여러 간격으로 접어 보고 가장 또렷한 것을 고른 뒤, 열들의 중앙값을 쓴다.

    단=2 일 때는 단을 나눈 뒤에 잰다.
    """
    if hi is None:
        hi = RATIO_HI
    g = _쪽배열(path)
    xpitch, cols = find_columns(g)
    if not cols or not xpitch:
        return None
    geo = page_geometry(path, YX_RATIO, 단)
    if geo is None:
        return None
    spans, prof, cols = geo["spans"], None, geo["cols"]
    prof = [np.asarray(p) for p in ink_profile(g, cols)]
    q = geo.get("글자폭몫")
    gw = 0.9 * q * geo["xpitch"] / xpitch if RATIO_FIT and q is not None else None   # 글자 폭 ÷ 열 간격
    out = []
    for i, sp in enumerate(spans):
        if not sp:
            continue
        y0, y1 = sp
        if y1 - y0 < xpitch * 6:          # 너무 짧은 열은 주기를 잴 수 없다
            continue
        p = smooth(prof[i], max(2.0, xpitch / 12))
        best = (-1.0, None)
        for t in np.linspace(lo, hi, steps):
            sc = _fold_contrast(p, y0, y1, xpitch * t)
            if sc > best[0]:
                best = (sc, t)
        if gw and best[1] and best[1] > gw * RATIO_FIT_OVER:
            best = (-1.0, None)               # 글자 폭에 견줘 있을 수 없는 주기 — 글자 폭 범위 안에서 다시
            for t in np.linspace(gw * RATIO_FIT[0], gw * RATIO_FIT[1], steps):
                sc = _fold_contrast(p, y0, y1, xpitch * t)
                if sc > best[0]:
                    best = (sc, t)
        elif best[1] and RATIO_HALF and best[1] / 2 >= lo \
                and _fold_contrast(p, y0, y1, xpitch * best[1] / 2) >= RATIO_HALF * best[0]:
            best = (best[0], best[1] / 2)     # 두 배 착각 — 절반 간격도 거의 그만큼 또렷함
        if best[1]:
            out.append(best[1])
    return float(np.median(out)) if len(out) >= 3 else None


def estimate_ratio(paths, 단=1):
    """여러 쪽에서 재서 중앙값. 못 재면 None. 중앙값이 `RATIO_RECHECK[0]` 을 넘으면 위쪽 끝을 `RATIO_RECHECK[1]` 로 낮춰 다시 잰다."""
    def 재기(hi):
        vals = []
        for p in paths:
            try:
                v = page_ratio(p, hi=hi, 단=단)
            except Exception:
                v = None
            if v:
                vals.append(v)
        return float(np.median(vals)) if vals else None
    r = 재기(None)
    if r is not None and RATIO_RECHECK and r > RATIO_RECHECK[0]:
        r2 = 재기(RATIO_RECHECK[1])
        if r2 is not None:
            r = r2
    return r


# ── 쪽 하나의 기하 정보 ──────────────────────────────────────────────
CROP_FIT = 0.62      # 글자 폭 ÷ 상자 폭(열마다 세로로 모은 잉크가 최대의 10% 넘는 범위, 열 중앙값)이 이보다 작고 — 0 = 끔
CROP_FIT_RATIO = 0.70  #   자간비도 이보다 작은 쪽만 상자를 맞춤
CROP_FIT_TO = 0.78   #   그때 글자가 상자 폭의 이만큼이 되게 좁힘 · 칸 높이도 같은 크기로(`align._맞춤상자`)


def _글자폭몫(g, crop_cols, spans):
    """열마다 상자 폭에서 글자가 차지하는 몫의 중앙값 — 못 재면 None."""
    v = []
    for (x0, x1), sp in zip(crop_cols, spans):
        if not sp or x1 - x0 < 4 or sp[1] - sp[0] < 4:
            continue
        col = (g[sp[0]:sp[1], x0:x1] < INK).sum(axis=0).astype(float)
        if col.max() <= 0:
            continue
        on = np.where(col >= 0.1 * col.max())[0]
        v.append((on[-1] - on[0] + 1) / (x1 - x0))
    return float(np.median(v)) if len(v) >= 3 else None


def _빈띠(g, x0, x1, lo, hi, 최소):
    """본문 폭 전체에 잉크가 거의 없는 연속 행. 좁은 글자 사이 빈틈은 제외한다."""
    quiet = (g[:, x0:x1] < INK).mean(axis=1) < 0.003
    out, start = [], None
    for y in range(lo, hi + 1):
        if y < hi and quiet[y]:
            if start is None:
                start = y
        elif start is not None:
            if y - start >= 최소:
                out.append((start, y))
            start = None
    return out


def 빈단경계(g):
    """가름선 없는 두 단. 양쪽에 넓고 긴 본문이 있는 큰 빈 띠만 인정한다."""
    h, w = g.shape
    xp, cols = find_columns(g)
    if not xp or len(cols) < 12:
        return None
    gaps = _빈띠(g, min(a for a, b in cols), max(b for a, b in cols),
                 int(h * 0.25), int(h * 0.75), xp * 0.7)
    if not gaps or 고랑곡선(g, cols, 채움=0.6)[int(h*0.25):int(h*0.75)].max(initial=0) >= 0.4:
        return None                     # 가름선과 빈 띠가 함께 있는 복잡한 판형은 기존 경로에 맡긴다
    found = []
    for a, b in gaps:
        panels = []
        for lo, hi in ((0, a), (b, h)):
            xx, cs = find_columns(g[lo:hi])
            if not xx or len(cs) < 12:
                break
            long = 0
            for l, r in cs:
                hit = np.flatnonzero((g[lo:hi, l:r] < INK).sum(axis=1) > max(2, (r-l)*0.1))
                if len(hit) and hit[-1] - hit[0] >= xx * 8:
                    long += 1
            if long < len(cs) * 0.65 or max(v for u, v in cs) - min(u for u, v in cs) < w * 0.65:
                break
            panels.append((lo, hi, xx, cs))
        if len(panels) == 2:
            found.append((a, b, panels))
    # 큰 빈 띠가 여럿인 복잡한 판형은 자동으로 두 단으로 나누지 않는다.
    return found[0] if len(found) == 1 else None


빈단제목 = True      # 제목 열이 두 단을 가로지르는 선 없는 두 단(`제목단경계`) — JS `빈단제목` 짝


def 제목단경계(g):
    """
    선 없는 두 단인데 오른쪽 1~3열(제목)이 두 단을 가로지르는 판. `빈단경계` 가 못 잡을 때만.
    → (a, b, panels, 제목열, 지운그림) — 지운그림은 제목 자리를 흰색으로 지운 것(단은 이것으로 찾음). 못 찾으면 None.
    """
    h, w = g.shape
    xp, cols = find_columns(g)
    if not xp or len(cols) < 6:
        return None
    cols = sorted(cols)
    n = len(cols)
    ink = g < INK
    occ = np.array([ink[:, l:r].sum(axis=1) > max(2, (r - l) * 0.1) for l, r in cols])
    cw = float(np.median([r - l for l, r in cols]))          # 글자 폭(열 잉크 폭) — 단 사이 띠는 이것으로 잼
    lo, hi = int(h * 0.25), int(h * 0.75)
    후보 = []
    for 왼, k in sorted(((i, j) for i in range(3) for j in range(4)), key=sum):
        if n - 왼 - k < 4:
            continue
        quiet = ~occ[왼:n - k].any(axis=0)       # 가장자리(왼쪽 광곽 ≤2 · 오른쪽 제목 ≤3)를 뺀 열이 모두 빈 행
        runs, s = [], None
        for y in range(lo, hi + 1):
            if y < hi and quiet[y]:
                s = y if s is None else s
            elif s is not None:
                if runs and s - runs[-1][1] <= max(4, cw * 0.15):
                    runs[-1] = (runs[-1][0], y)      # 티끌로 끊긴 띠는 이음
                else:
                    runs.append((s, y))
                s = None
        for a, b in runs:
            if b - a < cw * 1.2:
                continue
            if not occ[list(range(왼)) + list(range(n - k, n)), a:b].any(axis=1).all():
                continue                    # 뺀 가장자리 열은 정말 띠를 가로질러야 함
            후보.append((a, b, 왼, k))
        if 후보:
            break
    for a, b, 왼, k in sorted(후보, key=lambda t: t[0] - t[1]):
        xr = cols[n - k][0] - int(xp * 0.2) if k else w
        xl = cols[왼 - 1][1] + int(xp * 0.2) if 왼 else 0
        g2 = g.copy()
        g2[:, max(0, xr):] = 255
        g2[:, :xl] = 255
        bx0, bx1 = cols[왼][0], cols[n - k - 1][1]
        panels = []
        for plo, phi in ((0, a), (b, h)):
            xx, cs = find_columns(g2[plo:phi])
            cs = [c for c in (cs or []) if c[1] > bx0 - xp and c[0] < bx1 + xp]
            if not xx or len(cs) < 3:
                break
            long = 0
            for l, r in cs:
                hit = np.flatnonzero((g2[plo:phi, l:r] < INK).sum(axis=1) > max(2, (r - l) * 0.1))
                long += len(hit) > 0 and hit[-1] - hit[0] >= xx * 2.5
            if long < len(cs) * 0.5 or max(v for u, v in cs) - min(u for u, v in cs) < (bx1 - bx0) * 0.5:
                break
            panels.append((plo, phi, xx, sorted(cs, reverse=True)))   # 열은 오른쪽부터(`find_columns` 와 같게)
        if len(panels) == 2:
            return a, b, panels, [c for c in cols[len(cols) - k:]], g2
    return None


def 열마다단경계(g):
    """
    `제목단경계` 와 같되 단 경계가 절마다 엇갈리는 판 — 열마다 가운데의 가장 큰 빈틈으로 위아래를 가른다.
    빈틈들은 한 가로 띠에서 겹쳐야 함(엇갈려 겹치지 않는 판은 안 가름). → (a, b, panels, 제목열, g) · panels 는 단마다 제 그림.
    """
    h, w = g.shape
    xp, cols = find_columns(g)
    if not xp or len(cols) < 6:
        return None
    cols = sorted(cols)
    n = len(cols)
    ink = g < INK
    occ = np.array([ink[:, l:r].sum(axis=1) > max(2, (r - l) * 0.1) for l, r in cols])
    cw = float(np.median([r - l for l, r in cols]))
    occ[:, ink[:, cols[0][0]:cols[-1][1]].mean(axis=1) > 0.5] = False     # 광곽 가로줄은 빈 것으로
    lo, hi = int(h * 0.25), int(h * 0.75)
    틈 = []
    for o in occ:
        ys = np.flatnonzero(o)
        d = np.diff(ys)
        된 = [j for j in range(len(d)) if d[j] - 1 >= cw * 1.2 and lo <= (ys[j] + ys[j + 1]) / 2 <= hi
             and ys[-1] - ys[j + 1] >= cw * 1.5 and ys[j] - ys[0] >= cw * 1.5]     # 위아래 모두 글자 줄(광곽 · 꼬리 아님)
        j = max(된, key=lambda j: d[j]) if 된 else -1
        틈.append((int(ys[j]) + 1, int(ys[j + 1])) if j >= 0 else None)
    있 = [t for t in 틈 if t]
    if len(있) < 4:
        return None
    덮 = np.zeros(h, np.int32)                # 행마다 그 행을 덮는 빈틈 수 — 가장 많이 겹친 띠가 단 경계
    for t in 있:
        덮[t[0]:t[1]] += 1
    된 = np.flatnonzero(덮 >= max(4, int(np.ceil(len(있) * 0.6))))
    if not len(된):
        return None                         # 빈틈이 한 띠에서 겹치지 않음
    끊 = np.flatnonzero(np.diff(된) > 1)
    조각 = np.split(된, 끊 + 1)
    띠 = max(조각, key=len)
    a, b = int(띠[0]), int(띠[-1]) + 1
    틈 = [t if t and min(t[1], b) - max(t[0], a) >= cw else None for t in 틈]   # 띠와 글자 하나만큼도 안 겹치는 빈틈은 버림
    m = int(min(cw * 0.8, (b - a) / 3))
    안 = slice(a + m, b - m)                 # 띠 가장자리의 절 번호 · 티끌은 봐줌
    왼 = 0
    while 왼 < 2 and 틈[왼] is None and occ[왼, 안].any():
        왼 += 1
    k = 0
    while k < 3 and 틈[n - 1 - k] is None and occ[n - 1 - k, 안].any():
        k += 1
    가운데 = range(왼, n - k)
    if len(가운데) < 4 or sum(틈[i] is not None for i in 가운데) < len(가운데) * 0.6:
        return None
    for i in 가운데:
        if 틈[i] is None and occ[i, 안].sum() > cw * 0.8:    # 띠 안의 작은 절 번호 하나는 봐줌(지워짐)
            return None                     # 가장자리 아닌 열이 띠를 가로지름
    xr = cols[n - k][0] - int(xp * 0.2) if k else w
    xl = cols[왼 - 1][1] + int(xp * 0.2) if 왼 else 0
    위, 아래 = g.copy(), g.copy()
    for 그림 in (위, 아래):
        그림[:, max(0, xr):] = 255
        그림[:, :xl] = 255
    for i in 가운데:                        # 열 사이 가운데까지가 그 열의 몫
        l = (cols[i - 1][1] + cols[i][0]) // 2 if i > 왼 else xl
        r = (cols[i][1] + cols[i + 1][0]) // 2 if i < n - k - 1 else xr
        ca, cb = 틈[i] if 틈[i] else (a, b)
        위[ca:, l:r] = 255
        아래[:cb, l:r] = 255
    panels = []
    for 그림 in (위, 아래):
        cs = [cols[i] for i in 가운데 if occ[i] .any() and (그림[:, cols[i][0]:cols[i][1]] < INK).any()]
        if len(cs) < 3:
            return None
        panels.append((0, h, xp, sorted(cs, reverse=True), 그림))
    return a, b, panels, cols[n - k:] if k else [], g


def _빈단아님(path, g):
    """이 쪽 · 이 잉크 그림이 '두 단 아님' 으로 판정된 적이 있는지 적어 두는 (쪽 항목, 열쇠) — 자간과 무관한 판정이라 배율마다 다시 안 잼.
    열쇠에 그림 내용 · 이 모듈의 설정값을 넣음(실험이 상수를 바꿔도 옛 판정을 안 씀)."""
    설정 = tuple((k, v) for k, v in list(globals().items()) if isinstance(v, (bool, int, float, str, tuple, type(None))))
    return _쪽그림(path), ("두단아님", g.shape, hashlib.blake2b(np.ascontiguousarray(g), digest_size=16).digest(), repr(설정))


def _빈단기하(path, g, ratio):
    항목, 열쇠 = _빈단아님(path, g)
    if 열쇠 in 항목:
        return None
    split = 빈단경계(g)
    제목 = []
    if split is None and 빈단제목:
        t = 제목단경계(g) or 열마다단경계(g)
        if t is None:
            항목[열쇠] = True
            return None
        a, b, panels, 제목, g0 = t[0], t[1], t[2], t[3], g
        g = t[4]
    elif split is None:
        항목[열쇠] = True
        return None
    else:
        a, b, panels = split
    cols, crop_cols, spans, sm, est, pitches, ratios, counts = [], [], [], [], [], [], [], []
    g단 = g
    for 판 in panels:
        lo, hi, xp, cs = 판[:4]
        g = 판[4] if len(판) > 4 else g단        # 열마다 두 단(`열마다단경계`)은 단마다 제 그림
        x0, x1 = min(l for l, r in cs), max(r for l, r in cs)
        # 넓고 진한 장식 바로 아래의 여백만 머리 경계로 쓴다. 작은 제목은 남긴다.
        ink = (g[lo:hi, x0:x1] < INK).mean(axis=1)
        top = lo
        for s, e in _빈띠(g[lo:hi], x0, x1, int((hi-lo)*0.1), int((hi-lo)*0.3), xp*0.5):
            if float(ink[max(0, s-int(xp)):s].max(initial=0)) > 0.35:
                top = lo + e
        prof = ink_profile(g, cs)
        rough = spans_between(prof, cs, top, hi, xp * YX_RATIO)
        if rough is None:
            return None
        crops = [(max(0, int((l+r)/2-xp*0.45)), min(g.shape[1], int((l+r)/2+xp*0.45))) for l, r in cs]
        q = _글자폭몫(g, crops, rough)
        gw = 0.9 * q if RATIO_FIT and q is not None else None
        values = []
        for p, sp in zip(prof, rough):
            if sp is None or sp[1] - sp[0] < xp * 6:
                continue
            p = smooth(p, max(2.0, xp / 12))
            best, bt = -1.0, None
            for t in np.linspace(0.55, 1.45, 120):
                score = _fold_contrast(p, sp[0], sp[1], xp*t)
                if score > best:
                    best, bt = score, float(t)
            if gw and bt and bt > gw * RATIO_FIT_OVER:
                best, bt = -1.0, None
                for t in np.linspace(gw*RATIO_FIT[0], gw*RATIO_FIT[1], 120):
                    score = _fold_contrast(p, sp[0], sp[1], xp*t)
                    if score > best:
                        best, bt = score, float(t)
            elif bt and RATIO_HALF and bt/2 >= 0.55 and _fold_contrast(p, sp[0], sp[1], xp*bt/2) >= RATIO_HALF*best:
                bt /= 2
            if bt:
                values.append(bt)
        r = float(np.median(values)) if len(values) >= 3 else ratio
        pitch = xp * r
        sp = spans_between(prof, cs, top, hi, pitch, 이어=True, 첫글자=True)
        if sp is None:
            return None
        cols.extend(cs); spans.extend(sp)
        crop_cols.extend(crops)
        sm.extend(smooth(p, max(2.0, pitch/9)) for p in prof)
        est.extend(0 if s is None else max(1, int(round((s[1]-s[0])/pitch))) for s in sp)
        pitches.append(pitch); ratios.append(r); counts.append(len(cs))
    if 제목:                                       # 제목 열은 두 단보다 먼저(오른쪽) — 쪽 위아래를 통째로
        tp = float(np.median(pitches))
        prof = ink_profile(g0, 제목)
        sp = spans_between(prof, 제목, 0, g0.shape[0], tp, 이어=True, 첫글자=True)
        if sp is not None:
            제목 = 제목[::-1]; sp = sp[::-1]; prof = prof[::-1]
            cols = 제목 + cols; spans = list(sp) + spans
            crop_cols = [(max(0, int((l + r) / 2 - xp * 0.45)), min(g.shape[1], int((l + r) / 2 + xp * 0.45))) for l, r in 제목] + crop_cols
            sm = [smooth(p, max(2.0, tp / 9)) for p in prof] + sm
            est = [0 if s is None else max(1, int(round((s[1] - s[0]) / tp))) for s in sp] + est
    return dict(cols=cols, crop_cols=crop_cols, spans=spans, sm=sm, est=est,
                pitch=float(np.median(pitches)), xpitch=float(np.median([p[2] for p in panels])),
                단=2, 가장자리=False, 본열수=int(np.median(counts)), 빈단=[a, b],
                단별자간비=ratios, 단별열수=counts, image=_쪽그림(path)["그림"])


# 읽을 때 — 쪽 자간 대안 (로그 문턱, 배율, 이득): 확신 로그 평균이 문턱 밑인 쪽은 자간 × 배율로도 읽어 로그 평균이 이득 넘게 나으면 그것.
#   책과 세로 자간이 다른 쪽(서문 · 큰 글자 쪽). 고르기는 `align.잉크골라` · 붙이기는 `page_geometry` 의 `자간대안`. None = 끔 · JS 짝 같은 이름
PAGE_PITCH_ALT = (-0.25, 2.0, 0.15)


def page_geometry(path, ratio=YX_RATIO, 단=1, 읽기=False, 가장자리=True, 표준자간=None, 이어=None, 끝띠=None, 판심=None, 빈단=True, 조각=None, 잉크=None):
    """
    쪽 기하 — `_쪽기하` 에 잉크 문턱(`_잉크기하`)을 더한 것. 읽을 때는 `자간대안`(자간 × `PAGE_PITCH_ALT[1]` 기하를 만드는 함수)도 붙인다.
    """
    out = _잉크기하(path, ratio, 단, 읽기, 가장자리, 표준자간, 이어, 끝띠, 판심, 빈단, 조각, 잉크)
    if out is not None and 읽기 and PAGE_PITCH_ALT:
        out["자간대안"] = lambda: _잉크기하(path, ratio * PAGE_PITCH_ALT[1], 단, 읽기, 가장자리, 표준자간, 이어, 끝띠, 판심, 빈단, 조각, 잉크)
    return out


def _잉크기하(path, ratio=YX_RATIO, 단=1, 읽기=False, 가장자리=True, 표준자간=None, 이어=None, 끝띠=None, 판심=None, 빈단=True, 조각=None, 잉크=None):
    """
    잉크: (읽을 때만) 잉크 문턱. None 이면 `연한잉크문턱`. 문턱이 `INK` 보다 높으면 그만큼 어둡게 한 그림(`잉크그림`)으로
    잉크를 세고(모델에는 원래 그림) `잉크` · `잉크그림` · `기본기하`(기본 문턱으로 다시 — `align.잉크골라`)를 붙인다.
    그 그림으로 못 읽으면 기본 문턱 기하.
    """
    항목 = _쪽그림(path)
    원본 = np.array(항목["그림"])
    if 읽기 and 잉크 is None:
        열쇠 = ("연한잉크문턱", INK, str(INK_FAINT))
        if 항목.get(열쇠) is None:
            항목[열쇠] = 연한잉크문턱(원본)
        문턱 = 항목[열쇠]
    else:
        문턱 = int(잉크) if 읽기 else INK
    인자 = (ratio, 단, 읽기, 가장자리, 표준자간, 이어, 끝띠, 판심, 빈단, 조각)
    if 문턱 == INK:
        return _격자붙이기(_쪽기하(path, 원본, 원본, *인자), 표준자간)
    열쇠 = ("잉크그림", 문턱, INK)                 # 같은 쪽 · 같은 문턱이면 같은 배열(읽기 전용) — 잉크 적분을 다시 쓰게
    g = 항목.get(열쇠)
    if g is None:
        g = (원본.astype(np.int16) - (문턱 - INK)).clip(0, 255).astype(np.uint8)
        g.flags.writeable = False
        항목[열쇠] = g
    out = _쪽기하(path, g, 원본, *인자)
    if out is None:
        return _격자붙이기(_쪽기하(path, 원본, 원본, *인자), 표준자간)
    out.update(잉크=문턱, 잉크그림=g, 기본기하=lambda: _잉크기하(path, *인자, 잉크=INK))
    return _격자붙이기(out, 표준자간)


def _격자붙이기(geo, 표준자간):
    """읽는 기하(가장자리 후보가 붙은 한 단)에 격자 후보(`격자기하`)를 `geo["격자"]` 로 — 없으면 그대로."""
    if GRID and 표준자간 and geo is not None and geo.get("가장자리"):
        k = 격자기하(geo, 표준자간)
        if k is not None:
            geo["격자"] = k
    return geo


def _쪽기하(path, g, 원본, ratio=YX_RATIO, 단=1, 읽기=False, 가장자리=True, 표준자간=None, 이어=None, 끝띠=None, 판심=None, 빈단=True, 조각=None):
    """
    g: 잉크를 셀 그림 · 원본: 쪽 그림(옅은 잉크 문턱 `SPAN_FAINT` · `FRAME_CURVE` 는 이것으로).
    쪽 이미지 → 열·글자 구간·세로 자간. 못 읽으면 None.
    무거운 계산은 여기 한 번뿐이고, 뒤 단계는 이 결과를 돌려쓴다.

    ratio 는 그 문헌의 '세로 자간 ÷ 가로 자간'.

    단=2 는 위아래 두 단 판형 — 열 하나를 위·아래로 쪼개 위 단을 오른쪽부터 다 읽은 뒤 아래 단 차례로
    늘어놓는다(뒤 단계에는 열이 두 배인 쪽으로 보임). 단이 목록이면 가름줄 판형(`_가름판_geometry`).

    읽기=True 는 전사문 없이 읽을 때 — 광곽 경계를 다르게 잡는다(`page_frame`). 자를 때 켜지 말 것.
    한 단 판형이면 판심을 떼지 않고 양 끝에 후보 열도 붙인다(`_가장자리후보`, `가장자리=True` 가 섬).
    `본열수` 는 판심만 뗀 원래 열 수 — `page.쪽건강` 이 판짜임과 견줄 때 쓴다.
    가장자리=False 는 후보를 안 붙인다(`to_text` 로 잴 때 — 겹친 후보를 가릴 장치가 없음).
    이어=None 이면 `읽기` 를 따른다. 이어=True 는 자를 때 가는 글자 이어 붙이기(`_이어잡기`)만 켠다(자동 라벨용).
    판심=False 는 판심 걸러내기만 끈다(가장자리 후보 없이).
    빈단=True 는 읽기에서만 선 없는 두 단을 찾는다. 사람이 1단을 강제할 때는 False.
    조각: 열 찾기의 조각 문턱(`PITCH_NEAR`)을 이 호출만 이 값으로 — 전사대조의 '조각' 후보 기하.
    """
    이어 = bool(읽기) if 이어 is None else bool(이어)
    if isinstance(단, (list, tuple)):             # 가름줄 판형 — 위 `_가름판_geometry`
        return _가름판_geometry(path, g, ratio, 단, 읽기)
    if 읽기 and 단 == 1 and 빈단:
        split = _빈단기하(path, g, ratio)
        if split is not None:
            return split
    후보 = bool(읽기) and 단 == 1 and 가장자리
    정보 = {}
    xpitch, cols = find_columns(g, 판심떼기=(not 후보) if 판심 is None else 판심, 표준자간=표준자간 if 읽기 else None, 끝띠=끝띠, 정보=정보, 조각=조각)
    if not cols or not xpitch:
        return None
    본열수 = None
    if 후보:
        본열수 = len(_drop_margin_column(list(reversed(cols))))
        cols = _가장자리후보(cols, xpitch, g.shape[1])
    pitch = xpitch * ratio
    prof = ink_profile(g, cols)
    T, B = page_frame(g, cols, 읽기)
    if 정보.get("본문범위"):
        T, B = max(T, 정보["본문범위"][0]), min(B, 정보["본문범위"][1])
    쪽광곽 = bool(읽기) and FRAME_LOCAL and _frame_read(g, cols) is not None   # 열마다 다듬을 수 있나(`_열광곽`)
    if 후보 and EDGE_MOVE:
        cols = _줄에서비키기(g, cols, xpitch, T, B)
        prof = ink_profile(g, cols)

    # 두 단인 것은 문헌 단위로 이미 정해져 있으니 '어디인가'만 찾는다(문턱을 낮게 둔다).
    div = tier_divider(g, cols, agree=0.10) if 단 >= 2 else None
    if div:
        da, db = div
        위 = spans_between(prof, cols, T, max(T + 1, da - 6), pitch)
        아래 = spans_between(prof, cols, min(B - 1, db + 6), B, pitch)
        div = None if (위 is None or 아래 is None) else div
    끝맞춤 = None
    if div:
        spans = list(위) + list(아래)
        cols = list(cols) + list(cols)          # 같은 x 자리를 두 번 쓴다
        sm = [smooth(p, max(2.0, pitch / 9)) for p in prof]
        sm = sm + sm
    else:
        TT, BB = T, B
        if 쪽광곽:
            TT, BB = _열광곽(g, cols, T, B, xpitch, pitch)
        휜 = None
        if not 쪽광곽 and 읽기 and FRAME_CURVE:
            휜 = _휜광곽(원본, cols, T, pitch)
            TT = 휜 or T
        연한 = [(원본[:, a:b] < SPAN_FAINT).sum(axis=1) for a, b in cols] if 읽기 and SPAN_FAINT else None
        꼬리선 = (bool(읽기) or (CUT_EDGE_OPEN and (B > int(g.shape[0] * 0.95) or T < int(g.shape[0] * 0.06)))) and not 쪽광곽
        if 꼬리선:
            줄쌍 = [세로줄있나(g, (a[0] + a[1]) / 2, (b[0] + b[1]) / 2, T, B) for a, b in zip(cols[:-1], cols[1:])]
            꼬리선 = not (줄쌍 and sum(줄쌍) > len(줄쌍) * TAIL_RULED)
        넓은 = _넓은띠(g, cols, xpitch) if 꼬리선 and TAIL_LINE else None
        spans = spans_between(prof, cols, TT, BB, pitch, 이어=이어, 첫글자=bool(읽기), 꼬리선=꼬리선, 연한=연한, 넓은=넓은)
        if 휜 and spans:
            # 쪽 T 와 휜 줄 아래 사이에 글자 줄이 있던 열은 줄 바로 아래에서 시작(흐린 첫 글자를 놓치지 않게).
            for i, (x0, x1) in enumerate(cols):
                s = spans[i]
                if s and 휜[i] > T and s[0] > 휜[i] and np.any(prof[i][T:휜[i]] > (x1 - x0) * GLYPH):
                    spans[i] = (휜[i], s[1])
        sm = [smooth(p, max(2.0, pitch / 9)) for p in prof]
    if spans and 정보.get("짧은열") and not div:
        for i, c in enumerate(cols):
            if c in 정보["짧은열"]:
                hit = np.flatnonzero(prof[i][T:B] > (c[1] - c[0]) * SPAN_LOW)
                if len(hit):
                    spans[i] = (T + int(hit[0]), T + int(hit[-1]) + 1)
    if spans is None:
        return None
    if 읽기 and SPAN_ALIGN and not div:
        Ts = list(TT) if isinstance(TT, (list, tuple)) else [TT] * len(cols)
        Bs = list(BB) if isinstance(BB, (list, tuple)) else [BB] * len(cols)
        끝맞춤 = [e if e != s else None for s, e in zip(spans, _끝맞추기(spans, Ts, Bs, pitch))]
    est = [0 if s is None else max(1, int(round((s[1] - s[0]) / pitch))) for s in spans]

    # 오려낼 상자는 열보다 넓게(가로 자간 기준) — 열 밖으로 나간 모음 획이 잘리면 ㅏ·ㅓ·ㅣ 와 아래아를 못 가른다.
    half = xpitch * 0.45
    W = g.shape[1]
    crop_cols = [(max(0, int((a + b) / 2 - half)), min(W, int((a + b) / 2 + half)))
                 for a, b in cols]
    맞춤 = 글자폭 = None
    if CROP_FIT:
        # 행간이 넓은 책 — 글자가 상자 폭의 반도 안 차는 쪽만 상자를 글자 크기로 좁힌다.
        q = _글자폭몫(g, crop_cols, spans)
        글자폭 = q
        if q is not None and q < CROP_FIT and ratio < CROP_FIT_RATIO:
            half = half * q / CROP_FIT_TO
            crop_cols = [(max(0, int((a + b) / 2 - half)), min(W, int((a + b) / 2 + half)))
                         for a, b in cols]
            맞춤 = 2 * half
    out = dict(cols=cols, crop_cols=crop_cols, spans=spans, sm=sm, pitch=pitch,
               xpitch=xpitch, est=est, 단=2 if div else 1, 가장자리=후보,
               image=_쪽그림(path)["그림"])
    if 맞춤:
        out["맞춤"] = 맞춤
    if 끝맞춤 and any(끝맞춤):
        out["끝맞춤"] = 끝맞춤   # 열마다 끝을 맞춘 구간(바뀐 열만) — `align.열마다읽기` 가 확신으로 고름
    if 글자폭 is not None:
        out["글자폭몫"] = 글자폭
    if 본열수 is not None:
        out["본열수"] = 본열수
    return out
