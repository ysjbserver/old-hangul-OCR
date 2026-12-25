# -*- coding: utf-8 -*-
"""
전사대조 — 이미 전사된 쪽을 스캔과 맞대어 **전사문이 틀렸을 만한 자리**를 찾는다.

부품과 모델을 읽기만 하고 `교정/` · `data/` · `dataset/` · `모델/` 에 쓰지 않는다.

  1. 전사문을 정답지 삼아 스캔을 자른다(`align.to_text`) — 상자 하나 = 전사 글자 하나.
  2. 상자마다 세 머리 확률로 모델 1순위 글자와 전사 글자의 확률을 낸다
     (전사 글자가 2·3순위로 꽤 있으면 모델이 헷갈린 것이라 뺀다).
  3. 앞뒤가 맞는 '외딴' 어긋남만 고른다. 줄지어 어긋나면 자르기가 밀린 것.
  4. 글자마다 위키 원문에서의 자리를 따라가, 틀을 둔 채 그 글자만 짚는다.

    python 근원/부품/대조.py <문헌> <쪽>      한 쪽을 대 보고 후보를 찍는다(시험용)
"""
import functools
import os
import re
import sys
import json
import base64
import io
import threading
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 근원/부품 (이 파일이 있는 곳)
import 경로                                     # 자료 자리(모델 · data · 교정)
sys.stdout.reconfigure(errors="replace")        # 윈도 콘솔이 못 찍는 글자에서 죽지 않게

import numpy as np
from PIL import Image, ImageDraw

import wikitext
from wikitext import decompose
import align
import scan
import page
import corpus
import 판심


# ── 문턱 ─────────────────────────────────────────────────────────────
P_TR_MAX  = 0.05    # 전사 글자의 모델 확률이 이보다 낮아야(모델이 '이 글자는 아니다' 라고 볼 때만)
TOP_MIN   = 0.80    # 모델 1순위의 확신(세 머리 중 가장 낮은 것)이 이보다 높아야
확신완화 = tuple(float(x) for x in os.environ.get("OCR_대조확신완화", "0.02,0.5").split(",") if x) or None   # (전사확률 상한, 확신 하한) — 전사 글자 확률이 이보다 낮으면 확신 문턱을 낮춤 · 환경변수를 비우면 끔
일치문턱  = 0.75    # 쪽 전체에서 모델과 전사문이 이만큼 안 맞으면 '이 쪽은 맞대기가 흔들림' 으로 본다
다시볼일치 = 0.9    # 검출기 상자로 이만큼 안 맞으면 읽는 기하로도 해 본다
READ_RETRY = True    # 검출기 상자가 잘 맞아도 후보가 남으면 읽는 기하로도 한 번 — 열 끝 두 글자 칸의 한 글자 밀림
BATCHIM_MOVE = True  # 나란히 다른 두 글자가 받침만 옆 음절로 옮긴 꼴(곳이↔고시 · 것보↔겁소)이면 낱글자 문턱으로
덩이확신 = 0.90     # 나란히 다른 글자 덩이에서 낱글자 후보로 낼 모델 확신(자르기 실수 거르기)
열문턱    = 0.75    # 한 열에서 모델과 전사문이 이만큼 안 맞으면 그 열의 '글자가 다름' 후보는 내지 않는다(열이 통째로 어긋난 것)
받침넘김몫 = (0.12, 0.2, 0.28, 0.36)   # 받침만 빠진 칸을 아래로 이만큼(열 가운데 높이의 몫) 늘려 다시 읽어 본다 — 전사 글자가 되면 자르기 실수
받침잘림높이 = 0.8   # 스캔 쪽에서 받침만 빠졌고 상자가 그 열 가운데 높이의 이만큼도 안 되면 버린다
                    # (상자를 짧게 잘라 받침이 다음 칸으로 넘어간 것)
흔들폭 = (0.06, 0.12)   # 합의 — 후보 상자를 너비 · 높이의 이만큼 움직여 다시 읽어 봄(`흔들어읽기`)
상자없음최소 = 3     # 상자를 못 받은 전사 글자가 이만큼 이어지면 '뺀 열' 로 알림(읽기 정렬 후보)


# ── 모델 ─────────────────────────────────────────────────────────────
def 모델폴더():
    """
    쓸 모델 폴더 — 학습이 `끝남` · `중단`(또는 상태 파일 없음)이면 `모델/`.
    그 밖에 `모델/` 과 `모델/_실험12백업/`(학습 중 사본)이 다르면 최근 채택 모델(`백업_*채택.pt`)과 같은 쪽, 아니면 `모델/`.
    ⚠ 남은 `_실험12백업` 은 옛 모델일 수 있음 — 학습 중이 아닐 때 고르면 안 됨.
    """
    import glob, hashlib
    import ocr                                   # torch 를 불러오므로 여기서만(Toolforge 서버는 안 부름)
    있는 = [d for d in (경로.모델, os.path.join(경로.모델, "_실험12백업"))
            if all(os.path.exists(os.path.join(d, f)) for f in (ocr.WEIGHTS, ocr.TABLE))]
    if len(있는) < 2:
        return 있는[0] if 있는 else None
    try:
        첫줄 = open(경로.학습상태, encoding="utf-8-sig").readline()
    except OSError:
        첫줄 = "상태: 끝"
    if 첫줄.split(":", 1)[-1].strip() in ("끝남", "끝", "중단"):
        return 있는[0]
    해시 = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
    h = {d: 해시(os.path.join(d, ocr.WEIGHTS)) for d in 있는}
    if h[있는[0]] == h[있는[1]]:
        return 있는[0]
    채택 = sorted(glob.glob(os.path.join(경로.모델, "백업", "백업_*채택.pt")), key=os.path.getmtime)
    if 채택:
        hc = 해시(채택[-1])
        for d in 있는:
            if h[d] == hc:
                return d
    return 있는[0]


def 모델불러오기(장치=None):
    import ocr, torch                            # torch 는 여기서만 — Toolforge 서버는 ONNX 모델(`onnx모델.py`)을 넘김
    d = 모델폴더()
    if d is None:
        raise RuntimeError("모델이 없습니다 (모델/옛한글모델.pt)")
    장치 = 장치 or ("cuda" if torch.cuda.is_available() else "cpu")
    with open(os.path.join(d, ocr.TABLE), encoding="utf-8") as f:
        v = json.load(f)
    net = ocr.Net(len(v["초성"]), len(v["중성"]), len(v["종성"]), v.get("폭")).to(장치)
    net.load_state_dict(torch.load(os.path.join(d, ocr.WEIGHTS), map_location=장치))
    net.eval()
    m = ocr.Model(net, v["초성"], v["중성"], v["종성"], v["size"], 장치)
    m.폴더 = d
    return m


def 확률읽기(mdl, im, boxes, batch=512):
    """상자들 → 세 머리의 확률 (sL, sV, sT) — `ocr.Model.read` 와 같은 입력, 1순위만이 아니라 전부."""
    if hasattr(mdl, "확률"):                      # ONNX 모델(`onnx모델.모델`, Toolforge) — 같은 입력 · 같은 답
        return mdl.확률(im, boxes, batch)
    if not boxes:
        z = np.zeros((0, 1))
        return z, z, z
    import torch
    xt = mdl.crops(im, boxes)
    out = [[], [], []]
    with torch.no_grad():
        for i in range(0, len(xt), batch):
            for k, p in enumerate(mdl.net(xt[i:i + batch].to(mdl.dev))):
                out[k].append(torch.softmax(p, 1).cpu().numpy().astype(np.float64))
    return tuple(np.concatenate(o) for o in out)


# ── 위키 원문 → 인쇄된 글자 + 원문에서의 자리 ─────────────────────────
# `wikitext.printed_text` 와 글자 하나까지 같은 결과를 내되, 남는 문자마다 원문 자리를 따라간다.
# 틀 표(DROP · LAST · JOIN · FIRST)는 `wikitext` 것을 그대로 씀.
# ⚠ 정규식은 따로 옮겨 적음 — `wikitext.printed_text` 를 고치면 여기도.

def _바꾸기(t, pos, 맞음들, 남길것):
    """맞음마다 그 자리를 `남길것(m)` 이 돌려준 구간들(t 안의 [a, b))로 바꾼다."""
    nt, npos, p = [], [], 0
    for m in 맞음들:
        nt.append(t[p:m.start()]); npos.extend(pos[p:m.start()])
        for a, b in 남길것(m):
            nt.append(t[a:b]); npos.extend(pos[a:b])
        p = m.end()
    nt.append(t[p:]); npos.extend(pos[p:])
    return "".join(nt), npos


부호빼기 = True     # 일치가 모자라면 부호를 뺀 글자로도 맞대 봄(권점 · 괄호가 칸을 안 차지하는 판) — `_한번`
큰틀 = {"크게", "더크게", "더더크게", "더더더크게", "더더더더크게"}   # 큰 활자 — `_한번` 이 '빼고 맞대기' 를 후보로 해 봄


def _틀남길것(이름, 인자, 큰빼기=False, 첫=""):
    """`wikitext._template` 과 같은 판정(`wikitext.남길인자`) — 문자열 대신 인자 구간을 돌려준다. 큰빼기면 큰 활자 틀(`큰틀`)도 버림."""
    if 큰빼기 and wikitext.틀이름(이름) in 큰틀:
        return []
    return [인자[i] for i in wikitext.남길인자(이름, len(인자), 첫)]


class _자리:
    """`_바꾸기` 에 넘길 맞음 흉내 — `wikitext.표구간` 의 (시작, 끝, 남길)."""
    def __init__(self, a, b, 남길):
        self._a, self._b, self.남길 = a, b, 남길
    def start(self): return self._a
    def end(self): return self._b


오식틀 = {"SIC", "Sic", "복원"}   # 원문 오식 · 안 보여 복원한 글자 표시 — 이 안의 글자는 후보로 내지 않는다(`Sic` = `sic` 넘겨주기)


윗주틀 = {"윗주": (0, 1), "Ruby": (0, 1), "윗주2": (1, 0)}   # 윗주 틀 → (본문 인자, 윗주 인자) 번호


def 인쇄글자(raw, keep_headings=False, 큰빼기=False, 윗주=False):
    """
    위키 원문 → [(글자, 원문 시작, 원문 끝, 오식틀 안인가), …]
    글자는 `wikitext.letters(wikitext.printed_text(raw, keep_headings))` 와 같다.
    윗주: 윗주 틀의 윗주 글자도 본문 뒤에 넣음(서버 윗주 출력 꼴 — 윗주 책 전사대조).
    """
    t, pos = raw, list(range(len(raw)))
    오식 = set()
    t, pos = _바꾸기(t, pos, wikitext.주석.finditer(t), lambda m: [])
    t, pos = _바꾸기(t, pos, wikitext.각주.finditer(t), lambda m: [])
    표 = wikitext.표있나(t)
    t, pos = _바꾸기(t, pos, re.finditer(r'<noinclude>.*?</noinclude>', t, flags=re.S), lambda m: [])
    t, pos = _바꾸기(t, pos, wikitext.띄우기줄.finditer(t), lambda m: [m.span(2), m.span(1)])   # 혼자 선 `오른쪽 띄우기` 를 다음 줄 뒤로
    while True:                                  # 안쪽 틀부터 하나씩
        m = re.search(r'\{\{([^{}]*)\}\}', t)
        if not m:
            break
        s, o = m.group(1), m.start(1)
        조각 = wikitext.틀조각(s)
        이름 = s[조각[0][0]:조각[0][1]].strip()
        인자 = [(o + a, o + b) for a, b in wikitext.틀인자(s, 조각[1:])]
        남길 = _틀남길것(이름, 인자, 큰빼기, t[인자[0][0]:인자[0][1]] if 인자 else "")
        if 윗주 and wikitext.틀이름(이름) in 윗주틀 and len(인자) >= 2:
            남길 = [인자[i] for i in 윗주틀[wikitext.틀이름(이름)]]
        if wikitext.틀이름(이름) in 오식틀:
            for a, b in 남길:
                오식.update(pos[a:b])
        t, pos = _바꾸기(t, pos, [m], lambda _m: 남길)
    t, pos = _바꾸기(t, pos, re.finditer(r'^\s*=+\s*(.*?)\s*=+\s*$', t, flags=re.M),
                     lambda m: [m.span(1)] if keep_headings else [])
    t, pos = _바꾸기(t, pos, re.finditer(r'^[ \t]*:+', t, flags=re.M), lambda m: [])   # 줄 머리 `:` 들여쓰기
    t, pos = _바꾸기(t, pos, re.finditer(r'^[ \t]*-{4,}', t, flags=re.M), lambda m: [])   # 줄 머리 `----` 가로줄
    t, pos = _바꾸기(t, pos, re.finditer(r"'{2,}", t), lambda m: [])   # `''` · `'''` 굵게 · 기울임
    t, pos = _바꾸기(t, pos, re.finditer(r'\[\[\s*(?:File|Image|파일|그림)\s*:[^\]]*\]\]', t, flags=re.I), lambda m: [])   # 그림 링크
    t, pos = _바꾸기(t, pos, re.finditer(r'\[\[[^|\]]*\|([^\]]*)\]\]', t), lambda m: [m.span(1)])
    t, pos = _바꾸기(t, pos, re.finditer(r'\[\[([^\]]*)\]\]', t), lambda m: [m.span(1)])
    표자리 = wikitext.표구간(t, 표)                  # 표 문법 — 규칙은 `wikitext` 의 것을 그대로
    t, pos = _바꾸기(t, pos, [_자리(a, b, 남길) for a, b, 남길 in 표자리], lambda m: m.남길)
    t, pos = _바꾸기(t, pos, re.finditer(r'<[^>]+>', t), lambda m: [])
    t, pos = _바꾸기(t, pos, re.finditer(r'&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z]+);', t), lambda m: [])   # HTML 개체
    t, pos = _바꾸기(t, pos, re.finditer(r'[\s​]+', t), lambda m: [])

    out, cur = [], None                          # `wikitext.letters` 와 같은 묶기
    for ch, p in zip(t, pos):
        o = ord(ch)
        꼬리 = (0x1160 <= o <= 0x11FF) or (0xD7B0 <= o <= 0xD7FF)     # 확장 초성은 새 글자
        if 꼬리 and cur:
            cur[0] += ch; cur[1].append(p)
        else:
            if cur: out.append(cur)
            cur = [ch, [p]]
    if cur: out.append(cur)
    return [(c, min(ps), max(ps) + 1, any(p in 오식 for p in ps)) for c, ps in out]


@functools.lru_cache(maxsize=8)
def _인쇄글자(raw, keep_headings, 큰빼기, 윗주=False):
    """`인쇄글자` 의 결과를 기억(튜플) — 한 쪽을 맞대는 동안 같은 원문을 기하마다 다시 걷지 않게. 큰빼기="부호" 면 부호(`부호인가`)를 뺌.
    방점(〮 · 〯)은 제 칸이 없어 뺌 — `방점대조` 가 따로 견주고 `방점번호로` 가 번호를 되돌림."""
    return tuple(g for g in _방점째글자(raw, keep_headings, 큰빼기, 윗주) if g[0] not in 방점글자)


def _방점째글자(raw, keep_headings, 큰빼기, 윗주=False):
    """`_인쇄글자` 와 같되 방점도 한 글자로 남김."""
    if 큰빼기 == "부호":
        return [g for g in 인쇄글자(raw, keep_headings, False, 윗주) if not 부호인가(g[0])]
    return 인쇄글자(raw, keep_headings, 큰빼기, 윗주)


윗주문턱 = 0.93                                  # 윗주 자리 후보 — 이 확신 밑은 접음(`합의` False)


def 윗주자리(raw):
    """원문에서 윗주 틀의 윗주 글자 자리(시작) 모음."""
    return {g[1] for g in 인쇄글자(raw, 윗주=True)} - {g[1] for g in 인쇄글자(raw)}


def 윗주후보더하기(r, r1, raw, 문턱=None):
    """윗주 책 — 본문은 지운 그림 결과(r) 그대로 · 전사 윗주 자리 후보만 윗주 길 결과(r1)에서 더함(확신 `윗주문턱` 밑은 접음)."""
    if r.get("사유") or not r1 or r1.get("사유"):
        return r
    문턱 = 윗주문턱 if 문턱 is None else 문턱
    자리 = 윗주자리(raw)
    더 = []
    for c in r1.get("후보", []):
        if c.get("시작") in 자리:
            c = dict(c)
            c["합의"] = (c.get("확신") or 0) >= 문턱
            더.append(c)
    r["후보"] = sorted(r["후보"] + 더, key=lambda c: c.get("시작", 0))
    r["윗주"] = True
    return r


def 부호인가(글):
    """"부호 빼고" 맞대기에서 뺄 글자 — 유니코드 부호 · 기호(`( ) . , ｡ ○ 『 』` …). 숫자 · 로마자 · `々` 은 남김."""
    return unicodedata.category(글[0])[0] in "PS"


def 못읽는부호(글):
    """모델이 읽을 수 없는 문장부호인가 — `부호인가` 에서 모델이 글자로 배운 동그라미를 뺌."""
    return 부호인가(글) and 글 not in ("○", "〇", "◯")


# ── 문헌 설정 · 기하 ─────────────────────────────────────────────────
def 아는문헌(slug):
    """`data/` 에 있고 설정(자간)이 적혀 있는 문헌인가 — 그때만 그 문헌 설정을 쓴다."""
    return bool(slug) and corpus.doc_ratio(slug) is not None


_쪽자간기억 = threading.local()


def _쪽자간(ip, 단=1):
    """`scan.page_ratio(ip, 단=단)` — `한쪽` 한 번 안에서는 같은 쪽 · 단 · 머리떼기 상태면 한 번만 잼(값은 그대로)."""
    d = getattr(_쪽자간기억, "d", None)
    if d is None:
        return scan.page_ratio(ip, 단=단)
    k = (ip, 단, bool(getattr(scan._머리떼기끔, "켬", False)))
    if k not in d:
        d[k] = scan.page_ratio(ip, 단=단)
    return d[k]


def 검출간격(줄):
    """검출기 줄들 → 글자 간격(px · 띄어쓰기 포함 평균): 세로줄마다 (끝 − 첫 가운데) ÷ (글자 수 − 1), 글자 수로 무게 준 중앙값. 글자가 모자라면 None."""
    틈 = []
    for z in 줄 or ():
        b = z[2]
        if len(b) < 5:
            continue
        길이 = (b[-1][1] + b[-1][3] - b[0][1] - b[0][3]) / 2
        if 길이 > 2 * (max(c[2] for c in b) - min(c[0] for c in b)):      # 가로줄은 뺌
            틈 += [길이 / (len(b) - 1)] * len(b)
    return float(np.median(틈)) if len(틈) >= 20 else None


def 기하(slug, ip, 읽기=False, 설정=None, 간격=None):
    """
    쪽 기하. 읽기=False 는 자르는 경로(`page.geometry(…, 읽기=False)`), True 는 읽는 경로의 기하(가장자리 후보 열 없음).
    모르는 문헌은 그 쪽 그림만으로 자간을 재고 한 단으로 본다. ⚠ `page.doc_*` 는 재고 나서 `교정/` 에
    적으므로 모르는 문헌에는 부르지 않는다.
    설정: 파일마다 잰 문헌 설정 {단, 자간비, 판짜임} — 주면 그것으로
    (자간비를 못 잰 파일만 이 쪽 그림으로, 판짜임 자간은 읽는 기하에만).
    간격: (설정이 있고 읽을 때) 이 쪽의 글자 간격 px(`검출간격`) — 있으면 자간비 대신 씀.
    ⚠ 잉크 문턱은 늘 `scan.INK` — 안 주면 `page_geometry` 가 흐린 쪽 문턱을 고름.
    """
    if 설정:
        단 = 설정.get("단") or 1
        단 = tuple(단) if isinstance(단, list) else 단
        r = 설정.get("자간비") or _쪽자간(ip, 단) or scan.YX_RATIO
        표준 = 설정["판짜임"]["자간"] if 읽기 and 설정.get("판짜임") else None
        geo = scan.page_geometry(ip, r, 단, 읽기, False, 표준, 잉크=scan.INK)
        if 읽기 and 간격 and geo and geo.get("xpitch"):
            geo = scan.page_geometry(ip, 간격 / geo["xpitch"], 단, 읽기, False, 표준, 잉크=scan.INK) or geo
        return geo
    if 아는문헌(slug):
        return page.geometry(slug, ip, 읽기=읽기, 가장자리=False, 잉크=scan.INK)
    return scan.page_geometry(ip, _쪽자간(ip) or scan.YX_RATIO, 읽기=읽기, 가장자리=False, 잉크=scan.INK)


# ── 편집 정렬 — 읽은 글자와 전사문을 편집 거리로 짝지음 ──
정렬최대바이트 = 256 * 2**20   # 편집 정렬 표(읽은 글자 × 전사 글자)의 한도 — 넘으면 `정렬너무큼`(서버는 400)


class 정렬너무큼(ValueError):
    pass


def _정렬한도(n, m, 칸바이트):
    if 칸바이트 * (n + 1) * (m + 1) > 정렬최대바이트:
        raise 정렬너무큼(f"글자가 너무 많아 맞댈 수 없습니다(읽은 {n}자 × 전사 {m}자)")


def 편집정렬(R, T):
    """편집 거리 맞대기 → [(i, j)] (i = R 자리 또는 -1, j = T 자리 또는 -1). `실험35_읽기정렬라벨.정렬` 과 같음."""
    n, m = len(R), len(T)
    _정렬한도(n, m, 4)
    번호 = {}
    T번호 = np.array([번호.setdefault(t, len(번호)) for t in T], np.int64).reshape(m)   # 글자 → 번호(같은 글자인지를 배열로 견줌)
    D = np.zeros((n + 1, m + 1), np.int32)
    D[:, 0] = np.arange(n + 1); D[0, :] = np.arange(m + 1)
    자리 = np.arange(m + 1, dtype=np.int32)
    for i in range(1, n + 1):
        same = (T번호 == 번호.get(R[i - 1], -1)).astype(np.int32)
        row = D[i]; prev = D[i - 1]
        row[1:] = np.minimum(prev[:-1] + 1 - same, prev[1:] + 1)
        row[:] = np.minimum.accumulate(row - 자리) + 자리      # 왼쪽 칸 + 1 이 더 작으면 그것으로(왼쪽부터 차례로 한 것과 같음)
    i, j, ops = n, m, []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and D[i, j] == D[i - 1, j - 1] + (0 if R[i - 1] == T[j - 1] else 1):
            ops.append((i - 1, j - 1)); i -= 1; j -= 1
        elif i > 0 and D[i, j] == D[i - 1, j] + 1:
            ops.append((i - 1, -1)); i -= 1
        else:
            ops.append((-1, j - 1)); j -= 1
    return ops[::-1]


# ── 글자 검출기 후보 ──
검출기 = None   # (mdl, 쪽 그림) → [(글자들, 확신들, 상자들, 열 번호)] (`글자검출.읽기` 꼴). 없으면 읽는 기하로만


def 검출기기하(mdl, ip):
    """"검출기" 후보 — 검출기가 찾은 글자 상자를 읽은 차례 그대로. 맞대기는 `검출기짝`."""
    if 검출기 is None:
        return None
    im = scan._쪽그림(ip)["그림"]
    try:
        줄 = 검출기(mdl, im)
    except Exception as e:                      # 후보 하나일 뿐 — 검출기가 실패해도 다른 후보로 맞댐
        print(f"검출기 후보 건너뜀: {type(e).__name__}: {e}", file=sys.stderr)
        return None
    if not 줄:
        return None
    원상자 = {tuple(b): o for z in 줄 if len(z) > 4 for b, o in zip(z[2], z[4])}     # 모델에 준 상자 → 검출 상자(띄어쓰기 견주기용)
    return _줄기하(im, [z[:4] for z in 줄], 원상자=원상자)


def _줄기하(im, 줄, **덧):
    키, 열, 구간, 칸 = [], [], [], []
    for _글, _, 상, _c in 줄:
        x0 = min(b[0] for b in 상); x1 = max(b[2] for b in 상)
        while x0 in 키:                           # 다른 단의 같은 x — 열 진단이 섞이지 않게
            x0 += 1
        키.append(x0); 열.append((x0, x1)); 구간.append((min(b[1] for b in 상), max(b[3] for b in 상))); 칸.append(len(상))
    hs = [b[3] - b[1] for z in 줄 for b in z[2]]
    return dict(image=im, cols=열, crop_cols=열, spans=구간, est=칸, pitch=float(np.median(hs)), xpitch=None,
                단=1, 가장자리=False, 검출줄=줄, 열키=키, **덧)


# ── 차례 맞춤 — 읽은 차례가 전사문과 다른 쪽(원문 단 · 언해 단, 두 줄 노래, 목록 …) ──
차례맞춤 = os.environ.get("OCR_대조차례맞춤", "1") != "0"   # 읽은 줄을 전사문 차례로 다시 늘어놓아 보기 · 0 = 끔
차례건넘 = (4.0, 2.0)   # 다른 자리로 건너뛰는 값(글자 수) — 줄 안에서 · 줄이 바뀔 때
차례얻음 = 0.02         # 일치가 이만큼 넘게 올라야 늘어놓은 것을 씀


def _전사자리(R, 줄첫, T):
    """읽은 글자마다 전사문의 자리 — 이웃 글자는 이어진 자리(한두 글자 빠짐 · 덧들어감은 싸게), 멀리 건너뛰면 `차례건넘` 을 물리는 최적 길."""
    n, m = len(R), len(T)
    _정렬한도(n, m, 4)
    번호 = {}
    T번호 = np.array([번호.setdefault(t, len(번호)) for t in T], np.int64)
    뒤 = np.zeros((n, m), np.int32)
    온자리 = np.arange(m, dtype=np.int32)
    S = np.zeros(m)
    for i in range(n):
        맞 = np.where(T번호 == 번호.get(R[i], -1), 1.0, -0.7)
        if i:
            k = int(S.argmax())
            온, 어 = np.full(m, S[k] - 차례건넘[1 if 줄첫[i] else 0]), np.full(m, k, np.int32)
            for 칸, 값 in ((1, 0.0), (0, 1.0), (2, 1.0), (3, 2.0)):
                if 칸 >= m:
                    continue
                v = np.full(m, -1e9)
                v[칸:] = S[:m - 칸] - 값
                낫 = v > 온
                온, 어 = np.where(낫, v, 온), np.where(낫, 온자리 - 칸, 어)
            뒤[i], 맞 = 어, 온 + 맞
        S = 맞
    j, 자리 = int(S.argmax()), [0] * n
    for i in range(n - 1, -1, -1):
        자리[i] = j
        j = int(뒤[i][j])
    return 자리


def 차례맞춘기하(geo, 글자들):
    """검출기 줄을 (필요하면 조각내어) 전사문 차례로 늘어놓은 기하 — 차례가 그대로면 None. `차례다름` = 옮긴 조각들의 첫머리(전사문 글자)."""
    줄 = geo["검출줄"]
    R = [(z, k, unicodedata.normalize("NFC", c)) for z, l in enumerate(줄) for k, c in enumerate(l[0])]
    T = [unicodedata.normalize("NFC", g[0]) for g in 글자들]
    if len(줄) < 2 or not T:
        return None
    자리 = _전사자리([c for _, _, c in R], [k == 0 for _, k, _ in R], T)
    조각 = []
    for i, j in enumerate(자리):
        if i and 0 <= j - 자리[i - 1] <= 3:
            조각[-1].append(i)
        else:
            조각.append([i])
    모은 = []
    for z in 조각:                               # 거의 안 맞는 조각은 어디 것인지 모름 — 앞 조각에 붙여 둠
        if 모은 and sum(R[i][2] == T[자리[i]] for i in z) < max(2, 0.4 * len(z)):
            모은[-1] += z
        else:
            모은.append(z)
    차례 = sorted(range(len(모은)), key=lambda a: 자리[모은[a][0]])
    if 차례 == list(range(len(모은))):
        return None
    # 옮긴 조각 = 차례가 그대로인 가장 긴 줄기(글자 수로)에 못 든 조각
    길이, 앞 = [], []
    for a, p in enumerate(차례):
        b = max((b for b in range(a) if 차례[b] < p), key=lambda b: 길이[b], default=None)
        길이.append(len(모은[p]) + (길이[b] if b is not None else 0)); 앞.append(b)
    줄기, a = set(), int(np.argmax(길이))
    while a is not None:
        줄기.add(차례[a]); a = 앞[a]
    단, 열차례 = 0, []                           # 줄마다 종이에서 오른쪽부터 몇째 열인지
    for z, k in enumerate(geo["열키"]):
        단 = 단 + 1 if z and k <= geo["열키"][z - 1] else 1
        열차례.append(단)
    새, 새열 = [], []
    끝 = None
    for i in (i for p in 차례 for i in 모은[p]):
        z, k, _ = R[i]
        if 끝 != (z, k - 1):
            새.append(([], [], [], 줄[z][3])); 새열.append(열차례[z])
        for 담, 원 in zip(새[-1][:3], 줄[z][:3]):
            담.append(원[k])
        끝 = (z, k)
    맞은 = lambda z: sum(R[i][2] == T[자리[i]] for i in z)
    옮김 = [모은[p] for p in 차례 if p not in 줄기 and 맞은(모은[p]) >= max(3, 0.6 * len(모은[p]))]   # 전사 안 한 쪽 머리 · 판심은 안 알림
    return _줄기하(geo["image"], 새, 원상자=geo.get("원상자"), 열차례=새열, 차례다름=["".join(T[자리[z[0]]:자리[z[0]] + 8]) for z in 옮김])




검출기무게 = 0.1   # `확신편집정렬` — 확신 낮은 상자일수록 버리기 싸고 짝짓기 비쌈(동점에서 헛상자가 오타 글자를 가로채지 않게)
검출기틈 = 0.05    # `확신편집정렬` — 버림 · 넣음 덩이 하나 여는 값(버림이 토막나면 비쌈 — 열 끝 글자 대신 이웃 쪽 비침 상자와 짝짓던 것)

부호짝값 = 0.02    # `확신편집정렬` — 글자로 읽은 상자를 전사의 부호와 짝짓는 값(비용이 같으면 옆 글자와 짝짓게 — 고리점 상자는 검출기가 뺌)


def 확신편집정렬(R, T, 확신):
    """`편집정렬` 과 같되 ① R(상자)마다 비용을 확신으로 기움 — 바꿈 1 + w(1 − f) · 상자 버림 1 + w·f
    ② 버림 · 넣음 덩이를 열 때 `검출기틈`(Gotoh). 권2 0638: 오타 `역` 이 헛상자(확신 0.44)와, 끝 글자 `한` 이 이웃 쪽 비침 열과 짝지어지던 것."""
    n, m = len(R), len(T)
    _정렬한도(n, m, 24)                          # 표 셋(M · X · Y) float64
    INF = 1e18
    번호 = {}
    T번호 = np.array([번호.setdefault(t, len(번호)) for t in T], np.int64).reshape(m)
    f = np.clip(np.asarray(확신, np.float64), 0, 1)
    바꿈 = 1 + 검출기무게 * (1 - f); 버림 = 1 + 검출기무게 * f; g = 검출기틈
    M = np.full((n + 1, m + 1), INF); X = np.full((n + 1, m + 1), INF); Y = np.full((n + 1, m + 1), INF)
    M[0, 0] = 0
    Y[0, 1:] = np.arange(1, m + 1) + g
    if n:
        X[1:, 0] = g + np.cumsum(버림)
    j수 = np.arange(m + 1, dtype=np.float64)
    T부호 = 부호짝값 * np.array([못읽는부호(t) for t in T], np.float64).reshape(m)
    for i in range(1, n + 1):
        A = np.minimum(np.minimum(M[i - 1], X[i - 1]), Y[i - 1])
        same = T번호 == 번호.get(R[i - 1], -1)
        M[i, 1:] = A[:-1] + np.where(same, 0.0, 바꿈[i - 1] + (0 if 부호인가(R[i - 1]) else T부호))
        X[i, 1:] = np.minimum(np.minimum(M[i - 1, 1:], Y[i - 1, 1:]) + 버림[i - 1] + g, X[i - 1, 1:] + 버림[i - 1])
        S = np.minimum(M[i], X[i]) - j수                # Y[i, j] = min_{k<j}(S[k] − k) + j + g
        Y[i, 1:] = np.minimum.accumulate(S[:-1]) + j수[1:] + g
    i, j, ops = n, m, []
    st = int(np.argmin([M[n, m], X[n, m], Y[n, m]]))
    가 = lambda v, w: abs(v - w) < 1e-9
    while i > 0 or j > 0:
        if st == 0:
            ops.append((i - 1, j - 1)); i -= 1; j -= 1
            st = int(np.argmin([M[i, j], X[i, j], Y[i, j]])) if (i or j) else 0
        elif st == 1:
            ops.append((i - 1, -1))
            v = X[i, j]; c = 버림[i - 1]; i -= 1
            if i and 가(v, X[i, j] + c):
                st = 1
            elif 가(v, M[i, j] + c + g):
                st = 0
            elif 가(v, Y[i, j] + c + g):
                st = 2
            else:
                st = 1
        else:
            ops.append((-1, j - 1))
            v = Y[i, j]; j -= 1
            if j and 가(v, Y[i, j] + 1):
                st = 2
            elif 가(v, M[i, j] + 1 + g):
                st = 0
            elif 가(v, X[i, j] + 1 + g):
                st = 1
            else:
                st = 2
    return ops[::-1]


바깥글빼기 = os.environ.get("OCR_대조바깥글", "1") != "0"   # 전사문에 없는 판심 · 본문 위 책 이름을 짝짓기에서 뺌 · 0 = 끔


def _바깥글자(geo, 짝):
    """판심으로 보는 덩이(`판심.바깥덩이`) 가운데 전사문에서 짝을 반도 못 얻은 것의 글자 번호(읽은 차례).
    전사한 책 이름과 흐리게 읽은 본문 열은 거의 다 짝을 얻으므로 남음."""
    원, 첫, 줄 = geo.get("원상자") or {}, [], []
    for z in geo["검출줄"]:
        첫.append(첫[-1] + len(줄[-1][0]) if 첫 else 0)
        줄.append((*z[:4], [원.get(tuple(b), b) for b in z[2]]))
    얻음 = {i for i, _ in 짝}
    뺄 = set()
    for 덩 in 판심.바깥덩이(줄):
        ks = [첫[i] + j for i, j in 덩]
        if sum(k in 얻음 for k in ks) < 0.5 * len(ks):
            뺄.update(ks)
    return 뺄


def 검출기짝(mdl, geo, 글자들):
    """`align.to_text` 대신 쓰는 짝 {boxes, assign, 일치, 열} — 전사문에 짝이 없는 상자(판심 · 난외 주석)는 버림.
    열 = 상자마다 열 열쇠(상자 x 가 글자마다 달라 `맞대기` 가 상자 x 로 열을 묶지 않게)."""
    R, 상자, 열, 확, 몇째 = [], [], [], [], []
    for (글, 확신, 상, _c), k, 째 in zip(geo["검출줄"], geo["열키"], geo.get("열차례") or [None] * len(geo["열키"])):
        R += [unicodedata.normalize("NFC", c) for c in 글]; 몇째 += [째] * len(상)
        상자 += 상; 열 += [k] * len(상); 확 += list(확신)
    if not R:
        return dict(사유="읽은 것이 없습니다")
    T = [unicodedata.normalize("NFC", g[0]) for g in 글자들]
    짝 = [(i, j) for i, j in 확신편집정렬(R, T, 확) if i >= 0 and j >= 0]
    뺄 = _바깥글자(geo, 짝) if 바깥글빼기 else ()
    if any(i in 뺄 for i, _ in 짝):                # 책 이름 글자가 본문 글자의 짝을 가로챔 — 빼고 다시
        남 = [i for i in range(len(R)) if i not in 뺄]
        짝 = [(남[i], j) for i, j in 확신편집정렬([R[i] for i in 남], T, [확[i] for i in 남]) if i >= 0 and j >= 0]
    rL, _, _ = mdl.codes([g[0] for g in 글자들], decompose)
    같음 = sum(1 for i, j in 짝 if R[i] == T[j])
    return dict(사유=None, boxes=[tuple(상자[i]) for i, _ in 짝], assign=[j for _, j in 짝], 열=[열[i] for i, _ in 짝],
                열차례=[몇째[i] for i, _ in 짝] if geo.get("열차례") else None,
                일치=같음 / max(1, sum(1 for v in rL if v >= 0)))


# ── 맞대기 ───────────────────────────────────────────────────────────
def _자모차례(글):
    """글자들의 자모를 읽는 차례로 — 초성 · 종성은 같은 이름의 자음으로, 소리 없는 초성 ㅇ 은 뺌."""
    out = []
    for ch in unicodedata.normalize("NFD", 글):
        이름 = unicodedata.name(ch, "")
        if 이름.startswith("HANGUL CHOSEONG "):
            if 이름 not in ("HANGUL CHOSEONG IEUNG", "HANGUL CHOSEONG FILLER"):
                out.append(("C", 이름[16:]))
        elif 이름.startswith("HANGUL JONGSEONG "):
            out.append(("C", 이름[17:]))
        elif 이름.startswith("HANGUL JUNGSEONG "):
            if 이름 != "HANGUL JUNGSEONG FILLER":
                out.append(("V", 이름[17:]))
        else:
            return None
    return out


def 받침옮긴짝(전사, 스캔):
    """두 글자 전사 ↔ 스캔이 받침만 옆 음절로 옮긴 꼴인가 — 자모 차례가 같거나, 이웃한 두 자음만 자리를 바꿈."""
    a, b = _자모차례(전사), _자모차례(스캔)
    if not a or not b or 전사 == 스캔 or len(a) != len(b):
        return False
    if a == b:
        return True
    다른 = [k for k in range(len(a)) if a[k] != b[k]]
    return (len(다른) == 2 and 다른[1] == 다른[0] + 1 and a[다른[0]][0] == a[다른[1]][0] == "C"
            and a[다른[0]] == b[다른[1]] and a[다른[1]] == b[다른[0]])


def 온글자인가(글):
    """한글 음절(첫소리 + 가운뎃소리)이나 한자인가 — 줄표 · 고리점을 읽은 `ㅣ` · `○` 는 아님."""
    d = unicodedata.normalize("NFD", 글)
    return (len(d) >= 2 and "HANGUL CHOSEONG" in unicodedata.name(d[0], "") and not any("FILLER" in unicodedata.name(c, "") for c in d[:2])
            or len(글) == 1 and "IDEOGRAPH" in unicodedata.name(글, ""))


부호곁크기 = 0.6    # 부호와 짝지어진 상자의 너비 · 높이가 쪽 가운데 글자의 이만큼은 돼야 글자(괄호를 읽은 `一` · `ㅅ` 거르기)
부호곁확신 = 0.75   # 그 상자를 읽은 확신이 이만큼은 돼야(부호를 글자로 읽은 것은 0.6 남짓)


def 부호곁글자(r, 글자들):
    """전사의 부호와 짝지어진 글자 상자 → '누락' 후보(부호 곁에서 글자가 빠짐). 모델은 부호를 못 읽으니 '부호가 다름' 으로는 안 냄.
    부호 앞 · 뒤 어디에 빠졌는지는 상자 앞뒤 틈으로 — 부호는 넓은 틈에 있음."""
    out, B, 짝 = [], r.get("상자") or [], r.get("assign") or []
    if not r.get("부호곁") or not B:
        return out
    W, H = (float(np.median([b[k + 2] - b[k] for b in B])) for k in (0, 1))
    for c in r["부호곁"]:
        j, k = c["상자번호"], c["번호"]; b = B[j]
        if b[2] - b[0] < 부호곁크기 * W or b[3] - b[1] < 부호곁크기 * H:
            continue
        def 틈(q):                                    # 같은 열에서 바로 이어진 이웃 상자까지(없으면 None)
            if not (0 <= q < len(B) and abs(짝[q] - k) <= 2 and min(B[q][2], b[2]) - max(B[q][0], b[0]) > 0.4 * W):
                return None
            d = b[1] - B[q][3] if q < j else B[q][1] - b[3]
            return d if d < 1.2 * H and (B[q][1] < b[1]) == (q < j) else None
        앞, 뒤 = 틈(j - 1), 틈(j + 1)
        if 앞 is None and 뒤 is None:                 # 쪽 번호처럼 따로 떨어진 것
            continue
        기 = 0.25 * H
        a = k + 1 if (기 if 앞 is None else 앞) > (기 if 뒤 is None else 뒤) else k
        pos = 글자들[a][1] if a == k else 글자들[k][2]
        out.append(dict(갈래="누락", 번호=a, 전사="", 스캔=c["스캔"], 시작=pos, 끝=pos, 칸=1, 전사확률=0.0, 확신=c["확신"], 점수=1.0, 합의=True,
                        상자번호=-1, 누락상자=[float(v) for v in b[:4]], _상자=j, 앞="".join(g[0] for g in 글자들[max(0, a - 5):a]), 뒤="".join(g[0] for g in 글자들[a:a + 5])))
    return out


def 맞대기(mdl, geo, 글자들, span=3, 경계=False, 짝=None):
    """
    글자들 = `인쇄글자` 의 결과. 반환:
      dict(사유=None, 일치, 상자, 후보=[…], 흔들림) — 후보마다
        dict(갈래, 번호(글자 번호), 전사, 스캔, 전사확률, 확신, 점수, 상자번호)
      또는 dict(사유="…")
    갈래: '바뀜'(외딴 한 글자) · '모르는자모'(모델이 배운 적 없는 자모) ·
          '빠짐' / '더들어감'(열 안에서 줄지어 다른데 한두 칸 옮기면 맞음 — 스캔에 글자가 더 있음 / 전사문에 더 있음)
    짝 = 미리 짝지은 {boxes, assign, 일치}(`검출기짝`) — 주면 `align.to_text` 대신.
    """
    letters = [g[0] for g in 글자들]
    if len(letters) < page.MIN_LETTERS:
        return dict(사유=f"글자가 너무 적습니다({len(letters)}자)")
    r = 짝 if 짝 is not None else align.to_text(mdl, geo, letters, span=span, 경계=경계)
    if r.get("사유"):
        return dict(사유=r["사유"])
    boxes, assign = r["boxes"], r["assign"]
    sL, sV, sT = 확률읽기(mdl, geo["image"], align._맞춤상자(align.잉크판(geo), boxes, geo))   # 상자 맞춤(행간 넓은 쪽) — `to_text` 와 같은 그림으로
    rL, rV, rT = mdl.codes(letters, decompose)
    kL, kV, kT = sL.argmax(1), sV.argmax(1), sT.argmax(1)
    확신 = np.minimum(np.minimum(sL.max(1), sV.max(1)), sT.max(1))
    n = len(boxes)
    k = np.array(assign)
    아는 = (rL[k] >= 0) & (rV[k] >= 0) & (rT[k] >= 0)
    같음 = 아는 & (kL == rL[k]) & (kV == rV[k]) & (kT == rT[k])
    idx = np.arange(n)
    전사확률 = np.where(아는, sL[idx, np.maximum(rL[k], 0)] * sV[idx, np.maximum(rV[k], 0)]
                      * sT[idx, np.maximum(rT[k], 0)], 0.0)
    읽음확률 = sL.max(1) * sV.max(1) * sT.max(1)
    스캔 = [unicodedata.normalize("NFC", mdl.letter(kL[i], kV[i], kT[i])) for i in range(n)]   # 현대 글자는 완성형으로

    부호짝 = np.array([못읽는부호(letters[q]) for q in assign], bool).reshape(n)   # 전사가 부호인 상자는 글자끼리 견주지 않음 — `부호곁글자`
    다름 = ~같음 & ~부호짝
    N = len(letters)
    # 열마다 일치 — 열이 통째로 어긋나면 외딴 '다름' 이 줄줄이 생긴다. 진짜 오타는 한 열에 한두 개라 문턱에 안 걸린다.
    열 = list(r["열"]) if r.get("열") is not None else [b[0] for b in boxes]   # 검출기 짝은 열 열쇠를 따로 줌
    열일치 = {}
    for x in set(열):
        js = [j for j in range(n) if 열[j] == x and 아는[j] and not 부호짝[j]]
        열일치[x] = (sum(bool(같음[j]) for j in js) / len(js)) if len(js) >= 5 else 1.0
    흔들린열 = {x for x, v in 열일치.items() if v < 열문턱}

    def 맞음(i, kk):                              # 상자 i 를 모델이 읽은 것이 전사 글자 kk 와 같은가(자모로 — 완성형 · 첫가끝 섞여도)
        return (0 <= kk < N and rL[kk] >= 0 and rV[kk] >= 0 and rT[kk] >= 0
                and kL[i] == rL[kk] and kV[i] == rV[kk] and kT[i] == rT[kk])

    후보 = []

    높이 = np.array([b[3] - b[1] for b in boxes], dtype=float)
    열높이 = {x: float(np.median([높이[j] for j in range(n) if 열[j] == x])) for x in set(열)}

    def 높이비(j):                                # 상자 높이 ÷ 그 열의 가운데 높이 — 잘못 자른 칸은 1 에서 멀다
        return float(높이[j] / max(1.0, 열높이[열[j]]))

    def 넣기(갈래, i, 점수):
        이웃 = [높이비(j) for j in (i - 1, i + 1) if 0 <= j < n and 열[j] == 열[i]]
        후보.append(dict(갈래=갈래, 번호=int(assign[i]), 상자번호=int(i), 전사=letters[assign[i]],
                         스캔=스캔[i], 전사확률=float(전사확률[i]), 확신=float(확신[i]), 점수=float(점수),
                         높이비=높이비(i), 이웃높이비=이웃))

    빈종성 = mdl.iT.get("", -1)

    def 받침잘림(j):
        kk = assign[j]
        return (kL[j] == rL[kk] and kV[j] == rV[kk] and rT[kk] != 빈종성 and kT[j] == 빈종성
                and 높이비(j) < 받침잘림높이)

    넘김기억 = {}

    def 받침넘어감(j):
        """받침만 빠진 칸 — 아래 칸으로 넘어간 받침을 되찾으면 전사 글자로 읽히고 아래 칸도 그대로 맞는가."""
        if j in 넘김기억:
            return 넘김기억[j]
        넘김기억[j] = False
        kk = assign[j]
        if not (받침넘김몫 and kL[j] == rL[kk] and kV[j] == rV[kk] and rT[kk] != 빈종성 and kT[j] == 빈종성):
            return False
        뒤 = j + 1 if j + 1 < n and 열[j + 1] == 열[j] else None
        if 뒤 is not None and not 같음[뒤]:
            return False
        x0, y0, x1, y1 = boxes[j][:4]
        시험 = []
        for f in 받침넘김몫:
            d = int(round(f * 열높이[열[j]]))
            if 뒤 is not None:
                if boxes[뒤][3] - (boxes[뒤][1] + d) < 0.5 * 열높이[열[j]]:
                    break
                시험.append((boxes[뒤][0], boxes[뒤][1] + d, boxes[뒤][2], boxes[뒤][3]))
            시험.insert(len(시험) - (뒤 is not None), (x0, y0, x1, min(np.asarray(geo["image"]).shape[0], y1 + d)))
        if not 시험:
            return False
        tL, tV, tT = 확률읽기(mdl, geo["image"], align._맞춤상자(align.잉크판(geo), 시험, geo))
        걸음 = 2 if 뒤 is not None else 1
        for q in range(0, len(시험), 걸음):
            if not (tL[q].argmax() == rL[kk] and tV[q].argmax() == rV[kk] and tT[q].argmax() == rT[kk]):
                continue
            if 뒤 is not None:
                k2 = assign[뒤]
                if not (tL[q + 1].argmax() == rL[k2] and tV[q + 1].argmax() == rV[k2] and tT[q + 1].argmax() == rT[k2]):
                    continue
            넘김기억[j] = True
            break
        return 넘김기억[j]

    def 바뀜인가(j, 엄격=1.0):
        return (아는[j] and not 글자들[assign[j]][3] and 전사확률[j] < P_TR_MAX * 엄격
                and (확신[j] >= TOP_MIN or (확신완화 and 전사확률[j] < 확신완화[0] and 확신[j] >= 확신완화[1]))
                and 열[j] not in 흔들린열 and not 받침잘림(j) and not 받침넘어감(j))

    i = 0
    while i < n:                                  # 읽는 차례로 '다름' 이 이어진 덩이마다(열을 넘어가도 이어 봄 — 밀림은 열을 넘는다)
        if not 다름[i]:
            i += 1; continue
        e = i
        while e + 1 < n and (다름[e + 1] or (부호짝[e + 1] and not 같음[e + 1] and e + 2 < n and 다름[e + 2])):
            e += 1                                # 낀 부호는 건너 이음(밀림)
        덩이 = [j for j in range(i, e + 1) if 다름[j]]
        if (BATCHIM_MOVE and len(덩이) == 2 and assign[e] == assign[i] + 1 and 아는[i] and 아는[e]
                and 받침옮긴짝(letters[assign[i]] + letters[assign[e]], 스캔[i] + 스캔[e])):
            for j in 덩이:
                if 바뀜인가(j):
                    넣기("바뀜", j, np.log(읽음확률[j]) - np.log(max(전사확률[j], 1e-12)))
                    후보[-1]["받침옮김"] = True
            i = e + 1
            continue
        if len(덩이) == 1:
            if 글자들[assign[i]][3]:
                pass                              # {{SIC}} · {{복원}} 안 — 이미 표시됨
            elif not 아는[i]:
                if 확신[i] >= TOP_MIN and 열[i] not in 흔들린열:
                    넣기("모르는자모", i, 0.0)
            elif 바뀜인가(i):
                넣기("바뀜", i, np.log(읽음확률[i]) - np.log(max(전사확률[i], 1e-12)))
            i = e + 1
            continue
        # 상자마다 '몇 칸 옮기면 맞나'(가까운 것부터, 못 맞추면 None)
        옮김 = {j: next((d for d in (-1, 1, -2, 2, -3, 3) if 맞음(j, assign[j] + d)), None) for j in 덩이}
        if sum(d is not None for d in 옮김.values()) >= 2:
            # 밀림 — 옮김 값이 바뀌는 자리마다 '빠짐 · 더들어감' 하나. 상자가 전사의 앞 글자를 보이면(옮김 < 0)
            # 스캔에 글자가 더 있고(전사문에서 빠짐), 뒤 글자를 보이면 전사문에 글자가 더 들어간 것
            지금, 틈 = 0, i
            사건 = []
            for j in 덩이:
                d = 옮김[j]
                if d is None:
                    continue
                if d != 지금:
                    사건.append(j)
                    넣기("빠짐" if d < 지금 else "더들어감", 틈, abs(d - 지금))
                    후보[-1]["끝번호"] = int(assign[j])
                    후보[-1]["칸"] = abs(d - 지금)
                    지금 = d
                틈 = j + 1
            # 어디에도 안 맞는 상자 중 밀림 자리에서 먼 것만 낱글자로(두 글자가 한 칸에 든 자리는 사건 곁에 있다)
            for j in 덩이:
                if 옮김[j] is None and all(abs(j - q) > 2 for q in 사건) and 바뀜인가(j, 0.2) and 확신[j] >= 덩이확신:
                    넣기("바뀜", j, np.log(읽음확률[j]) - np.log(max(전사확률[j], 1e-12)))
                    후보[-1]["붙음"] = True
        else:
            # 옮겨도 안 맞으면 하나하나 — 아주 자신 있게 다를 때만(오타가 붙어 있을 수도)
            for j in 덩이:
                if 바뀜인가(j, 0.2) and 확신[j] >= 덩이확신:
                    넣기("바뀜", j, np.log(읽음확률[j]) - np.log(max(전사확률[j], 1e-12)))
                    후보[-1]["붙음"] = True
        i = e + 1

    맞은 = {int(assign[j]) for j in np.flatnonzero(같음)}
    곁맞음 = lambda q: not 0 <= q < N or q in 맞은 or 못읽는부호(letters[q])
    빠진곁 = [dict(번호=int(assign[j]), 상자번호=j, 스캔=스캔[j], 확신=float(확신[j])) for j in np.flatnonzero(부호짝).tolist()
              if 확신[j] >= 부호곁확신 and 곁맞음(assign[j] - 1) and 곁맞음(assign[j] + 1) and 열[j] not in 흔들린열 and not 글자들[assign[j]][3] and 온글자인가(스캔[j])]
    차례 = {"바뀜": 0, "모르는자모": 1, "깨진글자": 1, "빠짐": 2, "더들어감": 2}
    후보.sort(key=lambda c: (차례[c["갈래"]], -c["점수"]))
    일치 = r["일치"]
    열순서 = {x: i for i, x in enumerate(sorted(set(열)))}
    열진단 = []
    기하열 = {c[0]: i for i, c in enumerate(geo["crop_cols"])}
    for x in sorted(set(열)):
        js = [j for j in range(n) if 열[j] == x]
        알려진 = [j for j in js if 아는[j]]
        맞은 = sum(bool(같음[j]) for j in 알려진)
        열진단.append(dict(
            번호=열순서[x], x=int(x), 상자수=len(js), 알려진수=len(알려진),
            맞은수=맞은, 일치율=(맞은 / len(알려진) if 알려진 else None),
            첫상자=int(min(js)), 마지막상자=int(max(js)),
            상자범위=[int(min(boxes[j][0] for j in js)), int(max(boxes[j][2] for j in js)),
                      int(min(boxes[j][1] for j in js)), int(max(boxes[j][3] for j in js))],
            예상칸=(int(geo["est"][기하열[x]]) if x in 기하열 else None),
            흔들림=x in 흔들린열))
    상자진단 = []
    for i, b in enumerate(boxes):
        kk = int(assign[i])
        상자진단.append(dict(
            번호=i, 열=열순서[열[i]], 좌표=[int(v) for v in b],
            전사번호=kk, 전사=letters[kk], 스캔=스캔[i], 같음=bool(같음[i]),
            전사확률=float(전사확률[i]), 확신=float(확신[i]),
            읽음확률=float(읽음확률[i]), 높이비=높이비(i)))
    # 흔들린 열의 전사문 구간(화면의 '뺀 열' 목록 · 빗금) — 읽는 차례로 단 · 열을 세고, 이웃한 흔들린 열은 한 덩이로
    단번호, 열차례 = [0] * n, [1] * n
    for j in range(1, n):
        새단 = 열[j] > 열[j - 1]                  # 오른쪽으로 되돌아가면 다음 단
        단번호[j] = 단번호[j - 1] + 새단
        열차례[j] = 1 if 새단 else 열차례[j - 1] + (열[j] != 열[j - 1])
    if r.get("열차례"):                          # 전사문 차례로 늘어놓은 조각 — 종이의 열 번호로
        단번호, 열차례 = [0] * n, list(r["열차례"])
    두단 = n > 0 and geo.get("단") == 2 and 단번호[-1] == 1
    뺀열 = []
    j = 0
    while j < n:
        if 열[j] not in 흔들린열:
            j += 1; continue
        e = j
        while e + 1 < n and 열[e + 1] in 흔들린열 and 단번호[e + 1] == 단번호[j]:
            e += 1
        k0, k1 = min(assign[j:e + 1]), max(assign[j:e + 1])
        글 = [g[0] for g in 글자들[k0:k1 + 1]]
        뺀열.append(dict(시작=int(글자들[k0][1]), 끝=int(글자들[k1][2]), 차례=min(열차례[j:e + 1]), 끝차례=max(열차례[j:e + 1]),
                         단=("윗단", "아랫단")[단번호[j]] if 두단 else None,
                         앞="".join(글[:4] if len(글) > 8 else 글), 뒤="".join(글[-4:]) if len(글) > 8 else "",
                         글자수=len(글)))
        j = e + 1
    # 상자를 못 받은 전사 글자 덩이(읽기 정렬에서 못 찾은 열 등)도 '뺀 열' 로 — 확인 안 한 글자가 말없이 남지 않게
    상자자리 = {int(k): j for j, k in enumerate(assign)}
    짧은뺀열 = []                                # 상자없음최소 밑의 짧은 덩이 — 고르기에는 안 쓰고 끝에 목록에만(`_한쪽본`)
    k = 0
    while k < N:
        if k in 상자자리:
            k += 1; continue
        e = k
        while e + 1 < N and e + 1 not in 상자자리:
            e += 1
        if not any(g["시작"] <= 글자들[k][1] < g["끝"] for g in 뺀열):
            앞상자 = 상자자리.get(k - 1, 상자자리.get(e + 1, 0))
            뒤상자 = 상자자리.get(e + 1, 앞상자)
            글 = [g[0] for g in 글자들[k:e + 1]]
            g = dict(시작=int(글자들[k][1]), 끝=int(글자들[e][2]), 차례=열차례[앞상자] if n else 1,
                     끝차례=max(열차례[앞상자], 열차례[뒤상자]) if n else 1,
                     단=("윗단", "아랫단")[단번호[앞상자]] if 두단 else None,
                     앞="".join(글[:4] if len(글) > 8 else 글), 뒤="".join(글[-4:]) if len(글) > 8 else "",
                     글자수=len(글), 상자없음=True, _번호=(k, e))
            if e - k + 1 >= 상자없음최소:
                g.pop("_번호"); 뺀열.append(g)
            elif not all(unicodedata.category(letters[j][:1] or "x").startswith("P") for j in range(k, e + 1)):
                짧은뺀열.append(g)                  # 문장부호만인 덩이는 볼 것이 아님(맞댐도 맞댄 것으로)
        k = e + 1
    뺀열.sort(key=lambda g: g["시작"])
    # 맞댐 = 상자와 짝지어 맞대 본 전사 글자의 몫(흔들린 열 · 상자 없는 글자는 뺌 · 상자 없는 문장부호는 볼 것이 아니라 맞댄 것으로) — 화면의 '글자 n% 맞대 봄'
    부호 = [k for k in range(N) if k not in 상자자리 and unicodedata.category(letters[k][:1] or 'x').startswith('P')]
    맞댐 = (sum(1 for k, j in 상자자리.items() if 열[j] not in 흔들린열) + len(부호)) / max(1, N)
    못본 = sum(1 for k in range(N) if k not in 상자자리) - len(부호)
    부호집 = set(부호)
    덜본 = [k for k in range(N) if (k not in 상자자리 and k not in 부호집) or (k in 상자자리 and 열[상자자리[k]] in 흔들린열)]
    불일치구간 = []
    i = 0
    while i < n:
        if 같음[i]:
            i += 1
            continue
        e = i
        while e + 1 < n and not 같음[e + 1]:
            e += 1
        불일치구간.append(dict(상자시작=i, 상자끝=e, 전사시작=int(assign[i]), 전사끝=int(assign[e]),
                              전사="".join(letters[assign[i]:assign[e] + 1]),
                              스캔="".join(스캔[i:e + 1]), 길이=e - i + 1))
        i = e + 1
    return dict(사유=None, 일치=일치, 상자=boxes, assign=list(assign), 후보=후보, 부호곁=빠진곁, 흔들림=bool(일치 is not None and 일치 < 일치문턱),
                흔들린열=len(흔들린열), 뺀열=뺀열, 열수=len(열일치), 맞댐=맞댐, 상자없는글자=못본,
                _덜본=덜본, _같은번호={int(assign[i]) for i in range(n) if 같음[i]}, _짧은뺀열=짧은뺀열,
                글자수=len(letters), 스캔글자=스캔, 이미지=geo["image"],
                진단=dict(전사글자=letters, 상자=상자진단, 열=열진단, 불일치구간=불일치구간,
                          기하=dict(열=geo.get("cols"), 상자열=geo.get("crop_cols"), 구간=geo.get("spans"),
                                    예상칸=geo.get("est"), 자간=geo.get("pitch"), 기본자간=geo.get("xpitch"),
                                    단=geo.get("단"), 가장자리=geo.get("가장자리"))))


# ── 보여 줄 그림 ─────────────────────────────────────────────────────
조각앞뒤 = 2          # 후보 그림에 같이 오릴 앞뒤 글자 수(빠짐 · 더들어감은 하나 더)


def 조각그림(im, boxes, i, 앞뒤=조각앞뒤, 높이=None):
    """상자 i 와 같은 열(x 가 겹침)의 앞뒤 글자까지 오려, 그 상자에 빨간 테를 두른 PNG(data: 주소)."""
    b = boxes[i]
    같은열 = lambda c: min(c[2], b[2]) - max(c[0], b[0]) >= 0.4 * min(c[2] - c[0], b[2] - b[0])
    j0 = i
    while j0 > 0 and i - j0 < 앞뒤 and 같은열(boxes[j0 - 1]) and boxes[j0 - 1][1] < boxes[j0][1]:
        j0 -= 1
    j1 = i
    while j1 + 1 < len(boxes) and j1 - i < 앞뒤 and 같은열(boxes[j1 + 1]) and boxes[j1 + 1][1] > boxes[j1][1]:
        j1 += 1
    pad = 6
    x0 = max(0, min(boxes[k][0] for k in range(j0, j1 + 1)) - pad)
    x1 = min(im.size[0], max(boxes[k][2] for k in range(j0, j1 + 1)) + pad)
    y0, y1 = max(0, boxes[j0][1] - pad), min(im.size[1], boxes[j1][3] + pad)
    g = im.crop((x0, y0, x1, y1)).convert("RGB")
    d = ImageDraw.Draw(g)
    d.rectangle((b[0] - x0 - 2, b[1] - y0 - 1, b[2] - x0 + 1, b[3] - y0), outline=(220, 30, 30), width=3)
    if 높이:
        g = g.resize((max(1, round(g.size[0] * 높이 / g.size[1])), 높이), Image.LANCZOS)
    buf = io.BytesIO()
    g.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# ── 깨진 글자 — 스캔 없이 전사문만 보고 ───────────────────────────────
def 깨짐(c):
    """
    성한 글자가 아니면 그 까닭, 성하면 None (예: `괌ᅟᅡᆫ` · `ᄃힺ` · `{[du|`). 맞대기가 흔들린 쪽에서도 잡힌다.
    """
    if c in ("ㅣ", "○", "〇"):
        return None
    if re.search(r"[{}\[\]|=<>]", c):
        return "틀 찌꺼기"
    o = [ord(x) for x in c]
    if any(0xA960 <= x <= 0xA97F or 0xD7B0 <= x <= 0xD7FF for x in o):
        return "확장 자모"
    if len(c) == 1:
        if 0x1100 <= o[0] <= 0x11FF or 0x3130 <= o[0] <= 0x318F:
            return "홀로 선 자모"
        return None                               # 완성형 · 한자 · 문장부호는 보지 않는다
    if 0xAC00 <= o[0] <= 0xD7A3:
        return "완성형 뒤에 자모"
    L = [x for x in o if 0x1100 <= x <= 0x115F]
    V = [x for x in o if 0x1160 <= x <= 0x11A7]
    T = [x for x in o if 0x11A8 <= x <= 0x11FF]
    if len(L) != 1 or len(V) != 1 or len(T) > 1:
        return "자모 수가 이상함"
    if L[0] == 0x115F or V[0] == 0x1160:
        return "채움 문자"
    if o != sorted(o, key=lambda x: 0 if x < 0x1160 else (1 if x < 0x11A8 else 2)):
        return "자모 차례"
    return None


낱갈래 = ("바뀜", "모르는자모")


def 흔들어읽기(mdl, r, 낱):
    """낱글자 후보마다 — 상자를 위아래 · 좌우로 옮기고 줄이고 늘려(`흔들폭`) 읽어도 모두 같은 글자이고 전사 글자 확률이 낮은가."""
    움직임 = [(0, 0, 0, 0)] + [v for d in 흔들폭 for v in ((0, -d, 0, -d), (0, d, 0, d), (-d, 0, -d, 0), (d, 0, d, 0), (d, d, -d, -d), (-d, -d, d, d))]
    W, H = r["이미지"].size
    칸 = []
    for c in 낱:
        x0, y0, x1, y1 = r["상자"][c["상자번호"]][:4]
        w, h = x1 - x0, y1 - y0
        칸 += [(max(0, int(round(x0 + a * w))), max(0, int(round(y0 + b * h))), min(W, int(round(x1 + e * w))), min(H, int(round(y1 + f * h))))
              for a, b, e, f in 움직임]
    sL, sV, sT = 확률읽기(mdl, r["이미지"], 칸)
    rL, rV, rT = mdl.codes([c["전사"] for c in 낱], decompose)
    답 = []
    for z, c in enumerate(낱):
        아는 = min(rL[z], rV[z], rT[z]) >= 0
        답.append(all(unicodedata.normalize("NFC", mdl.letter(sL[o].argmax(), sV[o].argmax(), sT[o].argmax())) == c["스캔"]
                     and not (아는 and sL[o, rL[z]] * sV[o, rV[z]] * sT[o, rT[z]] >= P_TR_MAX)
                     for o in range(z * len(움직임), (z + 1) * len(움직임))))
    return 답


# ── 한 쪽 ────────────────────────────────────────────────────────────
기본기하 = ("검출기", "읽기")   # 자르기 후보 — 앞 것이 잘 맞으면(`다시볼일치`) 뒤 것은 제외 열 · 후보가 남을 때만


def _한번(mdl, slug, ip, raw, 제목, 경계, 기하들, 큰빼기=None, 설정=None, 윗주=False):
    """
    자르기 후보(기하들)를 차례로 맞대 보고 전사문과 가장 잘 맞는 것 → (결과, 글자들).
    "검출기" = 글자 검출기의 상자를 전사문과 편집 거리로 짝지음(`검출기기하` · `검출기짝`) — `대조.검출기` 가 있을 때만.
             덜 맞거나 뺀 열이 남으면 읽은 줄을 전사문 차례로 늘어놓고 한 번 더("검출기차례" · `차례맞춘기하`).
    "읽기" = 읽는 기하(열 찾기 · 자간)로 전사 글자 수만큼 자름.
    일치가 `다시볼일치` 에 닿으면 그만 — "읽기" 는 흔들린 열 · 뺀 열 · 후보가 남았으면 그래도 해 봄.
    큰빼기 = 큰 활자 틀(`{{더크게|…}}` 책 이름) 안 글자를 빼고 맞대기. None 이면 일치가 모자라고 큰 활자 틀이 있을 때만 빼고도 해 봄.
             "부호" = 부호(`부호인가`)를 빼고 맞대기. None 이면 일치가 모자라거나 뺀 열이 남고 부호가 있을 때만(`부호빼기`).
    """
    if 제목 is None and 아는문헌(slug):
        제목 = corpus.heading_printed(slug)
    시도 = [제목] if 제목 is not None else [False, True]
    best = None
    본 = None                                  # 늘어놓지 않은 것 가운데 가장 나은 결과 — 더 해 볼지는 이것으로 정함
    확인모음 = {}                              # 전사 글자들(제목 · 큰빼기 갈래마다) → 어느 시도에선가 모델이 같게 읽은 글자 번호
    만든 = {}
    시도기록 = []

    def 기하요약(g):
        return dict(열수=len(g.get("cols", [])), 단=g.get("단"),
                    자간=g.get("pitch"), 기본자간=g.get("xpitch"),
                    예상칸=g.get("est"), 열=g.get("cols"),
                    상자열=g.get("crop_cols"), 구간=g.get("spans"))
    큰있음 = any(re.search(r"\{\{\s*" + 이름 + r"\s*\|", raw) for 이름 in 큰틀)
    부호있음 = any(부호인가(g[0]) for g in _인쇄글자(raw, False, False, 윗주))
    for 빼기 in (False, True, "부호") if 큰빼기 is None else (큰빼기,):
        잘맞음 = 본 and (본.get("일치") or 0) >= 다시볼일치
        if 빼기 is True and 큰빼기 is None and (not 큰있음 or 잘맞음):
            continue                              # 큰 활자 틀이 없거나 이미 잘 맞음
        if 빼기 == "부호" and 큰빼기 is None and (not 부호있음 or not 부호빼기
                                                 or (잘맞음 and not (본.get("흔들린열") or 본.get("뺀열")))):
            continue                              # 부호가 없거나 이미 잘 맞음 — 부호가 칸을 안 차지하는 판(권점 ｡ · 글자 옆 괄호)
        for 판 in 기하들:
            if 본 and (본.get("일치") or 0) >= 다시볼일치:
                if 판 == "읽기" and not (본.get("흔들린열") or 본.get("뺀열") or READ_RETRY and 본.get("후보")):
                    continue
                if 판 == "검출기" and not (본.get("흔들린열") or 본.get("뺀열")):
                    continue
            if 판 not in 만든:
                만든[판] = (검출기기하(mdl, ip) if 판 == "검출기" else
                           기하(slug, ip, True, 설정=설정, 간격=검출간격((만든.get("검출기") or {}).get("검출줄"))))
            geo = 만든[판]
            if geo is None:
                continue
            이전 = None
            for kh in 시도:
                글자들 = list(_인쇄글자(raw, kh, 빼기, 윗주))
                if 이전 is not None and len(글자들) == 이전:
                    continue                      # 제목이 없는 쪽 — 같은 것을 두 번 할 까닭이 없다
                이전 = len(글자들)
                r = 맞대기(mdl, geo, 글자들, 경계=경계, 짝=검출기짝(mdl, geo, 글자들) if 판 == "검출기" else None)
                낸 = [(판, geo, r)]
                if 본 is None or (r.get("일치") or -1) > (본.get("일치") or -1):
                    본 = r
                if (판 == "검출기" and 차례맞춤 and not r.get("사유")
                        and ((r.get("일치") or 0) < 다시볼일치 or r.get("흔들린열") or r.get("뺀열"))):
                    g2 = 차례맞춘기하(geo, 글자들)
                    r2 = 맞대기(mdl, g2, 글자들, 경계=경계, 짝=검출기짝(mdl, g2, 글자들)) if g2 else {}
                    if (r2.get("일치") or 0) > (r.get("일치") or 0) + 차례얻음:
                        r2["차례다름"] = g2["차례다름"]; r2["_차례줄"] = g2["검출줄"]
                        낸.append(("검출기차례", g2, r2))
                for 이름, g, r in 낸:
                    r["기하"], r["제목"], r["큰빼기"], r["부호빼기"] = 이름, kh, 빼기 is True, 빼기 == "부호"
                    시도기록.append(dict(기하=이름, 제목=kh, 큰빼기=빼기, 경계=경계,
                                      전사글자수=len(글자들), 일치=r.get("일치"),
                                      사유=r.get("사유"), 후보수=len(r.get("후보", [])),
                                      상세=기하요약(g)))
                    확인모음.setdefault(tuple(g[0] for g in 글자들), set()).update(r.get("_같은번호", ()))
                    if best is None or (r.get("일치") or -1) > (best[0].get("일치") or -1):
                        best = (r, 글자들)
    if best is None:
        return dict(사유="원문 이미지에서 열을 못 찾았습니다"), []
    best[0]["시도기록"] = 시도기록
    best[0]["_검출줄"] = (만든.get("검출기") or {}).get("검출줄")
    best[0]["_원상자"] = (만든.get("검출기") or {}).get("원상자")
    best[0]["_다른확인"] = 확인모음.get(tuple(g[0] for g in best[1]), set())   # 다른 자르기에서 모델이 전사와 같게 읽은 글자 번호
    return best


# 자르기를 다 고른 뒤 — 못 맞댄 글자 자리를 한 번 더 잘라 읽어 모델이 전사와 같게 읽으면 맞대 본 것으로(후보는 안 바꿈). False = 끔
빈자리읽기 = os.environ.get("OCR_빈자리읽기", "1") != "0"


def 빈자리확인(mdl, r, 글자들, 덜본):
    """상자 없는 글자 덩이(k..e)마다 — 앞 · 뒤 칸이 같은 열이면 ① 그 사이 틈을 글자 수만큼 갈라 ② 틈이 없고 두 글자 이하면
    앞(또는 뒤) 칸을 글자 수 + 1 로 갈라, 열 끝이면 ③ 앞 칸 바로 아래 · 뒤 칸 바로 위를 같은 크기로 읽어
    모델이 전사 글자와 같게 읽은 번호들. 흔들린 열 글자(상자는 있음)는 안 봄."""
    상자, assign = r.get("상자") or [], r.get("assign") or []
    im = r.get("이미지")
    if not 상자 or im is None:
        return []
    자리 = {int(k): j for j, k in enumerate(assign)}
    없음 = sorted(k for k in 덜본 if k not in 자리)
    if not 없음:
        return []
    T = [g[0] for g in 글자들]
    H = im.size[1] if hasattr(im, "size") and not isinstance(im, np.ndarray) else np.asarray(im).shape[0]
    같은열 = lambda a, b: min(a[2], b[2]) - max(a[0], b[0]) > 0.5 * min(a[2] - a[0], b[2] - b[0])
    시도 = []                                       # (칸들, 맞출 전사 번호들)
    i = 0
    while i < len(없음):
        k = e = 없음[i]
        while i + 1 < len(없음) and 없음[i + 1] == e + 1:
            i += 1; e = 없음[i]
        i += 1
        m = e - k + 1
        if m > 3:
            continue
        P = 상자[자리[k - 1]] if k - 1 in 자리 else None
        Q = 상자[자리[e + 1]] if e + 1 in 자리 else None
        if P is not None and Q is not None and 같은열(P, Q) and Q[1] >= P[1]:
            h = ((P[3] - P[1]) + (Q[3] - Q[1])) / 2
            x0, x1 = min(P[0], Q[0]), max(P[2], Q[2])
            틈 = Q[1] - P[3]
            if 틈 >= 0.5 * h * m:
                d = 틈 / m
                시도.append(([(x0, int(P[3] + j * d), x1, int(P[3] + (j + 1) * d)) for j in range(m)], list(range(k, e + 1))))
            elif m <= 2:                            # 틈이 없으면 앞(또는 뒤) 칸이 글자 m + 1 개를 덮었다고 보고 고르게 가름
                for B, 앞 in ((P, True), (Q, False)):
                    d = (B[3] - B[1]) / (m + 1)
                    시도.append(([(B[0], int(B[1] + j * d), B[2], int(B[1] + (j + 1) * d)) for j in range(m + 1)],
                               list(range(k - 1, e + 1)) if 앞 else list(range(k, e + 2))))
        else:
            if P is not None:
                h = P[3] - P[1]
                if P[3] + h * m <= H:
                    시도.append(([(P[0], P[3] + j * h, P[2], P[3] + (j + 1) * h) for j in range(m)], list(range(k, e + 1))))
            if Q is not None:
                h = Q[3] - Q[1]
                if Q[1] - h * m >= 0:
                    시도.append(([(Q[0], Q[1] - (m - j) * h, Q[2], Q[1] - (m - j - 1) * h) for j in range(m)], list(range(k, e + 1))))
    if not 시도:
        return []
    칸 = [tuple(int(v) for v in b) for c, _ in 시도 for b in c]
    sL, sV, sT = 확률읽기(mdl, im, 칸)
    rL, rV, rT = mdl.codes(T, decompose)
    된 = set(); o = 0
    for c, ks in 시도:
        ok = all(rL[kk] >= 0 and sL[o + j].argmax() == rL[kk] and sV[o + j].argmax() == rV[kk] and sT[o + j].argmax() == rT[kk]
                 for j, kk in enumerate(ks))
        if ok:
            된.update(kk for kk in ks if kk not in 자리)
        o += len(c)
    return sorted(된)


방점글자 = {"〮": 1, "〯": 2}
방점표시 = ("", "〮", "〯")
방점덩이 = 4          # 검출기 읽기와 전사가 이만큼 넘게 이어 맞은 덩이 안의 음절만(맞대기 어긋남이 방점 헛경보가 되지 않게)
방점확신 = float(os.environ.get("OCR_대조방점확신", "0.6"))   # 모델 방점 확률(최대 0.97 남짓)이 이 밑이면 안 냄


def 방점번호로(r, 온글자):
    """방점을 빼고 맞댄 결과의 글자 번호를 방점까지 센 번호(`인쇄글자` 와 같음)로 되돌림 — 응답 · 검토도구가 그 번호를 씀."""
    새 = [k for k, g in enumerate(온글자) if g[0] not in 방점글자]
    if len(새) == len(온글자):
        return
    새.append(len(온글자))                          # '누락' 은 글자들 끝(다음 글자 없음)을 가리킬 수 있음
    r["assign"] = [새[k] for k in r.get("assign", [])]
    for c in r.get("후보", []):
        for 이름 in ("번호", "끝번호"):
            if 이름 in c:
                c[이름] = 새[c[이름]]
    진 = r.get("진단") or {}
    if 진:
        진["전사글자"] = [g[0] for g in 온글자]
        for b in 진.get("상자", []):
            b["전사번호"] = 새[b["전사번호"]]
        for z in 진.get("불일치구간", []):
            z["전사시작"], z["전사끝"] = 새[z["전사시작"]], 새[z["전사끝"]]
    r["글자수"] = len(온글자)


def 방점후보(mdl, ip, 글자들, 그림=True):
    """`방점대조` 의 후보만."""
    return 방점대조(mdl, ip, 글자들, 그림)[0]


def 방점대조(mdl, ip, 글자들, 그림=True, 줄=None):
    """방점 머리가 있는 모델(중세) — 검출기 길(`검출기`)로 읽은 글자를 전사(방점째)와 맞대 음절마다 방점을 견줌 → (후보, 견준 방점 글자 번호들).
    후보: 같게 읽은 한글 음절의 방점이 전사와 다름. 범위는 음절 + 뒤의 방점 글자(있으면) · 스캔 = 전사 음절 + 모델 방점.
    견준 방점: 후보로 낸 것 + 모델도 같은 방점으로 본 것(글자를 달리 읽었어도 같은 자리면). 다른데 못 미더워 안 낸 것은 안 넣음.
    모델에 방점이 없거나 검출기가 없으면 ([], None). 줄 = 전사문 차례로 늘어놓은 검출기 줄(있으면 그것으로)."""
    if 검출기 is None or getattr(mdl, "방점있음", False) is not True:
        return [], None
    import difflib
    im = (ip if isinstance(ip, Image.Image) else Image.open(ip)).convert("L")
    줄 = 줄 or 검출기(mdl, im) or []
    R = [c for z in 줄 for c in z[0]]
    B = [tuple(int(v) for v in b[:4]) for z in 줄 for b in z[2]]
    if not R:
        return [], set()
    bj, bp = mdl.방점(im, B, 확신=True)
    한자 = lambda c: len(c) == 1 and (0x3400 <= ord(c) <= 0x9FFF or 0xF900 <= ord(c) <= 0xFAFF or ord(c) >= 0x20000)
    열쇠 = lambda c: unicodedata.normalize("NFC", c) if 한자(c) else "".join(decompose(c))
    T = [k for k, g in enumerate(글자들) if g[0] not in 방점글자]
    sm = difflib.SequenceMatcher(None, [열쇠(c) for c in R], [열쇠(글자들[k][0]) for k in T], autojunk=False)
    out, 견줌 = [], set()
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if a1 - a0 != b1 - b0:
            continue
        for j in range(a1 - a0):
            i, k = a0 + j, T[b0 + j]
            c, g = 글자들[k][0], 글자들[k]
            L, V, _ = decompose(c)
            if g[3] or 한자(c) or not (L and V):
                continue
            뒤 = k + 1 if k + 1 < len(글자들) and 글자들[k + 1][0] in 방점글자 else None
            전, 스 = 방점글자[글자들[뒤][0]] if 뒤 is not None else 0, int(bj[i])
            if 전 == 스:
                if 뒤 is not None:
                    견줌.add(뒤)
                continue
            if tag != "equal" or a1 - a0 <= 방점덩이 or float(bp[i]) < 방점확신:
                continue
            if 뒤 is not None:
                견줌.add(뒤)
            끝 = 뒤 if 뒤 is not None else k
            d = dict(갈래="방점", 번호=k, 끝번호=끝, 상자번호=-1, 누락상자=list(B[i]),
                     전사="".join(x[0] for x in 글자들[k:끝 + 1]), 스캔=c + 방점표시[스],
                     전사확률=float(1 - bp[i]), 확신=float(bp[i]), 점수=float(bp[i]), 합의=True)
            if 그림:
                d["그림"] = 조각그림(im, B, i)
            out.append(d)
    return out, 견줌


def 방점맞댐(r, 글자들, raw, 견줌):
    """견준 방점을 `맞댐` 에 넣고(글자 + 방점 가운데 맞대 본 몫) 못 견준 방점은 그 음절과 함께 '뺀 열' 짧은 덩이(빗금)로.
    견줌 None(방점을 못 읽는 모델) — 맞댐은 글자만의 몫 그대로 · 방점본 None."""
    방 = [k for k, g in enumerate(글자들) if g[0] in 방점글자]
    r["방점수"], r["방점본"] = len(방), None if 견줌 is None else len(견줌)
    for g in r.get("뺀열", []):                     # 빗금이 음절과 그 방점 사이를 끊지 않게
        while raw[g["끝"]:g["끝"] + 1] in ("〮", "〯"):
            g["끝"] += 1
    if not 방 or 견줌 is None:
        return
    if r.get("맞댐") is not None:
        r["맞댐"] = min(1.0, (r["맞댐"] * (len(글자들) - len(방)) + len(견줌)) / len(글자들))
    자리 = {k: j for j, k in enumerate(r.get("assign", []))}
    for k in 방:
        if k in 견줌 or any(g["시작"] < 글자들[k][2] and 글자들[k][1] <= g["끝"] for g in r["뺀열"]):
            continue                               # 못 맞댄 글자의 방점은 그 덩이가 이미 알림
        앞 = k - 1 if k and 글자들[k - 1][2] == 글자들[k][1] else k
        열 = next((g for g in (r.get("진단") or {}).get("상자", [])[자리[앞]:자리[앞] + 1]), None) if 앞 in 자리 else None
        차례 = 열["열"] + 1 if 열 else 1
        r["뺀열"].append(dict(시작=int(글자들[앞][1]), 끝=int(글자들[k][2]), 차례=차례, 끝차례=차례, 단=None,
                             앞="".join(g[0] for g in 글자들[앞:k + 1]), 뒤="", 글자수=1, 상자없음=True, 방점=True))
    r["뺀열"].sort(key=lambda g: g["시작"])


def _한쪽본(mdl, slug, ip, raw, 제목=None, 그림=True, 경계=False, 기하들=기본기하, 합의=True, 밀림=False, 깨진=False,
         설정=None, 누락=True, 윗주=False, 방점=True, 띄움=False, 서식망=None, 서식그림=None):
    """
    위키 원문(편집 상자의 본문) 한 쪽을 그 쪽 스캔과 맞댄다.
    방점 = 방점 머리가 있는 모델(중세)이면 방점이 다른 음절도 낸다(`방점후보`).
    제목 = 편·장 제목이 종이에 인쇄되는가. None 이면 아는 문헌은 그 설정, 모르는 문헌은 둘 다 해 보고 잘 맞는 쪽.
    합의 = '글자가 다름 · 모르는 자모' 를 상자를 조금 움직여 다시 읽어 확인(`c["합의"]` · `흔들어읽기`) — 쪽이 흔들렸으면 모두 False.
    밀림 = '빠짐 · 더 들어감' 도 낼까 — 헛경보가 많아 기본으로 끔.
    깨진 = 전사문만 보고 '깨진 글자'(`깨짐`)도 낼까 — 기본으로 끔(OCR 로 찾는 것만 냄).
    누락 = 독립 OCR와 다른 자르기가 모두 확인한 본문 중간 1~3글자 누락과 통째로 빠진 긴 글을 낸다.
    띄움 = 띄어쓰기가 스캔의 빈틈과 다른 곳도 낸다(`띄움대조`) — 기본으로 끔. `띄움본`(본 쌍 수) · `띄움까닭`(못 봤으면)도 돌려줌.
    서식망 = 밑줄 판별기(`서식.판별기`) — 주면 밑줄 · 쌍밑줄 · 물결밑줄 틀이 스캔과 다른 곳도 낸다(갈래 `서식`). `서식본`(견준 글자 수) · `서식까닭` 도 돌려줌.
           서식그림 = 판별기가 볼 그림 경로(윗주를 지운 그림으로 맞댈 때 원본) — 없으면 ip.
    설정 = 파일마다 잰 문헌 설정(`기하` 참고) — 주면 slug 대신 그것으로 기하를 잡는다(Toolforge 서버).
    반환 dict — 후보마다 원문 자리(시작 · 끝)와 그림(data: 주소)을 붙인다.
    """
    _인쇄글자.cache_clear()                      # 기억은 이 부름 안에서만
    r, 글자들 = _한번(mdl, slug, ip, raw, 제목, 경계, 기하들, 설정=설정, 윗주=윗주)
    다른확인 = r.pop("_다른확인", set())
    덜본 = r.pop("_덜본", [])
    r.pop("_같은번호", None)
    검출줄 = r.pop("_검출줄", None)               # 종이 차례 그대로
    차례줄 = r.pop("_차례줄", None)
    원상자 = r.pop("_원상자", None)
    짧은뺀열 = r.pop("_짧은뺀열", [])
    if r.get("사유"):
        return r
    # 고른 자르기에서 못 맞댄 글자(상자 없음 · 흔들린 열)라도 다른 자르기에서 모델이 전사와 같게 읽었으면 맞대 본 것으로
    확인 = [k for k in 덜본 if k in 다른확인]
    if 빈자리읽기:
        확인 += 빈자리확인(mdl, r, 글자들, [k for k in 덜본 if k not in 다른확인])
    if 확인 and r.get("맞댐") is not None:
        r["맞댐"] = min(1.0, r["맞댐"] + len(확인) / max(1, r.get("글자수") or len(글자들)))
        r["상자없는글자"] = max(0, (r.get("상자없는글자") or 0) - sum(1 for k in 확인 if k not in set(r.get("assign", ()))))
    r["다른자르기확인"] = len(확인)
    # 못 맞댄 짧은 덩이(1 ~ 2자)도 '맞대지 못한 열' 목록에 — 다른 자르기로 확인된 글자 · 문장부호만 남은 덩이는 뺌(맞댐과 같은 셈)
    확인집 = set(확인)
    for g in 짧은뺀열:
        k, e = g.pop("_번호")
        if all(j in 확인집 or unicodedata.category(글자들[j][0][:1] or "x").startswith("P") for j in range(k, e + 1)):
            continue
        r["뺀열"].append(g)
    r["뺀열"].sort(key=lambda g: g["시작"])
    if not 밀림:
        r["후보"] = [c for c in r["후보"] if c["갈래"] not in ("빠짐", "더들어감")]
    r["합의본"] = []
    낱 = [c for c in r["후보"] if c["갈래"] in 낱갈래]
    for c in r["후보"]:
        c["합의"] = c["갈래"] not in 낱갈래 or not 합의
    if 합의 and 낱 and not r["흔들림"]:           # 쪽이 통째로 어긋났으면 모두 접힌 채로
        r["합의본"].append("상자 움직이기")
        for c, v in zip(낱, 흔들어읽기(mdl, r, 낱)):
            c["합의"] = v

    # 깨진 글자 — 스캔과 상관없이(맞댄 상자가 있으면 그림도). 기본 끔(위 `깨진`)
    상자번호 = {k: j for j, k in enumerate(r.get("assign", []))}
    for k, g in (enumerate(글자들) if 깨진 else ()):
        왜 = 깨짐(g[0])
        if 왜 and not g[3]:
            r["후보"].append(dict(갈래="깨진글자", 번호=k, 상자번호=상자번호.get(k, -1), 전사=g[0], 스캔="",
                                 전사확률=0.0, 확신=0.0, 점수=0.0, 까닭=왜, 합의=True))
    # 누락 · 글자 수 — 글자 수를 전사문에 맞추지 않은 검출기 줄로
    if 누락:
        import 누락대조
        for c in 누락대조.후보찾기(글자들, raw, 차례줄 or 검출줄):
            c["상자번호"] = -1
            if c["갈래"] == "글자수":             # 같은 자리의 접힌 '글자가 다름' 은 이것으로 대신
                r["후보"] = [x for x in r["후보"] if x["갈래"] not in 낱갈래 or x["합의"]
                             or not c["번호"] - 1 <= x["번호"] <= c["끝번호"] + 1]
            if 그림:
                c["그림"] = 조각그림(scan._쪽그림(ip)["그림"], c["누락이웃"], 1)   # 앞뒤 한 칸씩 함께
            r["후보"].append(c)
        이미 = [c for c in r["후보"] if c["갈래"] in ("누락", "글자수")]
        for c in 부호곁글자(r, 글자들):
            j = c.pop("_상자")
            if any(x["번호"] - 1 <= c["번호"] <= x.get("끝번호", x["번호"]) + 1 for x in 이미):
                continue
            if 그림:
                c["그림"] = 조각그림(r["이미지"], r["상자"], j)
            r["후보"].append(c)
    # 여기부터 글자 번호는 방점까지 센 것
    글자들 = _방점째글자(raw, r["제목"], "부호" if r.get("부호빼기") else r.get("큰빼기", False), 윗주)
    방점번호로(r, 글자들)
    # 방점(중세) — 같은 글자에 다른 후보가 있으면 그것을 먼저(글자를 고치면 방점은 다시 봄)
    if 방점:
        덮인 = {k for c in r["후보"] for k in range(c["번호"], c.get("끝번호", c["번호"]) + 1)}
        방후보, 견줌 = 방점대조(mdl, ip, 글자들, 그림, 차례줄)
        for c in 방후보:
            if c["번호"] not in 덮인:
                r["후보"].append(c)
            elif 견줌 is not None:
                견줌.discard(c["끝번호"])
        방점맞댐(r, 글자들, raw, 견줌)
    if 띄움:
        import 띄움대조
        그림판 = scan._쪽그림(ip)["그림"]
        덮인 = {k for c in r["후보"] for k in range(c["번호"], c.get("끝번호", c["번호"]) + 1)}
        띄후보, r["띄움본"], r["띄움까닭"] = (([], 0, "맞대기가 흔들림") if r["흔들림"] else
                                    띄움대조.후보찾기(글자들, raw, 그림판, 검출줄, 원상자, 차례줄, 방점글자))
        for c in 띄후보:
            상자들, j = c.pop("_상자들"), c.pop("_상자")
            if c["번호"] in 덮인 or c["끝번호"] in 덮인:      # 글자부터 고치고 다시 볼 곳
                continue
            if 그림:
                c["그림"] = 조각그림(그림판, 상자들, j)
            r["후보"].append(c)
    if 서식망 is not None:
        import 서식
        그림판 = Image.open(서식그림).convert("L") if 서식그림 else scan._쪽그림(ip)["그림"]
        덮인 = {k for c in r["후보"] if c["합의"] and c["갈래"] != "띄움" for k in range(c["번호"], c.get("끝번호", c["번호"]) + 1)}
        서후보, r["서식본"], r["서식까닭"] = (([], 0, "맞대기가 흔들림") if r["흔들림"] else
                                    서식.후보찾기(서식망, 글자들, raw, 그림판, 검출줄, 원상자, 차례줄, 방점글자))
        for c in 서후보:
            상자들, j = c.pop("_상자들"), c.pop("_상자")
            if any(k in 덮인 for k in range(c["번호"], c["끝번호"] + 1)):      # 글자부터 고치고 다시 볼 곳
                continue
            if 그림:
                c["그림"] = 조각그림(그림판, 상자들, j)
            r["후보"].append(c)
    차례 = {"바뀜": 0, "모르는자모": 1, "깨진글자": 1, "방점": 1, "누락": 2, "글자수": 2, "빠짐": 2, "더들어감": 2, "띄움": 3, "서식": 4}
    r["후보"].sort(key=lambda c: (not c["합의"], 차례[c["갈래"]], -c["점수"]))

    자리붙이기(r, 글자들)
    for c in r["후보"]:
        if c["갈래"] in ("누락", "띄움", "서식"):
            continue                           # 글자 사이 자리 · 틀째 자리: 시작 · 끝과 앞뒤를 보존
        끝k = c.get("끝번호", c["번호"])
        c["시작"], c["끝"] = 글자들[c["번호"]][1], 글자들[끝k][2]
        if c["갈래"] == "글자수" and not c["스캔"] and 끝k + 1 < len(글자들) and 글자들[끝k + 1][0] in 방점글자:
            끝k += 1                           # 덧글자를 지울 때 그 방점도 함께(앞 글자에 붙지 않게)
            c["끝번호"], c["끝"], c["전사"] = 끝k, 글자들[끝k][2], c["전사"] + 글자들[끝k][0]
        c["앞"] = "".join(g[0] for g in 글자들[max(0, c["번호"] - 5):c["번호"]])
        c["뒤"] = "".join(g[0] for g in 글자들[끝k + 1:끝k + 6])
        if 그림 and c["상자번호"] >= 0:
            c["그림"] = 조각그림(r["이미지"], r["상자"], c["상자번호"], 앞뒤=조각앞뒤 + (c["갈래"] in ("빠짐", "더들어감")))
    return r


def 자리붙이기(r, 글자들, 이웃수=6):
    """후보마다 쪽 그림 안 자리(0 ~ 1 비율 — 화면이 위키 쪽 그림 위에 그림): 자리 · 이웃자리(앞뒤로 맞댄 전사 글자 상자) ·
    어긋남(앞뒤 이웃 상자 어느 쪽과도 멀리 떨어짐 — 다른 곳을 잡았을 수 있음)."""
    im, 상자 = r.get("이미지"), r.get("상자") or []
    if im is None:
        return
    W, H = im.size
    비 = lambda b: [round(float(b[0]) / W, 4), round(float(b[1]) / H, 4), round(float(b[2]) / W, 4), round(float(b[3]) / H, 4)]
    자리 = {int(k): j for j, k in enumerate(r.get("assign") or [])}
    h = float(np.median([b[3] - b[1] for b in 상자])) if 상자 else 0.0
    def 가까움(a, b):
        ov = min(a[2], b[2]) - max(a[0], b[0])
        dy = max(a[1], b[1]) - min(a[3], b[3])
        return ov > -0.5 * h and dy < 2.5 * h
    for c in r["후보"]:
        b = 상자[c["상자번호"]] if c.get("상자번호", -1) >= 0 else c.get("누락상자")
        if b is None:
            continue
        c["자리"] = 비(b)
        k0, k1 = c["번호"], c.get("끝번호", c["번호"])
        앞 = [자리[k] for k in range(k0 - 1, max(-1, k0 - 1 - 이웃수), -1) if k in 자리]
        뒤 = [자리[k] for k in range(k1 + 1, min(len(글자들), k1 + 1 + 이웃수)) if k in 자리]
        c["이웃자리"] = [비(상자[j]) for j in 앞[::-1] + 뒤]
        곁 = [상자[j] for j in 앞[:1] + 뒤[:1]]
        c["어긋남"] = bool(h and 곁 and not any(가까움(b, x) for x in 곁))


@functools.wraps(_한쪽본)
def 한쪽(*a, **k):
    """`_한쪽본` — 이 부름 동안만 쪽 자간 재기(`scan.page_ratio`)를 기억함(`_쪽자간` · 값은 그대로)."""
    옛 = getattr(_쪽자간기억, "d", None)
    _쪽자간기억.d = {}
    try:
        return _한쪽본(*a, **k)
    finally:
        _쪽자간기억.d = 옛


def main():
    if len(sys.argv) < 3:
        print(__doc__); return
    slug, pg = sys.argv[1], sys.argv[2].zfill(4)
    ip = os.path.join(경로.데이터, slug, "img", pg + ".jpg")
    tp = os.path.join(경로.데이터, slug, "text", pg + ".txt")
    raw = open(tp, encoding="utf-8").read()
    mdl = 모델불러오기()
    print(f"모델: {mdl.폴더} ({mdl.dev})")
    r = 한쪽(mdl, slug, ip, raw, 그림=False)
    if r.get("사유"):
        print("✗", r["사유"]); return
    print(f"글자 {r['글자수']} · 일치 {r['일치']:.1%}" + (" · ⚠ 맞대기가 흔들림" if r["흔들림"] else ""))
    for c in r["후보"]:
        print(f"  [{c['갈래']}{'' if c['합의'] else ' · 합의 안 됨'}] {c['번호'] + 1}번째  {c['앞']}〈{c['전사']}〉{c['뒤']}  → 스캔 {c['스캔']}"
              f"  (전사 확률 {c['전사확률']:.3f} · 확신 {c['확신']:.2f})  원문 {c['시작']}~{c['끝']}: {raw[c['시작']:c['끝']]!r}")


if __name__ == "__main__":
    main()
