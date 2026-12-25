# -*- coding: utf-8 -*-
"""
서식 감지 — 글자 옆 밑줄(홑 · 겹 · 물결)을 가려 위키 틀로 감쌈. 세로쓰기의 옆줄(오른쪽 · 왼쪽)만 봄.
판별기 `모델/공용/밑줄판별.onnx`: 글자마다 옆을 넓혀 오린 칸(`칸뜨기`) → [없음, 밑줄, 쌍밑줄, 물결밑줄].
"""
import os
import re

import numpy as np
from PIL import Image

틀들 = ("", "밑줄", "쌍밑줄", "물결밑줄")             # 번호 → 위키 틀 정식 이름
_넘겨주기 = {"U": 1, "Underline": 1, "밑줄": 1, "Du": 2, "Double underline": 2, "쌍밑줄": 2,
          "Wu": 3, "Wavy underline": 3, "물결밑줄": 3}
칸너비, 칸높이, 글폭 = 120, 128, 48     # 칸 크기(px) · 그 안의 글자 폭(글자가 칸 가운데)


def 전사서식(raw, 토막=False):
    """위키 원문 → 자리마다 서식 번호(`틀들`) uint8 배열 — 겹치면 안쪽 틀. 토막이면 (번호, 자리마다 틀 차례 번호 · 없으면 0)."""
    out, 틀 = np.zeros(len(raw) + 1, np.uint8), np.zeros(len(raw) + 1, np.int32)
    쌓, n = [], 0
    for m in re.finditer(r"\{\{|\}\}", raw):
        if m.group() == "{{":
            쌓.append(m.end())
        elif 쌓:
            a = 쌓.pop()
            이름 = re.match(r"([^{}|]*)\|", raw[a:m.start()])
            v = _넘겨주기.get(_틀이름(이름.group(1))) if 이름 else None
            if v:
                n += 1
                자리 = np.arange(a + 이름.end(), m.start())
                자리 = 자리[out[자리] == 0]
                out[자리], 틀[자리] = v, n
    return (out, 틀) if 토막 else out


def _틀이름(s):
    from wikitext import 틀이름
    return 틀이름(s)


def 칸뜨기(g, 줄상자들):
    """회색 PIL · 열마다 검출 상자들 → uint8 [글자 수, 칸높이, 칸너비]. 배율은 열의 글자 폭 가운데값 · 가로 자리는 이웃 다섯 글자의 가운데값."""
    모 = [b for 상 in 줄상자들 for b in 상]
    if not 모:
        return np.zeros((0, 칸높이, 칸너비), np.uint8)
    쪽폭 = float(np.median([b[2] - b[0] for b in 모]))
    둘 = int(쪽폭 * 6) + 8
    a = np.asarray(g.convert("L"))
    바탕 = Image.fromarray(np.pad(a, 둘, constant_values=int(np.percentile(a[::8, ::8], 90))))
    W, H = 바탕.size
    out = []
    for 상 in 줄상자들:
        if not len(상):
            continue
        폭 = float(np.clip(np.median([b[2] - b[0] for b in 상]), 쪽폭 * 0.4, 쪽폭 * 2.5))
        배 = 폭 / 글폭
        xs = [(b[0] + b[2]) / 2 for b in 상]
        for k, b in enumerate(상):
            x = float(np.median(xs[max(0, k - 2):k + 3])) + 둘 - 칸너비 * 배 / 2
            y = (b[1] + b[3]) / 2 + 둘 - 칸높이 * 배 / 2
            x, y = min(max(0.0, x), W - 칸너비 * 배 - 1), min(max(0.0, y), H - 칸높이 * 배 - 1)
            out.append(np.asarray(바탕.resize((칸너비, 칸높이), Image.BILINEAR, box=(x, y, x + 칸너비 * 배, y + 칸높이 * 배))))
    return np.stack(out)


# ── 판별 ─────────────────────────────────────────────────────────────
바꿈값 = 1.5        # 열을 따라 서식이 바뀔 때마다 무는 값(로그 확률) — 한 글자만 튀는 것을 누름
토막확신 = 0.6      # 토막(이어진 같은 서식)의 평균 확률이 이보다 낮으면 안 냄
시작문턱 = 0.5      # 같은 서식이 이어질 때 새 줄이 시작한다고 볼 확률


class 판별기:
    def __init__(self, 경로, 스레드=1):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = 스레드
        o.inter_op_num_threads = 1
        o.enable_cpu_mem_arena = False
        self.세션 = ort.InferenceSession(경로, o, providers=["CPUExecutionProvider"])

    def 확률(self, g, 줄상자들, 뭉치=128):
        """열마다 (서식 확률 [글자, 4], 새 줄 시작 확률 [글자])."""
        x = 칸뜨기(g, 줄상자들)
        if not len(x):
            return [(np.zeros((0, 4)), np.zeros(0)) for _ in 줄상자들]
        y = np.concatenate([self.세션.run(None, {"x": x[a:a + 뭉치, None].astype(np.float32) / 255})[0]
                            for a in range(0, len(x), 뭉치)]).astype(np.float64)
        e = np.exp(y[:, :4] - y[:, :4].max(1, keepdims=True))
        p, s = e / e.sum(1, keepdims=True), 1 / (1 + np.exp(-y[:, 4]))
        끊 = np.cumsum([len(b) for b in 줄상자들])[:-1]
        return list(zip(np.split(p, 끊), np.split(s, 끊)))


def 세로인가(상):
    """상자들이 세로로 늘어선 열인가 — 가로줄은 판별하지 않음."""
    return len(상) < 2 or max(b[3] for b in 상) - min(b[1] for b in 상) > max(b[2] for b in 상) - min(b[0] for b in 상)


def 토막찾기(p, s):
    """한 열의 확률 → [(첫 글자, 끝 글자 + 1, 서식 번호, 평균 확률)]."""
    n = len(p)
    if not n:
        return []
    L = np.log(np.maximum(p, 1e-6))
    점, 온 = L[0].copy(), np.zeros((n, 4), int)
    for k in range(1, n):
        표 = 점[:, None] - 바꿈값 * (1 - np.eye(4))
        온[k] = 표.argmax(0)
        점 = 표.max(0) + L[k]
    길 = [int(점.argmax())]
    for k in range(n - 1, 0, -1):
        길.append(int(온[k][길[-1]]))
    길 = 길[::-1]
    out, a = [], 0
    for k in range(1, n + 1):
        if k < n and 길[k] == 길[a] and not (길[k] and s[k] > 시작문턱):
            continue
        if 길[a]:
            확 = float(p[a:k, 길[a]].mean())
            if 확 >= 토막확신:
                out.append((a, k, 길[a], 확))
        a = k
    return out


def 감지(망, g, 줄상자들):
    """열마다 `토막찾기` 결과 — 가로줄은 빈 목록."""
    return [토막찾기(*z) if 세로인가(상) else [] for z, 상 in zip(망.확률(g, 줄상자들), 줄상자들)]


def 쪽자리(망, g, 상자):
    """검출 상자들(본문 글자) → 쪽 안 토막마다 {종류, 확신, 상자}. 열 묶기는 `글자검출.상자읽기` 와 같게(글자는 안 읽음).
    영역 지정 화면이 읽은 글자를 이 자리에 맞춤 — JS `영역읽기.서식맞춤`."""
    import 글자검출
    if not 상자:
        return []
    가로 = 글자검출.가로줄(g, 상자)
    열들 = 글자검출.차례(상자, 글자검출._글자줄뺌(상자, 가로) if 글자검출.줄거름 and 가로 else 가로)
    줄 = [[상자[i] for i in 열] for 열 in 열들 if len(열)]
    return [dict(종류=틀들[v], 확신=round(확, 3), 상자=[[round(float(t), 1) for t in b[:4]] for b in 상[a:z]])
            for 상, 토막들 in zip(줄, 감지(망, g, 줄)) for a, z, v, 확 in 토막들]


# ── 인식 결과에 틀 씌우기 ────────────────────────────────────────────
def 틀끼움(토막들, 남긴, 표=None):
    """한 열의 토막 → 내보낼 글자마다 (앞에 넣을 글, 뒤에 넣을 글).
    남긴: 내보내는 본문 글자의 원래 번호들 · 표: 내보낼 글자마다 윗주인가(윗주에서 틀을 닫고 다시 엶). JS 짝 `영역읽기.틀끼움`."""
    속 = {k: i for i, (a, b, _, _) in enumerate(토막들) for k in range(a, b)}
    본 = iter(남긴)
    값 = [None if 윗 else 속.get(next(본)) for 윗 in (표 or [False] * len(남긴))]
    앞, 뒤 = [""] * len(값), [""] * len(값)
    for k, v in enumerate(값):
        if v is None:
            continue
        if not k or 값[k - 1] != v:
            앞[k] = "{{" + 틀들[토막들[v][2]] + "|"
        if k + 1 == len(값) or 값[k + 1] != v:
            뒤[k] = "}}"
    return 앞, 뒤


# ── 전사대조 ─────────────────────────────────────────────────────────
덩이최소 = 3        # 읽은 글자와 전사가 이만큼 이어 맞은 덩이만 견줌
다름확신 = 0.8      # 후보의 확신(전사 서식이 아닐 확률의 평균)이 이 밑이면 안 냄


def _닫힘(글):
    """틀 · 링크 괄호가 짝이 맞고 줄바꿈이 없는 글인가 — 틀로 감싸도 되는 글."""
    깊 = 0
    for m in re.finditer(r"\{\{|\}\}|\[\[|\]\]", 글):
        깊 += 1 if m.group() in ("{{", "[[") else -1
        if 깊 < 0:
            return False
    return 깊 == 0 and "\n" not in 글


def _맨등호(글):
    """틀 밖에 `=` · `|` 가 있으면 인자로 감쌀 때 뜻이 바뀜."""
    while True:
        새 = re.sub(r"\{\{[^{}]*\}\}|\[\[[^\[\]]*\]\]", "", 글)
        if 새 == 글:
            return "=" in 글 or "|" in 글
        글 = 새


def _틀자리(raw):
    """밑줄 갈래 틀마다 (틀 시작, 본문 시작, 본문 끝, 틀 끝) — `전사서식(토막=True)` 의 틀 차례 번호와 같은 차례."""
    쌓, out = [], []
    for m in re.finditer(r"\{\{|\}\}", raw):
        if m.group() == "{{":
            쌓.append(m.end())
        elif 쌓:
            a = 쌓.pop()
            이름 = re.match(r"([^{}|]*)\|", raw[a:m.start()])
            if 이름 and _넘겨주기.get(_틀이름(이름.group(1))):
                out.append((a - 2, a + 이름.end(), m.start(), m.end()))
    return out


def _넓힘(raw, a, b):
    """[a, b) 가 틀 · 링크 하나에 반만 걸치면 그 틀째로 넓힘."""
    쌓, 틀 = [], []
    for m in re.finditer(r"\{\{|\}\}|\[\[|\]\]", raw):
        if m.group() in ("{{", "[["):
            쌓.append(m.start())
        elif 쌓:
            틀.append((쌓.pop(), m.end()))
    바뀜 = True
    while 바뀜:
        바뀜 = False
        for s, e in 틀:
            if s < a < e < b or a < s < b < e:
                a, b, 바뀜 = min(a, s), max(b, e), True
    return a, b


def _벗긴(raw, s, e, 옛틀):
    지움 = {i for t0, t1, t2, t3 in 옛틀 for i in (*range(t0, t1), *range(t2, t3))}
    return "".join(raw[i] for i in range(s, e) if i not in 지움)


def 고친글(raw, a, b, 옛틀, 새):
    """원문 [a, b) 에서 옛틀(`_틀자리` 들)을 벗기고 새 = [(시작, 끝, 서식)] 자리를 감싼 글 — 안전하지 않으면 None."""
    끼, 지움 = {}, set()
    for t0, t1, t2, t3 in 옛틀:
        지움.update(range(t0, t1)); 지움.update(range(t2, t3))
    for s, e, v in 새:
        속 = "".join(raw[i] for i in range(s, e) if i not in 지움)
        if not _닫힘(속) or _맨등호(속):
            return None
        끼.setdefault(s, ["", ""])[1] = "{{" + 틀들[v] + "|"
        끼.setdefault(e, ["", ""])[0] = "}}"
    out = []
    for i in range(a, b + 1):
        out += 끼.get(i, ())
        if i < b and i not in 지움:
            out.append(raw[i])
    글 = "".join(out)
    return 글 if _닫힘(글) else None


def 후보찾기(망, 글자들, raw, 그림, 줄, 원상자, 차례줄=None, 방점글자=()):
    """전사문의 밑줄 틀과 스캔의 밑줄을 견줌 → (후보들, 견준 글자 수, 못 본 까닭).
    전사 틀 · 감지한 토막이 서로 닿는 것끼리 한 덩이 — 견준 글자의 서식이 하나라도 다르면 그 덩이를 후보 하나로.
    후보 `종류`: 빠짐(스캔에만) · 덧붙음(전사에만) · 종류(다른 줄) · 범위. `스캔` = 원문 그 자리를 고친 글(안전하지 않으면 "")."""
    import difflib
    from 띄움대조 import _열쇠
    if 망 is None:
        return [], 0, "서식 판별기가 없음"
    if not 줄 or not 원상자:
        return [], 0, "글자 검출기가 없음"
    상들 = [[tuple(원상자.get(tuple(b), b))[:4] for b in z[2]] for z in 줄]
    확들 = 망.확률(그림, 상들)
    자리 = {}                                   # 모델에 준 상자 → (열, 칸)
    for i, z in enumerate(줄):
        if 세로인가(상들[i]):
            for k, b in enumerate(z[2]):
                자리[tuple(b)] = (i, k)
    찾은 = {}                                   # (열, 칸) → (서식, 토막 번호)
    for i, (p, s) in enumerate(확들):
        for t, (a, b, v, _) in enumerate(토막찾기(p, s) if 세로인가(상들[i]) else []):
            for k in range(a, b):
                찾은[i, k] = (v, (i, t))
    R = [(글, 자리.get(tuple(b))) for z in (차례줄 or 줄) for 글, b in zip(z[0], z[2])]
    T = [k for k, g in enumerate(글자들) if g[0] not in 방점글자]
    서, 틀 = 전사서식(raw, True)
    전 = [int(서[글자들[k][1]]) for k in T]
    전틀 = [int(틀[글자들[k][1]]) for k in T]
    짝 = [None] * len(T)
    sm = difflib.SequenceMatcher(None, [_열쇠(g) for g, _ in R], [_열쇠(글자들[k][0]) for k in T], autojunk=False)
    걸음들 = sm.get_opcodes()
    긴덩이 = [갈 == "equal" and p1 - p >= 덩이최소 for 갈, p, p1, _, _ in 걸음들]
    for n, (갈, p, p1, q, q1) in enumerate(걸음들):
        # 같은 글자로 읽은 덩이 · 그 옆의 글자 수가 같은 한두 글자 바뀜(잘못 읽은 글자도 자리는 맞음)
        if 긴덩이[n] or 갈 == "replace" and p1 - p == q1 - q <= 2 and any(긴덩이[max(0, n - 1):n + 2]):
            for j in range(p1 - p):
                짝[q + j] = R[p + j][1]
    본 = sum(z is not None for z in 짝)
    if not 본:
        return [], 0, "맞댄 글자가 없음"
    새 = [찾은.get(z, (0, None)) if z is not None else None for z in 짝]
    for j in range(len(T)):                      # 못 견준 글자 — 앞뒤가 같은 토막이면 그 토막 안, 아니면 전사 그대로
        if 새[j] is None:
            앞 = next((새[i] for i in range(j - 1, max(-1, j - 4), -1) if 새[i] is not None), None)
            뒤 = next((새[i] for i in range(j + 1, min(len(T), j + 4)) if 짝[i] is not None), None)
            새[j] = 앞 if 앞 and 앞 == 뒤 and 앞[0] else (전[j], ("전", 전틀[j]) if 전[j] else None)
    자리번호 = {z: j for j, z in enumerate(짝) if z is not None}
    모자란 = set()                               # 전사 글자를 다 못 찾은 토막 — 어디까지인지 모르니 '범위' 후보로는 안 냄
    for i, z in enumerate(확들):                  # 토막 가장자리의 못 견준 글자 — 바로 옆의 못 견준 전사 글자로 채움
        토들 = {}
        for (q, k), (v, t) in 찾은.items():
            if q == i:
                토들.setdefault(t, []).append((k, v))
        for t, ks in 토들.items():
            ks.sort()
            맞은 = [k for k, _ in ks if (i, k) in 자리번호]
            if not 맞은:
                continue
            for 끝칸, 가장, 걸음 in ((ks[0][0], 맞은[0], -1), (ks[-1][0], 맞은[-1], 1)):
                j = 자리번호[i, 가장]
                for _ in range(abs(끝칸 - 가장)):
                    j += 걸음
                    if not 0 <= j < len(T) or 짝[j] is not None:
                        모자란.add(t)
                        break
                    새[j] = (ks[0][1], t)
    # 덩이 — 이웃 글자가 같은 전사 틀이거나 같은 토막이면 잇기
    끝 = lambda j: 글자들[T[j + 1] - 1][2] if j + 1 < len(T) else 글자들[-1][2]          # 방점이 붙었으면 방점 뒤
    이어짐 = lambda j: (새[j][0] and 새[j][0] == 새[j - 1][0] and 짝[j] and 짝[j - 1] and 짝[j][0] != 짝[j - 1][0]
                       and 글자들[T[j]][1] == 끝(j - 1))
    덩이, j = [], 0
    while j < len(T):
        if not (전[j] or 새[j][0]):
            j += 1
            continue
        e = j + 1
        while e < len(T) and (전틀[e] and 전틀[e] == 전틀[e - 1] or 새[e][0] and 새[e][1] == 새[e - 1][1]):
            e += 1
        if 덩이 and 덩이[-1][1] == j and 이어짐(j):       # 열이 바뀌며 이어진 줄
            덩이[-1] = (덩이[-1][0], e)
        else:
            덩이.append((j, e))
        j = e
    자리들 = _틀자리(raw)
    out = []
    for a, e in 덩이:
        다른 = [j for j in range(a, e) if 짝[j] is not None and 전[j] != 새[j][0]]
        if not 다른:
            continue
        확 = float(np.mean([1 - 확들[짝[j][0]][0][짝[j][1]][전[j]] for j in 다른]))
        if 확 < 다름확신:
            continue
        옛 = [자리들[t - 1] for t in sorted({전틀[j] for j in range(a, e) if 전틀[j]})]
        감쌈, k = [], a
        while k < e:
            if not 새[k][0]:
                k += 1
                continue
            m = k + 1
            while m < e and 새[m][0] == 새[k][0] and (새[m][1] == 새[m - 1][1] or 전틀[m] and 전틀[m] == 전틀[m - 1]
                                                  or 이어짐(m)):
                m += 1
            while k < m:                          # 다른 틀(윗주 …) 경계를 걸치면 그 틀마다 따로 감쌈
                n = next((n for n in range(m, k, -1) if _닫힘(_벗긴(raw, 글자들[T[k]][1], 끝(n - 1), 옛))), k + 1)
                감쌈.append((글자들[T[k]][1], 끝(n - 1), 새[k][0])); k = n
        시, 말 = _넓힘(raw, min([글자들[T[a]][1]] + [t[0] for t in 옛]), max([끝(e - 1)] + [t[3] for t in 옛]))
        글 = 고친글(raw, 시, 말, 옛, 감쌈)
        전종, 새종 = {전[j] for j in range(a, e)} - {0}, {새[j][0] for j in range(a, e)} - {0}
        종류 = "빠짐" if not 전종 else "덧붙음" if not 새종 else "종류" if 전종 != 새종 else "범위"
        if 종류 == "범위" and any(새[j][1] in 모자란 for j in range(a, e)):
            continue
        상 = 줄[짝[다른[0]][0]][2]
        첫, 막 = 짝[다른[0]], 짝[다른[-1]]
        칸들 = [상[첫[1]]] if 첫[0] != 막[0] else 상[min(첫[1], 막[1]):max(첫[1], 막[1]) + 1]
        덮 = (min(b[0] for b in 칸들), min(b[1] for b in 칸들), max(b[2] for b in 칸들), max(b[3] for b in 칸들))
        c0 = min(첫[1], 막[1]) if 첫[0] == 막[0] else 첫[1]
        out.append(dict(갈래="서식", 종류=종류, 번호=T[a], 끝번호=T[e - 1], 상자번호=-1, 누락상자=list(덮), 시작=시, 끝=말,
                        전사=raw[시:말], 스캔=글 or "", 전사서식=" · ".join(틀들[v] for v in sorted(전종)),
                        감지서식=" · ".join(틀들[v] for v in sorted(새종)),
                        앞="".join(g[0] for g in 글자들[max(0, T[a] - 5):T[a]]),
                        뒤="".join(g[0] for g in 글자들[T[e - 1] + 1:T[e - 1] + 6]),
                        전사확률=1 - 확, 확신=확, 점수=확, 합의=True,
                        _상자들=list(상[:c0]) + [덮] + list(상[c0 + len(칸들):]), _상자=c0))
    return out, 본, None
