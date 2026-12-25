# -*- coding: utf-8 -*-
"""
윗주(루비) — 본문 옆 작은 글자를 지우지 않고 읽어 본문 글자에 붙임.
출력은 평문: 윗주가 붙은 본문 글자 묶음 뒤에 윗주(`耶穌예수쓰`) · 묶음은 띄어쓰기 · 열 끝에서 끊음.
짝: `곁글지움`(윗주 지도) · `글자검출`(상자) · 설계 `제작/읽은결과/윗주_20261218/구현설계.md`.
"""
import 글자검출
import 판심
from align import PUNCT_DROP

겹몫 = 0.5          # 상자 넓이의 이 몫 넘게 윗주 지도면 윗주 상자
지도문턱 = 0.5      # 화소 윗주 확률(`곁글지움.문턱` 과 같음)
본문먼저 = True     # 평문 차례 — 본문 → 윗주 · False 면 윗주 → 본문
책최소 = 20         # 판형 살피기 쪽들의 윗주 상자 수 중앙값이 이 값 이상이면 윗주 책(윗주 책 45 ~ 137 · 아닌 책 ≤ 11)


def 표지(상자, 지도):
    """검출 상자마다 윗주인가(상자 넓이의 `겹몫` 넘게 윗주 지도) — 영역 지정 `/api/detect` 도 씀."""
    if 지도 is None or not len(상자):
        return [False] * len(상자)
    m = 지도 > 지도문턱 if 지도.dtype != bool else 지도
    H, W = m.shape
    out = []
    for b in 상자:
        x0, y0, x1, y1 = (int(v) for v in b[:4])
        c = m[max(0, y0):min(H, y1), max(0, x0):min(W, x1)]
        out.append(bool(c.size and c.mean() > 겹몫))
    return out


def 가르기(상자, 지도):
    """검출 상자 → (본문 상자, 윗주 상자). 지도: 쪽 크기 윗주 확률(`곁글지움.검출기.지도`) 또는 참거짓."""
    표 = 표지(상자, 지도)
    return [b for b, t in zip(상자, 표) if not t], [b for b, t in zip(상자, 표) if t]


def 읽기(mdl, 망, 지도, g, 윗mdl=None, 판심뺌=False):
    """검출기 길 한 쪽 → (본문 줄, 윗주 줄, 까닭) — 줄 꼴은 `글자검출.상자읽기(…, 원상자=True)`.
    본문은 `글자검출.읽기` 와 같게(본문 거르기 → 읽기 → 작은 글자 빼기) · 윗주는 작은 글자 빼기 전에 갈라 따로 읽음."""
    상자 = 글자검출.상자찾기(망, g)
    까닭, 잰 = "상자 없음", []
    if 상자:
        상자, 까닭 = 글자검출.본문거르기(g, 상자, 잰)
    본, 윗 = 가르기(상자, 지도)
    줄 = 글자검출.상자읽기(mdl, g, 본, True, *([] if 윗 else 잰)) or []
    if getattr(mdl, "작은글자뺌", True):
        줄 = 글자검출.작은글자뺌(줄)
    if 판심뺌:                         # 읽은 결과용 — 전사대조는 끔
        줄 = 판심.옆쪽빼기(판심.빼기(줄))
        if getattr(mdl, "작은글자뺌", True):
            줄 = 판심.엉터리빼기(줄)
    윗줄 = (글자검출.상자읽기(윗mdl or mdl, g, 윗, True) or []) if 윗 else []
    return 줄, 윗줄, 까닭


def 상자세기(망, 지도, g):
    """쪽 하나의 윗주 상자 수(본문 거르기 뒤 · 넓이 반 넘게 윗주 지도) — 윗주 책 판정."""
    상자 = 글자검출.상자찾기(망, g)
    if 상자:
        상자, _ = 글자검출.본문거르기(g, 상자)
    return len(가르기(상자, 지도)[1])


def 붙이기(줄, 윗줄):
    """윗주 글자마다 그 왼쪽 본문 글자(위아래 겹침 최대 · 윗주 높이의 0.2 넘게)에 붙임
    → 열마다 글자마다 [(가운데 y, 글자, 확신, 상자) …]. 줄 · 윗줄: 원상자가 든 줄(5번째)."""
    본 = [(i, j, z[4][j]) for i, z in enumerate(줄) for j in range(len(z[0]))]
    붙음 = [[[] for _ in z[0]] for z in 줄]
    for z in 윗줄:
        for c, f, b in zip(z[0], z[1], z[4]):
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            best, bs = None, 0.0
            for i, j, m in 본:
                mw = m[2] - m[0]
                if not (m[0] - 0.3 * mw <= b[0] <= m[2] + 1.2 * mw and cx > (m[0] + m[2]) / 2):
                    continue                                  # 윗주는 본문 글자 오른쪽(세로쓰기)
                겹 = min(b[3], m[3]) - max(b[1], m[1])
                if 겹 > bs:
                    best, bs = (i, j), 겹
            if best is not None and bs > 0.2 * (b[3] - b[1]):
                붙음[best[0]][best[1]].append((cy, c, float(f), tuple(int(v) for v in b[:4])))
    return 붙음


def 부호빼기(글, 확, 빈, 윗, 뺄=None):
    """`align.부호빼기` 와 같되 글자마다 윗주 목록도 걸러 냄 — 뺀 부호에 붙은 윗주는 앞 글자로(앞이 없으면 뒤 글자로)."""
    뺄 = PUNCT_DROP if 뺄 is None else 뺄
    g, h, b, w = [], [], ([] if 빈 is not None else None), []
    밀린 = []
    for k, c in enumerate(글):
        if c in 뺄:
            if b is not None and b and 빈[k]:
                b[-1] = True
            if w:
                w[-1] = w[-1] + list(윗[k])
            else:
                밀린 += list(윗[k])
            continue
        g.append(c); h.append(확[k]); w.append(밀린 + list(윗[k])); 밀린 = []
        if b is not None:
            b.append(빈[k])
    if b is not None and b:
        b[-1] = False
    return g, h, b, w


def 잇기(글, 확, 빈, 윗):
    """한 열 → (글자, 확신, 빈, 윗주표) — 윗주가 붙은 본문 글자를 띄움 없이 이어지는 만큼 묶고 묶음 뒤에 윗주 글자(위 → 아래).
    윗주표: 끼운 윗주 글자인가(잣대가 본문만 셀 때)."""
    G, F, B, T = [], [], ([] if 빈 is not None else None), []
    n, k = len(글), 0
    while k < n:
        if not 윗[k]:
            G.append(글[k]); F.append(확[k]); T.append(False)
            if B is not None:
                B.append(빈[k])
            k += 1
            continue
        j = k
        while j + 1 < n and 윗[j + 1] and not (빈 is not None and 빈[j]):
            j += 1
        본 = [(글[t], 확[t], False) for t in range(k, j + 1)]
        덧 = [(x[1], x[2], True) for t in range(k, j + 1) for x in sorted(윗[t], key=lambda x: x[0])]
        for c, f, 표 in (본 + 덧 if 본문먼저 else 덧 + 본):
            G.append(c); F.append(f); T.append(표)
            if B is not None:
                B.append(False)
        if B is not None:
            B[-1] = 빈[j]
        k = j + 1
    return G, F, B, T


def 열상자(글, 확, 상자, 윗, 뺄=None, 빈=None):
    """영역 지정 꼴 한 열 — 부호(뺄 · 기본 `PUNCT_DROP`)를 빼고 윗주를 묶음 뒤에 끼움 → (글자, 확신, 상자, 윗주표).
    빈(글자 뒤를 띄우는가)을 주면 `잇기` 처럼 띄운 곳에서 묶음을 끊고, 끼운 뒤의 빈을 다섯째로."""
    뺄 = PUNCT_DROP if 뺄 is None else 뺄
    남 = [k for k, c in enumerate(글) if c not in 뺄]
    _, _, v, w = 부호빼기(글, 확, 빈, 윗, 뺄)
    g, f, b = [글[k] for k in 남], [확[k] for k in 남], [상자[k] for k in 남]
    G, F, B, T, V = [], [], [], [], []
    n, k = len(g), 0
    while k < n:
        j = k
        while w[k] and j + 1 < n and w[j + 1] and not (v is not None and v[j]):
            j += 1
        본 = [(g[t], f[t], b[t], False) for t in range(k, j + 1)]
        덧 = [(x[1], x[2], x[3], True) for t in range(k, j + 1) for x in sorted(w[t], key=lambda x: x[0])]
        for c, ff, bb, 표 in (본 + 덧 if 본문먼저 else 덧 + 본):
            G.append(c); F.append(ff); B.append(bb); T.append(표); V.append(False)
        V[-1] = bool(v is not None and v[j])
        k = j + 1
    return (G, F, B, T) if 빈 is None else (G, F, B, T, V)


def 대조줄(mdl, 망, 지도, g):
    """전사대조 `대조.검출기` 꼴 — 윗주를 본문 묶음 뒤에 끼운 줄 [(글자들, 확신들, 상자들, 열)] (부호는 그대로) · 없으면 None."""
    줄, 윗줄, _ = 읽기(mdl, 망, 지도, g)
    if not 줄:
        return None
    붙음 = 붙이기(줄, 윗줄)
    out = []
    for i, z in enumerate(줄):
        G, F, B, _ = 열상자(z[0], z[1], z[2], 붙음[i], ())
        out.append((G, F, [tuple(int(v) for v in b[:4]) for b in B], z[3]))
    return out


def 쌍들(줄, 붙음):
    """본문 묶음 · 윗주 짝 [(본문, 윗주)] — `잇기` 와 같은 묶음(띄움 없이 · 잣대 · 재기용)."""
    out = []
    for z, w0 in zip(줄, 붙음):
        g, _, _, w = 부호빼기(z[0], z[1], None, w0)
        k, n = 0, len(g)
        while k < n:
            if not w[k]:
                k += 1
                continue
            j = k
            while j + 1 < n and w[j + 1]:
                j += 1
            out.append(("".join(g[k:j + 1]), "".join(x[1] for t in range(k, j + 1) for x in sorted(w[t], key=lambda x: x[0]))))
            k = j + 1
    return out


def 줄들만들기(줄, 붙음, 빈들=None):
    """서버 꼴 — 본문 줄 · `붙이기` 결과 · 열마다 띄움(`align.띄울자리` 또는 None)
    → (줄글월에 줄 줄들 [(글자, 확신[, 빈])], 열마다 윗주표, 윗주 묶음 수)."""
    out, 표들, 묶음 = [], [], 0
    for i, z in enumerate(줄):
        빈 = 빈들[i] if 빈들 is not None else None
        g, h, b, w = 부호빼기(z[0], z[1], 빈, 붙음[i])
        묶음 += sum(1 for t in range(len(w)) if w[t] and (t == 0 or not w[t - 1] or (b is not None and b[t - 1])))
        G, F, B, T = 잇기(g, h, b, w)
        if G:
            out.append((G, F, B) if B is not None else (G, F))
            표들.append(T)
    return out, 표들, 묶음
