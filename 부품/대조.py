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


# ── 문턱 ─────────────────────────────────────────────────────────────
P_TR_MAX  = 0.05    # 전사 글자의 모델 확률이 이보다 낮아야(모델이 '이 글자는 아니다' 라고 볼 때만)
TOP_MIN   = 0.80    # 모델 1순위의 확신(세 머리 중 가장 낮은 것)이 이보다 높아야
확신완화 = tuple(float(x) for x in os.environ.get("OCR_대조확신완화", "0.02,0.5").split(",") if x) or None   # (전사확률 상한, 확신 하한) — 전사 글자 확률이 이보다 낮으면 확신 문턱을 낮춤 · 환경변수를 비우면 끔
일치문턱  = 0.75    # 쪽 전체에서 모델과 전사문이 이만큼 안 맞으면 '이 쪽은 맞대기가 흔들림' 으로 본다
다시볼일치 = 0.9    # 자르는 기하로 이만큼 안 맞으면 읽는 기하로도 해 본다
READ_RETRY = True    # 자르기 기하가 잘 맞아도 후보가 남으면 읽는 기하로도 한 번 — 열 끝 두 글자 칸의 한 글자 밀림
BATCHIM_MOVE = True  # 나란히 다른 두 글자가 받침만 옆 음절로 옮긴 꼴(곳이↔고시 · 것보↔겁소)이면 낱글자 문턱으로
덩이확신 = 0.90     # 나란히 다른 글자 덩이에서 낱글자 후보로 낼 모델 확신(자르기 실수 거르기)
조각문턱 = 0.12     # "조각" 후보 — 열 간격이 표준에서 벗어난 쪽에서 간격이 표준의 이 몫 안인 다른 문턱으로 찾은 읽는 기하
                    #   (전사대조만 — 인식은 `scan.PITCH_NEAR` 0 그대로)
쪽자간차이 = 0.02   # "쪽자간" 후보 — 이 쪽 그림으로 잰 자간비가 쓰던 값과 이만큼(몫) 넘게 다를 때만 해 본다
끝맞춤    = (0.3, 1.5)   # "끝맞춤" 후보 — 꽉 찬 열의 위 · 아래 끝이 다른 열들(중앙값)보다 자간의 이 범위만큼 짧으면 거기까지 늘림
열문턱    = 0.75    # 한 열에서 모델과 전사문이 이만큼 안 맞으면 그 열의 '글자가 다름' 후보는 내지 않는다(열이 통째로 어긋난 것)
받침넘김몫 = (0.12, 0.2, 0.28, 0.36)   # 받침만 빠진 칸을 아래로 이만큼(열 가운데 높이의 몫) 늘려 다시 읽어 본다 — 전사 글자가 되면 자르기 실수
받침잘림높이 = 0.8   # 스캔 쪽에서 받침만 빠졌고 상자가 그 열 가운데 높이의 이만큼도 안 되면 버린다
                    # (상자를 짧게 잘라 받침이 다음 칸으로 넘어간 것)
상자없음최소 = 3     # 상자를 못 받은 전사 글자가 이만큼 이어지면 '뺀 열' 로 알림(읽기 정렬 후보)
격자넓음  = 1.15    # "격자" 후보 — 열 폭이 판짜임 열 간격의 이 배를 넘으면 이웃 열과 묶인 것으로 보고 가름
격자틈    = 1.5     # 이웃 열 가운데 사이가 간격의 이 배를 넘으면 그 사이에 열을 끼움
격자잉크  = 0.01    # 끼울 띠의 잉크 몫(쪽 가운데 80% 줄)이 이보다 적으면 빈 띠로 보고 안 끼움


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


def 쓰는자간(slug, 설정):
    """`기하` 가 자르는 기하에 쓰는 자간비와 단 — (자간비 또는 None, 단). None = 이 쪽 그림으로 잼."""
    if 설정:
        단 = 설정.get("단") or 1
        return 설정.get("자간비"), (tuple(단) if isinstance(단, list) else 단)
    if 아는문헌(slug):
        return page.doc_ratio(slug), page.doc_tiers(slug)
    return None, 1


def 쪽자간기하(slug, ip, 설정=None):
    """
    "쪽자간" 후보 — 파일 · 문헌 자간비 대신 이 쪽 그림으로 잰 자간비로 자른 끝띠 기하. 쓰던 값과 `쪽자간차이` 안이면 None.
    """
    r, 단 = 쓰는자간(slug, 설정)
    if not r:
        return None                               # 이미 이 쪽 그림으로 잼
    쪽 = _쪽자간(ip, 단)
    if not 쪽 or abs(쪽 - r) <= r * 쪽자간차이:
        return None
    return scan.page_geometry(ip, 쪽, 단, False, False, None, 끝띠=True)


def 본문기하(geo):
    """양쪽 바깥 긴 세로선 안에서 본문 잉크가 있는 열만 남긴 후보(한 단만 · 열 좌표 · 구간 · 자간은 그대로)."""
    if geo is None or geo["단"] != 1:
        return None
    g = np.asarray(geo["image"])
    h, w = g.shape
    rows = g[int(h * 0.2):int(h * 0.8)]
    xs = np.flatnonzero((rows < 160).mean(0) >= 0.6)
    groups = np.split(xs, np.flatnonzero(np.diff(xs) > 1) + 1)
    groups = [z for z in groups if len(z) >= 3]
    left = [z for z in groups if z[-1] < w * 0.2]
    right = [z for z in groups if z[0] > w * 0.8]
    if not left or not right:
        return None
    a, b = int(left[-1][-1]) + 1, int(right[0][0])
    keep = []
    for i, (x0, x1) in enumerate(geo["cols"]):
        if not a < (x0 + x1) / 2 < b:
            continue
        ink = (rows[:, x0:x1] < scan.INK).sum(1)
        if np.count_nonzero(ink > max(2, (x1 - x0) * 0.08)) >= geo["pitch"] * 0.5:
            keep.append(i)
    if len(keep) < 3 or len(keep) == len(geo["cols"]):
        return None
    out = geo.copy()
    for key in ("cols", "crop_cols", "spans", "sm", "est"):
        out[key] = [geo[key][i] for i in keep]
    out["본문범위"] = [a, b]
    return out


def 연한본문기하(geo):
    """본문 열의 구간을 옅은 잉크까지 넣어 다시 찾은 후보(열 좌표 · 상자 폭 · 모델 입력은 그대로).
    광곽 가까이 얇고 외딴 획은 옆 고랑까지 찼을 때만 뺀다.
    """
    if geo is None or geo["단"] != 1 or "본문범위" not in geo:
        return None
    g = np.asarray(geo["image"])
    h = g.shape[0]
    T, B = scan.page_frame(g, geo["cols"], True)
    if not (h * 0.05 < T < h * 0.3 and h * 0.7 < B < h * 0.98):
        return None
    Ts, Bs = scan._열광곽(g, geo["cols"], T, B, geo["xpitch"], geo["pitch"])
    pitch, 순 = geo["pitch"], sorted(geo["cols"])
    spans = []
    for i, (x0, x1) in enumerate(geo["cols"]):
        p = (g[:, x0:x1] < 160).sum(axis=1).astype(float)
        lo, hi = Ts[i], Bs[i]
        hit = np.flatnonzero(p[lo:hi] > (x1 - x0) * scan.GLYPH)
        if len(hit):
            groups = np.split(hit, np.flatnonzero(np.diff(hit) > 1) + 1)
            first = groups[0]
            if (len(groups) > 1 and first[0] < pitch * 0.35
                    and first[-1] - first[0] + 1 < pitch * 0.2
                    and groups[1][0] - first[-1] > pitch * 0.6
                    and scan._고랑찬몫(g, 순, (x0, x1),
                                      lo + int(first[0]) - 8, lo + int(first[-1]) + 9) >= 0.6):
                hit = np.concatenate(groups[1:])
        s = None if len(hit) == 0 else (lo + int(hit[0]), lo + int(hit[-1]) + 1)
        if s:
            s = scan._이어잡기(p, *s, x1 - x0, lo, hi, pitch)
            if s[0] - lo < pitch * 0.5:
                s = (lo, s[1])
        spans.append(s)
    if spans == geo["spans"]:
        return None
    out = geo.copy()
    out["spans"] = spans
    out["est"] = [0 if s is None else max(1, int(round((s[1] - s[0]) / pitch))) for s in spans]
    return out


def 책머리기하(geo):
    """광곽 없는 한 단에서 가로 책 이름을 떼고 빠진 첫 짧은 열을 되살린 후보.
    본문 열 위끝이 모이고 그 위에 같은 높이의 외딴 글자가 둘 넘을 때만.
    """
    if geo is None or geo.get("단") != 1 or len(geo.get("cols", [])) < 8:
        return None
    g = np.asarray(geo["image"])
    cols, spans, pitch = geo["cols"], geo["spans"], geo["pitch"]
    if scan._frame_read(g, cols) is not None:
        return None                            # 광곽 안의 제목/주석은 이 후보의 대상이 아님
    starts = [s[0] for s in spans if s]
    if len(starts) < 8 or pitch <= 0:
        return None
    top = float(np.median(starts))
    if sum(abs(s - top) <= pitch for s in starts) < len(starts) * 0.6:
        return None
    prof = scan.ink_profile(g, cols)
    heads = []
    for i, ((a, b), sp) in enumerate(zip(cols, spans)):
        if sp is None or sp[0] >= top - pitch * 0.8:
            continue
        hit = np.flatnonzero(prof[i][sp[0]:min(sp[1], round(top + pitch))]
                             > (b - a) * scan.SPAN_LOW) + sp[0]
        gaps = np.flatnonzero(np.diff(hit) > pitch * 0.55)
        if len(gaps):
            j = int(gaps[0])
            if hit[j] - hit[0] < pitch * 1.2 and abs(hit[j + 1] - top) <= pitch:
                heads.append((i, int(hit[0]), int(hit[j + 1])))
    if len(heads) < 2 or max(h[1] for h in heads) - min(h[1] for h in heads) > pitch * 0.5:
        return None
    # 머리글을 뗀 구간 · 복원한 첫 열에 이전 끝맞춤을 다시 적용하지 않는다.
    out = dict(geo, cols=list(cols), crop_cols=list(geo["crop_cols"]),
               spans=list(spans), sm=list(geo["sm"]), 끝맞춤=None)
    for i, _, start in heads:
        out["spans"][i] = (start, spans[i][1])
    # 긴 본문의 투영에서는 놓치는 짧은 첫 열을 기존 간격에 맞춰 한 열만 조사한다.
    center = sum(cols[0]) / 2 + geo["xpitch"]
    width = float(np.median([b - a for a, b in cols]))
    col = (round(center - width / 2), round(center + width / 2))
    if 0 <= col[0] < col[1] <= g.shape[1]:
        p = scan.ink_profile(g, [col])[0]
        lo = max(0, round(top - pitch * 0.5))
        hit = np.flatnonzero(p[lo:] > (col[1] - col[0]) * scan.SPAN_LOW) + lo
        if len(hit) and pitch * 1.5 <= hit[-1] - hit[0] <= pitch * 12 and hit[0] <= top + pitch:
            half = (geo["crop_cols"][0][1] - geo["crop_cols"][0][0]) / 2
            out["cols"].insert(0, col)
            out["crop_cols"].insert(0, (max(0, round(center - half)), min(g.shape[1], round(center + half))))
            out["spans"].insert(0, (int(hit[0]), int(hit[-1]) + 1))
            out["sm"].insert(0, scan.smooth(p, max(2, pitch / 9)))
    out["est"] = [0 if s is None else max(1, int(round((s[1] - s[0]) / pitch))) for s in out["spans"]]
    return out


def _광곽줄아래(p, T, pitch, w):
    """열 잉크 p 에서 T 바로 아래(0.5 자간 안) 광곽 가로줄을 건너뛴 자리, 없으면 T.
    광곽 줄 = 위에 글자 획이 없고 열 폭 60% 넘게 찬 얇은 줄(0.12 자간 이하) 뒤에 빈 줄이 이어짐."""
    seg = p[T:T + int(pitch * 0.5)] / max(1, w)
    hit = np.flatnonzero(seg > 0.6)
    if not len(hit):
        return T
    start = run = hit[0]
    while start > 0 and seg[start - 1] > 0.05:
        start -= 1
    while run + 1 < len(seg) and seg[run + 1] > 0.05:
        run += 1
    # 줄 위에는 작은 절 번호(十 · 六 — 열 폭의 30% 아래)만 있어도 됨. 글자 획이 위에 있으면 안 건드림
    if seg[:start].max(initial=0) > 0.35 or run - start > pitch * 0.12:
        return T
    gap = p[T + run + 1:T + run + 1 + max(2, int(pitch * 0.1))] / max(1, w)
    return T + run + 1 if len(gap) and gap.max() < 0.05 else T


def 연한구간기하(geo):
    """흐린 글자로 짧아진 여러 열의 구간을 옅은 잉크로 다시 찾은 후보(구간만 늘림)."""
    if geo is None or geo["단"] != 1 or len(geo["cols"]) < 3:
        return None
    g = np.asarray(geo["image"])
    h = g.shape[0]
    T, B = scan.page_frame(g, geo["cols"])
    if not (h * 0.05 < T < h * 0.3 and h * 0.7 < B < h * 0.98):
        return None
    prof = [(g[:, a:b] < 160).sum(axis=1).astype(float) for a, b in geo["cols"]]
    spans = scan.spans_between(prof, geo["cols"], T, B, geo["pitch"])
    if spans is None:
        return None
    # 광곽 줄이 있는 열은 줄 바로 아래에서 시작 — 줄을 품으면 열 머리에 헛상자가 생겨 밀림.
    Ts = [_광곽줄아래(p, T, geo["pitch"], b - a) for p, (a, b) in zip(prof, geo["cols"])]
    extended, restored = [], 0
    for i, (old, new) in enumerate(zip(geo["spans"], spans)):
        if old is None or new is None:
            extended.append(old)
            continue
        # 맨 위가 세 자간 넘게 빠진 열만 셈(작은 변화로 다시 읽지 않게)
        a, b = max(min(old[0], new[0]), Ts[i]), max(old[1], new[1])
        restored += int(old[0] - a > geo["pitch"] * 3 and a <= Ts[i] + geo["pitch"])
        extended.append((a, b))
    if restored < 2:
        return None
    out = geo.copy()
    out["spans"] = extended
    out["est"] = [0 if s is None else max(1, round((s[1] - s[0]) / geo["pitch"])) for s in extended]
    return out


def 열끝맞춤기하(geo):
    """꽉 찬 열끼리 위 · 아래 끝을 맞춘 후보(구간만 늘림) — 획이 가는 첫 · 끝 글자를 구간이 놓쳐
    그 열에서 글자를 쪼개 칸 수를 채운 쪽용. 늘리기만 하고 줄이지 않음."""
    if geo is None or geo["단"] != 1 or len(geo["cols"]) < 4:
        return None
    real = [s for s in geo["spans"] if s]
    if len(real) < 4:
        return None
    pitch = geo["pitch"]
    lo, hi = pitch * 끝맞춤[0], pitch * 끝맞춤[1]
    위 = int(np.median([a for a, _ in real]))
    아래 = int(np.median([b for _, b in real]))
    spans, 바뀜 = [], 0
    for s in geo["spans"]:
        if s is None or s[0] > 위 + hi or s[1] < 아래 - hi:   # 짧은 열(장 끝 · 들여 쓴 열)은 그대로
            spans.append(s)
            continue
        a = 위 if lo < s[0] - 위 <= hi else s[0]
        b = 아래 if lo < 아래 - s[1] <= hi else s[1]
        바뀜 += (a, b) != tuple(s)
        spans.append((a, b))
    if not 바뀜:
        return None
    out = geo.copy()
    out["spans"] = spans
    out["est"] = [0 if s is None else max(1, round((s[1] - s[0]) / pitch)) for s in spans]
    return out


def 본문열기하(geo):
    """광곽 안의 잉크로만 열을 다시 찾은 후보(바깥 그림자 · 이웃 쪽이 열 문턱을 끌어올린 쪽용)."""
    body = 본문기하(geo)
    if body is None:
        return None
    g = np.asarray(geo["image"])
    h, w = g.shape
    a, b = body["본문범위"]
    T, B = scan.page_frame(g, body["cols"], True)
    if not (h * 0.05 < T < h * 0.3 and h * 0.7 < B < h * 0.98):
        return None
    # 열을 찾는 그림만 밝기 40 낮춤: 기본 잉크 120과 함께 160 미만을 포함한다.
    masked = np.full_like(g, 255)
    masked[T:B, a:b] = np.clip(g[T:B, a:b].astype(int) - 40, 0, 255)
    xpitch, cols = scan.find_columns(masked, 판심떼기=False, 표준자간=geo["xpitch"])
    if not xpitch or len(cols) < 3 or abs(xpitch - geo["xpitch"]) > geo["xpitch"] * 0.15:
        return None
    pitch = xpitch * geo["pitch"] / geo["xpitch"]
    out = geo.copy()
    out.update(cols=cols, xpitch=xpitch, pitch=pitch, 본문범위=[a, b],
               crop_cols=[(max(a, int((x0 + x1) / 2 - xpitch * 0.45)),
                           min(b, int((x0 + x1) / 2 + xpitch * 0.45))) for x0, x1 in cols],
               sm=[scan.smooth(p, max(2, pitch / 9)) for p in scan.ink_profile(g, cols)],
               spans=[None] * len(cols), est=[0] * len(cols), 끝맞춤=None)
    out = 연한본문기하(out)
    if out is None or (out["cols"] == body["cols"] and out["spans"] == body["spans"]):
        return None
    return out


def 조각열기하(geo):
    """폭 거르기에서 버려진 두 조각을 광곽 안의 빠진 끝 열로 되살린 후보(한 단 · 정상 간격의 끝 열만)."""
    if geo is None or geo["단"] != 1 or len(geo["cols"]) < 3:
        return None
    g = np.asarray(geo["image"])
    h, w = g.shape
    rows = g[int(h * 0.2):int(h * 0.8)]
    # 기울어진 광곽도 찾되 본문 획은 바깥 위치 조건으로 제외한다.
    xs = np.flatnonzero((rows < 160).mean(0) >= 0.4)
    groups = np.split(xs, np.flatnonzero(np.diff(xs) > 1) + 1)
    groups = [z for z in groups if len(z) >= 3]
    left = [z for z in groups if z[-1] < w * 0.2
            and z[-1] < min(c[0] for c in geo["cols"]) - geo["xpitch"] * 0.85]
    right = [z for z in groups if z[0] > w * 0.8
             and z[0] > max(c[1] for c in geo["cols"]) + geo["xpitch"] * 0.35]
    if not left or not right:
        return None
    lo, hi = int(left[-1][-1]) + 1, int(right[0][0])
    ink = (g[int(h * 0.12):int(h * 0.88)] < scan.INK).sum(0)
    xs = np.flatnonzero(ink > ink.max() * 0.12)
    runs = [z for z in np.split(xs, np.flatnonzero(np.diff(xs) > 1) + 1) if len(z) > 10]
    if len(runs) < 3:
        return None
    width = float(np.median([len(z) for z in runs]))
    centers = [(a + b) / 2 for a, b in geo["cols"]]
    pitch, xpitch = geo["pitch"], geo["xpitch"]
    extra = []
    for a, b in zip(runs, runs[1:]):
        x0, x1 = int(a[0]), int(b[-1]) + 1
        center = (x0 + x1) / 2
        if not (len(a) <= width * 0.55 and len(b) <= width * 0.55
                and b[0] - a[-1] - 1 <= max(2, width * 0.05)
                and width * 0.55 < x1 - x0 <= width * 1.25
                and lo < x0 < x1 < hi
                and (center < min(centers) or center > max(centers))
                and xpitch * 0.85 <= min(abs(center - c) for c in centers) <= xpitch * 1.15):
            continue
        extra.append((x0, x1))
    if not extra:
        return None
    cols = sorted(geo["cols"] + extra, key=lambda c: -sum(c))
    T, B = scan.page_frame(g, cols, True)
    if not (h * 0.05 < T < h * 0.3 and h * 0.7 < B < h * 0.98):
        return None
    Ts, Bs = scan._열광곽(g, cols, T, B, xpitch, pitch)
    out = geo.copy()
    for key in ("cols", "crop_cols", "spans", "sm", "est"):
        out[key] = []
    for i, col in enumerate(cols):
        if col in geo["cols"]:
            j = geo["cols"].index(col)
            for key in ("cols", "crop_cols", "spans", "sm", "est"):
                out[key].append(geo[key][j])
            continue
        x0, x1 = col
        p = scan.ink_profile(g, [col])[0]
        hit = np.flatnonzero(p[Ts[i]:Bs[i]] > (x1 - x0) * scan.GLYPH)
        if not len(hit):
            return None
        span = scan._이어잡기(p, Ts[i] + int(hit[0]), Ts[i] + int(hit[-1]) + 1,
                           x1 - x0, Ts[i], Bs[i], pitch)
        if span[0] - Ts[i] < pitch * 0.5:
            span = (Ts[i], span[1])
        out["cols"].append(col)
        center = (x0 + x1) / 2
        out["crop_cols"].append((max(lo, int(center - xpitch * 0.45)),
                                 min(hi, int(center + xpitch * 0.45))))
        out["spans"].append(span)
        out["sm"].append(scan.smooth(p, max(2, pitch / 9)))
        out["est"].append(max(1, int(round((span[1] - span[0]) / pitch))))
    return out


def 표준열간격(slug, 설정=None):
    """판짜임의 열 간격(px) — 파일 설정(Toolforge) 또는 아는 문헌의 `page.doc_layout`. 모르면 None."""
    if 설정:
        return (설정.get("판짜임") or {}).get("자간")
    return (page.doc_layout(slug) or {}).get("자간") if 아는문헌(slug) else None


def 격자기하(geo, 표준):
    """"격자" 후보 — 판짜임 열 간격(`표준`)으로 열 찾기를 바로잡은 읽는 기하(`scan.격자기하`, 문턱은 이 파일의 `격자*`)."""
    return scan.격자기하(geo, 표준, 격자넓음, 격자틈, 격자잉크)


def 가장자리기하(mdl, slug, ip, 설정=None, 읽기열=None, 잉크=scan.INK):
    """"가장자리" 후보 — 인식과 같은 읽는 기하(양 끝 후보 열을 붙임)에서 `align.가장자리다듬기` 가 남긴 열만.
    남은 열이 읽는 기하와 같으면 None. 잉크: 잉크 문턱(None = 흐린 쪽 문턱 — `scan.page_geometry`).
    """
    if 설정:
        단 = 설정.get("단") or 1
        단 = tuple(단) if isinstance(단, list) else 단
        r = 설정.get("읽기자간비") or 설정.get("자간비") or _쪽자간(ip, 단) or scan.YX_RATIO
        표준 = 설정["판짜임"]["자간"] if 설정.get("판짜임") else None
        geo = scan.page_geometry(ip, r, 단, True, True, 표준, 잉크=잉크)
    elif 아는문헌(slug):
        geo = page.geometry(slug, ip, 읽기=True, 가장자리=True, 잉크=잉크)
    else:
        geo = scan.page_geometry(ip, _쪽자간(ip) or scan.YX_RATIO, 읽기=True, 가장자리=True, 잉크=잉크)
    if geo is None or not geo.get("가장자리"):
        return None
    열들 = align.열마다읽기(mdl, geo, 3)
    남 = [i for i in align.가장자리다듬기(geo, 열들) if 열들[i] is not None]
    if not 남:
        return None
    out = geo.copy()
    for key in ("cols", "crop_cols", "spans", "sm", "est"):
        out[key] = [geo[key][i] for i in 남]
    if isinstance(geo.get("끝맞춤"), list):          # 읽는 경로의 끝맞춤 구간도 남은 열만(읽기 정렬이 이 기하를 다시 읽음)
        out["끝맞춤"] = [geo["끝맞춤"][i] for i in 남]
    out["가장자리"] = False
    if 읽기열 is not None and out["cols"] == 읽기열:
        return None
    return out


def 기하(slug, ip, 읽기=False, 끝띠=False, 판심=None, 설정=None, 조각=None, 잉크=scan.INK):
    """
    쪽 기하. 읽기=False 는 자르는 경로(`page.geometry(…, 읽기=False)`), True 는 읽는 경로의 기하(가장자리 후보 열 없음).
    모르는 문헌은 그 쪽 그림만으로 자간을 재고 한 단으로 본다. ⚠ `page.doc_*` 는 재고 나서 `교정/` 에
    적으므로 모르는 문헌에는 부르지 않는다.
    끝띠=True: 스캔 끝의 제본 그림자 띠를 지우고 열을 찾음(`scan.find_columns(…, 끝띠=True)`).
    판심=False: 판심 걸러내기(`scan._drop_margin_column`)를 끔.
    조각: 열 찾기의 조각 문턱(`scan.PITCH_NEAR`)을 이 값으로 — '조각' 후보(읽는 기하만).
    잉크: 읽는 기하의 잉크 문턱 — 기본은 `scan.INK`, None 이면 흐린 쪽 문턱('연한' 후보).
    설정: 파일마다 잰 문헌 설정 {단, 자간비, 읽기자간비, 판짜임} — 주면 그것으로
    (자간비를 못 잰 파일만 이 쪽 그림으로, 판짜임 자간은 읽는 기하에만).
    """
    if 설정:
        단 = 설정.get("단") or 1
        단 = tuple(단) if isinstance(단, list) else 단
        r = (읽기 and 설정.get("읽기자간비")) or 설정.get("자간비") or _쪽자간(ip, 단) or scan.YX_RATIO
        표준 = 설정["판짜임"]["자간"] if 읽기 and 설정.get("판짜임") else None
        return scan.page_geometry(ip, r, 단, 읽기, False, 표준, 끝띠=끝띠, 판심=판심, 조각=조각, 잉크=잉크)
    if 아는문헌(slug):
        return page.geometry(slug, ip, 읽기=읽기, 가장자리=False, 끝띠=끝띠, 판심=판심, 조각=조각, 잉크=잉크)
    return scan.page_geometry(ip, _쪽자간(ip) or scan.YX_RATIO, 읽기=읽기, 가장자리=False, 끝띠=끝띠, 판심=판심, 조각=조각, 잉크=잉크)


def 읽기경로기하(mdl, slug, ip, 설정=None):
    """"읽기경로" 후보 — 인식(`/api/read` · `읽기.py`)과 같은 읽는 기하: 가장자리 후보 열 · 흐린 문턱 고르기(`align.잉크골라`)까지."""
    if 설정:
        단 = 설정.get("단") or 1
        단 = tuple(단) if isinstance(단, list) else 단
        r = 설정.get("읽기자간비") or 설정.get("자간비") or _쪽자간(ip, 단) or scan.YX_RATIO
        표준 = 설정["판짜임"]["자간"] if 설정.get("판짜임") and page.SCAN_PITCH else None
        geo = scan.page_geometry(ip, r, 단, 읽기=True, 가장자리=True, 표준자간=표준)
    elif 아는문헌(slug):
        geo = page.geometry(slug, ip, 읽기=True)
    else:
        geo = scan.page_geometry(ip, _쪽자간(ip) or scan.YX_RATIO, 읽기=True, 가장자리=True)
    if geo is None:
        return None
    geo, _ = align.잉크골라(geo, lambda g: align.read_page_lines(mdl, g, 3))
    return geo


# ── 읽기 정렬 — 읽는 경로가 고른 칸을 읽고 전사문과 편집 거리로 짝지음 ──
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


def 읽기정렬짝(mdl, geo, 글자들):
    """`align.to_text` 대신 쓰는 짝 {boxes, assign, 일치} — 짝 없는 칸 · 글자는 버림(글자는 '뺀 열' 로 알림)"""
    if geo.get("끝맞춤") is not None and len(geo["끝맞춤"]) != len(geo["cols"]):
        geo = dict(geo, 끝맞춤=None)                 # 열을 고친 기하에 남은 옛 끝맞춤 구간
    열들 = align.열마다읽기(mdl, geo, 3)
    남 = align.가장자리다듬기(geo, 열들) if geo.get("가장자리") else range(len(열들))
    R, 상자 = [], []
    for i in 남:
        if 열들[i] is not None:
            R += [unicodedata.normalize("NFC", c) for c in 열들[i][1]]
            상자 += 열들[i][3]
    if not R:
        return dict(사유="읽은 것이 없습니다")
    T = [unicodedata.normalize("NFC", g[0]) for g in 글자들]
    짝 = [(i, j) for i, j in 편집정렬(R, T) if i >= 0 and j >= 0]
    rL, _, _ = mdl.codes([g[0] for g in 글자들], decompose)
    같음 = sum(1 for i, j in 짝 if R[i] == T[j])
    return dict(사유=None, boxes=[tuple(상자[i]) for i, _ in 짝], assign=[j for _, j in 짝],
                일치=같음 / max(1, sum(1 for v in rL if v >= 0)))


# ── 배운 글자 검출기 후보(시제품) ──
# 검출기 먼저: "검출기" 후보를 맨 앞(단계 0)에서 해 봄 — 잘 맞으면(`다시볼일치` · 흔들린 열 없음) 옛 길 후보는 건너뜀. 기본 켬(`OCR_대조검출기먼저=0` 이면 끔)
검출기먼저 = os.environ.get("OCR_대조검출기먼저", "1") == "1"
검출기 = None   # (mdl, 쪽 그림) → [(글자들, 확신들, 상자들, 열 번호)] (`제작/도구/글자검출.읽기` 꼴). 주어야 "검출기" 후보를 해 봄 — 기본 없음


def 검출기기하(mdl, ip):
    """"검출기" 후보 — 검출기가 찾은 글자 상자를 읽은 차례 그대로. 맞대기는 `검출기짝`(읽기 정렬과 같은 편집 거리)."""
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
    키, 열, 구간, 칸 = [], [], [], []
    for _글, _, 상, _c in 줄:
        x0 = min(b[0] for b in 상); x1 = max(b[2] for b in 상)
        while x0 in 키:                           # 다른 단의 같은 x — 열 진단이 섞이지 않게
            x0 += 1
        키.append(x0); 열.append((x0, x1)); 구간.append((min(b[1] for b in 상), max(b[3] for b in 상))); 칸.append(len(상))
    hs = [b[3] - b[1] for z in 줄 for b in z[2]]
    return dict(image=im, cols=열, crop_cols=열, spans=구간, est=칸, pitch=float(np.median(hs)), xpitch=None,
                단=1, 가장자리=False, 검출줄=줄, 열키=키)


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


def 검출기짝(mdl, geo, 글자들):
    """`읽기정렬짝` 과 같은 짝 {boxes, assign, 일치, 열} — 전사문에 짝이 없는 상자(판심 · 난외 주석)는 버림.
    열 = 상자마다 열 열쇠(상자 x 가 글자마다 달라 `맞대기` 가 상자 x 로 열을 묶지 않게)."""
    R, 상자, 열, 확 = [], [], [], []
    for (글, 확신, 상, _c), k in zip(geo["검출줄"], geo["열키"]):
        R += [unicodedata.normalize("NFC", c) for c in 글]
        상자 += 상; 열 += [k] * len(상); 확 += list(확신)
    if not R:
        return dict(사유="읽은 것이 없습니다")
    T = [unicodedata.normalize("NFC", g[0]) for g in 글자들]
    짝 = [(i, j) for i, j in 확신편집정렬(R, T, 확) if i >= 0 and j >= 0]
    rL, _, _ = mdl.codes([g[0] for g in 글자들], decompose)
    같음 = sum(1 for i, j in 짝 if R[i] == T[j])
    return dict(사유=None, boxes=[tuple(상자[i]) for i, _ in 짝], assign=[j for _, j in 짝], 열=[열[i] for i, _ in 짝],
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
    짝 = 미리 짝지은 {boxes, assign, 일치}(`읽기정렬짝`) — 주면 `align.to_text` 대신.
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
        뺀열.append(dict(시작=int(글자들[k0][1]), 끝=int(글자들[k1][2]), 차례=열차례[j], 끝차례=열차례[e],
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


def 같은후보(c, 들):
    """다른 자르기로 얻은 후보 목록 `들` 에 c 와 같은 것이 있나 — 같은 글자 번호 · 같은 스캔 글자(밀림은 ±2 안 같은 갈래)."""
    for d in 들:
        if c["갈래"] in 낱갈래:
            if d["갈래"] == c["갈래"] and d["번호"] == c["번호"] and d["스캔"] == c["스캔"]:
                return True
        elif d["갈래"] == c["갈래"] and abs(d["번호"] - c["번호"]) <= 2:
            return True
    return False


# ── 한 쪽 ────────────────────────────────────────────────────────────
def _한번(mdl, slug, ip, raw, 제목, 경계, 기하들, 큰빼기=None, 설정=None, 윗주=False):
    """
    한 가지 자르기로 맞대기 → (결과, 글자들). 기하들을 차례로 해 보고 전사문과 가장 잘 맞는 쪽을 고른다
    (일치가 `다시볼일치` 에 닿으면 그만).
    기하들의 원소: False = 자르는 기하 · True = 읽는 기하 · "끝띠" = 제본 그림자 띠를 지운 자르는 기하 ·
    "판심" = 판심 걸러내기를 끈 읽는 기하 · "조각" = 조각 문턱(`조각문턱`)으로 열을 찾은 읽는 기하 · "쪽자간" = 이 쪽 그림으로 잰 자간비로 자른 끝띠 기하(`쪽자간기하`).
    "본문" = 광곽 밖 · 빈 열을 뺀 읽는 기하(`본문기하`).
    "연한본문" = 본문 기하의 구간을 옅은 잉크까지 넣어 다시 찾음(`연한본문기하`).
    "본문열" = 광곽 안에서 열을 다시 찾음(`본문열기하`).
    "조각열" = 버려진 조각으로 끝 열을 되살림(`조각열기하`).
    "가장자리" = 양 끝 후보 열을 붙인 읽는 기하에서 모델 확신으로 고른 열(`가장자리기하`).
               ⚠ 맨 뒤에 둠 — 앞에 두면 `연한구간` 의 바탕(그때까지 가장 잘 맞은 기하)이 바뀜.
    "연한구간" = 그때까지 가장 잘 맞은 기하의 흐린 구간을 되살림(`연한구간기하`).
    "책머리" = 책 이름을 떼고 첫 짧은 열을 되살림(`책머리기하`).
    "연한" · "연한가장자리" = 흐린 쪽 잉크 문턱(`scan.INK_FAINT`)으로 잡은 읽는 기하 · 가장자리 기하 — 문턱이 올라가는 쪽만, 맨 뒤.
    "끝맞춤" = 그때까지 가장 잘 맞은 기하에서 꽉 찬 열끼리 위 · 아래 끝을 맞춤(`열끝맞춤기하`) — 맨 뒤.
               일치가 `다시볼일치` 를 넘어도 흔들린 열이 있으면 해 봄.
    "읽기정렬" · "읽기정렬가장자리" = 읽는 기하 · 가장자리 기하를 읽는 경로로 읽고 전사문과 편집 거리로 짝지음(`읽기정렬짝`) —
               글자 수를 열마다 박지 않아 빈 칸이 많은 판(절마다 새 열 · 양쪽 맞춤)도 맞댐. 맨 뒤.
    "격자" = 판짜임 열 간격으로 묶인 열을 가르고 빠진 열을 끼운 읽는 기하(`격자기하`)를 읽기 정렬로 — 열 찾기가 간격을 두세 배로 잡은 쪽. 맨 뒤.
    "읽기경로" = 인식과 같은 읽는 기하(가장자리 · 흐린 문턱 고르기, `읽기경로기하`)를 읽기 정렬로. 맨 뒤.
    "검출기" = 배운 글자 검출기의 상자를 읽기 정렬처럼(`검출기기하` · `검출기짝`) — `검출기` 를 줄 때만. 맨 뒤.
    후보가 앞 기하와 같으면 건너뜀.
    큰빼기 = 큰 활자 틀(`{{더크게|…}}` 책 이름) 안 글자를 빼고 맞대기. None 이면 일치가 모자라고 큰 활자 틀이 있을 때만 빼고도 해 봄.
             "부호" = 부호(`부호인가`)를 빼고 맞대기. None 이면 일치가 모자라거나 뺀 열이 남고 부호가 있을 때만(`부호빼기`).
    """
    if 제목 is None and 아는문헌(slug):
        제목 = corpus.heading_printed(slug)
    시도 = [제목] if 제목 is not None else [False, True]
    best = bestgeo = None
    확인모음 = {}                              # 전사 글자들(제목 · 큰빼기 갈래마다) → 어느 시도에선가 모델이 같게 읽은 글자 번호
    본열 = {}
    시도기록 = []

    def 기하요약(g):
        if g is None:
            return None
        return dict(열수=len(g.get("cols", [])), 단=g.get("단"),
                    자간=g.get("pitch"), 기본자간=g.get("xpitch"),
                    예상칸=g.get("est"), 열=g.get("cols"),
                    상자열=g.get("crop_cols"), 구간=g.get("spans"))
    큰있음 = any(re.search(r"\{\{\s*" + 이름 + r"\s*\|", raw) for 이름 in 큰틀)
    부호있음 = any(부호인가(g[0]) for g in _인쇄글자(raw, False, False, 윗주))
    정렬판들 = ("읽기정렬", "읽기정렬가장자리", "격자", "읽기경로", "검출기")
    # 단계 0 = 자르기 후보들(큰 활자 빼기까지) · 1 = 읽기 정렬(그래도 안 맞을 때만) · 2 = 읽기경로 · 부호 빼기는 맨 뒤
    # (뒤 후보가 90% 를 먼저 넘겨 앞 후보의 큰 활자 빼기 · 정렬을 막지 않게)
    차례 = (((0, [False, True]), (1, [False, True]), (2, [False, True]), (0, ["부호"]), (1, ["부호"]), (2, ["부호"]))
            if 큰빼기 is None else ((0, [큰빼기]), (1, [큰빼기]), (2, [큰빼기])))
    먼저 = 검출기먼저 and 검출기 is not None and "검출기" in 기하들
    if 먼저:
        기하들 = ("검출기",) + tuple(p for p in 기하들 if p != "검출기")
    for 단계, 빼기들 in 차례:
        for 빼기 in 빼기들:
            잘맞음 = best and (best[0].get("일치") or 0) >= 다시볼일치
            if 빼기 is True and 큰빼기 is None and (not 큰있음 or 잘맞음):
                continue                              # 큰 활자 틀이 없거나 이미 잘 맞음
            if 빼기 == "부호" and 큰빼기 is None and (not 부호있음 or not 부호빼기
                                                     or (잘맞음 and not (best[0].get("흔들린열") or best[0].get("뺀열")))):
                continue                              # 부호가 없거나 이미 잘 맞음 — 부호가 칸을 안 차지하는 판(권점 ｡ · 글자 옆 괄호)
            for 판 in 기하들:
                if (0 if 먼저 and 판 == "검출기" else 2 if 판 in ("읽기경로", "검출기") else 1 if 판 in 정렬판들 else 0) != 단계:
                    continue
                if best and (best[0].get("일치") or 0) >= 다시볼일치:
                    남은열 = best[0].get("흔들린열") or best[0].get("뺀열")
                    다시 = READ_RETRY and 판 is True and best[0].get("후보")
                    if not (남은열 and 판 in (True, "끝맞춤", *정렬판들)) and not 다시:
                        continue                      # 제외 열이 남으면 읽기 · 끝맞춤 · 읽기정렬로 복구
                if 판 in ("쪽자간", "본문", "연한본문", "본문열", "조각열", "가장자리", "연한구간", "책머리", "연한", "연한가장자리", "끝맞춤",
                         "읽기정렬", "읽기정렬가장자리", "격자", "읽기경로", "검출기"):
                    if 판 not in 본열:
                        if 판 == "검출기":
                            본열[판] = 검출기기하(mdl, ip)
                        elif 판 == "읽기경로":
                            본열[판] = 읽기경로기하(mdl, slug, ip, 설정)
                        elif 판 == "격자":
                            본열[판] = 격자기하(본열.get("읽기자료") or 기하(slug, ip, True, 설정=설정), 표준열간격(slug, 설정))
                        elif 판 == "읽기정렬":
                            본열[판] = 본열.get("읽기자료") or 기하(slug, ip, True, 설정=설정)
                        elif 판 == "읽기정렬가장자리":
                            if "가장자리" in 본열:
                                본열[판] = 본열["가장자리"]
                            else:
                                if "읽기" not in 본열:
                                    g0 = 기하(slug, ip, True, 설정=설정)
                                    본열["읽기"] = g0["cols"] if g0 else None
                                본열[판] = 가장자리기하(mdl, slug, ip, 설정, 본열["읽기"])
                        elif 판 in ("연한", "연한가장자리"):
                            if "연한" not in 본열:
                                g1 = 기하(slug, ip, True, 설정=설정, 잉크=None)
                                본열["연한"] = g1 if g1 is not None and g1.get("잉크", scan.INK) > scan.INK else None
                            if 판 == "연한가장자리":
                                본열[판] = (가장자리기하(mdl, slug, ip, 설정, 본열["연한"]["cols"], 잉크=None)
                                           if 본열["연한"] is not None else None)
                        elif 판 == "쪽자간":
                            본열[판] = 쪽자간기하(slug, ip, 설정)
                        elif 판 == "가장자리":
                            if "읽기" not in 본열:
                                g0 = 기하(slug, ip, True, 설정=설정)
                                본열["읽기"] = g0["cols"] if g0 else None
                            본열[판] = 가장자리기하(mdl, slug, ip, 설정, 본열["읽기"])
                        elif 판 == "연한구간":
                            본열[판] = 연한구간기하(bestgeo)
                        elif 판 == "끝맞춤":
                            본열[판] = 열끝맞춤기하(bestgeo)
                        elif 판 == "책머리":
                            바탕 = None if scan.HEAD_DROP else 본열.get("읽기자료")
                            if 바탕 is None:
                                with scan.머리떼기없이():       # 책 이름이 열 구간에 남아 있어야 찾음
                                    바탕 = 기하(slug, ip, True, 설정=설정)
                            본열[판] = 책머리기하(바탕)
                        elif 판 == "조각열":
                            본열[판] = 조각열기하(본열.get("읽기자료") or 기하(slug, ip, True, 설정=설정))
                        else:
                            if "본문" not in 본열:
                                본열["본문"] = 본문기하(본열.get("읽기자료") or 기하(slug, ip, True, 설정=설정))
                            if 판 == "연한본문":
                                본열[판] = 연한본문기하(본열["본문"])
                            elif 판 == "본문열":
                                본열[판] = 본문열기하(본열.get("읽기자료") or 기하(slug, ip, True, 설정=설정))
                    geo = 본열[판]
                    if geo is None:
                        continue
                    이전 = None
                    for kh in 시도:
                        글자들 = list(_인쇄글자(raw, kh, 빼기, 윗주))
                        if 이전 is not None and len(글자들) == 이전:
                            continue
                        이전 = len(글자들)
                        정렬판 = 판 in 정렬판들
                        짝 = (검출기짝 if 판 == "검출기" else 읽기정렬짝)(mdl, geo, 글자들) if 정렬판 else None
                        r = 맞대기(mdl, geo, 글자들, 경계=경계, 짝=짝)
                        r["기하"], r["제목"], r["큰빼기"], r["부호빼기"] = 판, kh, 빼기 is True, 빼기 == "부호"
                        if 판 in ("본문", "연한본문", "본문열", "조각열", "가장자리", "연한구간", "책머리", "연한", "연한가장자리", "끝맞춤",
                                 "읽기정렬", "읽기정렬가장자리", "격자", "읽기경로"):
                            r["_본문기하"] = geo
                        시도기록.append(dict(기하=판, 제목=kh, 큰빼기=빼기, 경계=경계,
                                          전사글자수=len(글자들), 일치=r.get("일치"),
                                          사유=r.get("사유"), 후보수=len(r.get("후보", [])),
                                          상세=기하요약(geo)))
                        확인모음.setdefault(tuple(g[0] for g in 글자들), set()).update(r.get("_같은번호", ()))
                        if best is None or (r.get("일치") or -1) > (best[0].get("일치") or -1):
                            best = (r, 글자들)
                            if 판 != "검출기":          # ⚠ 검출기 기하는 열 기하가 아님(`sm` 없음) — 끝맞춤 · 연한구간 바탕으로 안 씀
                                bestgeo = geo
                    continue
                판심, 조각 = 판 == "판심", 판 == "조각"
                읽기, 끝띠 = 판 is True or 판심 or 조각, 판 == "끝띠"
                if 끝띠 and "자르기" not in 본열:
                    g0 = 기하(slug, ip, False, 설정=설정)
                    본열["자르기"] = g0["cols"] if g0 else None
                if (판심 or 조각) and "읽기" not in 본열:
                    g0 = 기하(slug, ip, True, 설정=설정)
                    본열["읽기"] = g0["cols"] if g0 else None
                geo = 기하(slug, ip, 읽기, 끝띠=끝띠, 판심=False if 판심 else None, 설정=설정, 조각=조각문턱 if 조각 else None)
                if geo is None:
                    continue
                if 끝띠 and geo["cols"] == 본열.get("자르기"):
                    continue                          # 띠가 없는 쪽 — 자르는 기하와 같음
                if (판심 or 조각) and geo["cols"] == 본열.get("읽기"):
                    continue                          # 뗀 판심 열이 없는 쪽 · 조각 문턱이 안 켜진 쪽 — 읽는 기하와 같음
                if 읽기 and not 판심 and not 조각:
                    본열["읽기"] = geo["cols"]
                    본열["읽기자료"] = geo
                if not 읽기 and not 끝띠:
                    본열["자르기"] = geo["cols"]
                이전 = None
                for kh in 시도:
                    글자들 = list(_인쇄글자(raw, kh, 빼기, 윗주))
                    if 이전 is not None and len(글자들) == 이전:
                        continue                      # 제목이 없는 쪽 — 같은 것을 두 번 할 까닭이 없다
                    이전 = len(글자들)
                    r = 맞대기(mdl, geo, 글자들, 경계=경계)
                    r["기하"] = "판심" if 판심 else "조각" if 조각 else ("끝띠" if 끝띠 else ("읽기" if 읽기 else "자르기"))
                    r["제목"] = kh
                    r["큰빼기"], r["부호빼기"] = 빼기 is True, 빼기 == "부호"
                    시도기록.append(dict(기하=r["기하"], 제목=kh, 큰빼기=빼기, 경계=경계,
                                      전사글자수=len(글자들), 일치=r.get("일치"),
                                      사유=r.get("사유"), 후보수=len(r.get("후보", [])),
                                      상세=기하요약(geo)))
                    확인모음.setdefault(tuple(g[0] for g in 글자들), set()).update(r.get("_같은번호", ()))
                    if best is None or (r.get("일치") or -1) > (best[0].get("일치") or -1):
                        best = (r, 글자들)
                        bestgeo = geo
    if best is None:
        return dict(사유="스캔에서 열을 못 찾았습니다"), []
    best[0]["시도기록"] = 시도기록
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


def 방점대조(mdl, ip, 글자들, 그림=True):
    """방점 머리가 있는 모델(중세) — 검출기 길(`검출기`)로 읽은 글자를 전사(방점째)와 맞대 음절마다 방점을 견줌 → (후보, 견준 방점 글자 번호들).
    후보: 같게 읽은 한글 음절의 방점이 전사와 다름. 범위는 음절 + 뒤의 방점 글자(있으면) · 스캔 = 전사 음절 + 모델 방점.
    견준 방점: 후보로 낸 것 + 모델도 같은 방점으로 본 것(글자를 달리 읽었어도 같은 자리면). 다른데 못 미더워 안 낸 것은 안 넣음.
    모델에 방점이 없거나 검출기가 없으면 ([], None)."""
    if 검출기 is None or getattr(mdl, "방점있음", False) is not True:
        return [], None
    import difflib
    im = (ip if isinstance(ip, Image.Image) else Image.open(ip)).convert("L")
    줄 = 검출기(mdl, im) or []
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


def _한쪽본(mdl, slug, ip, raw, 제목=None, 그림=True, 경계=False, 기하들=(False, True, "끝띠", "판심", "쪽자간", "본문", "연한본문", "본문열", "조각열", "연한구간", "책머리", "가장자리", "조각", "연한", "연한가장자리", "끝맞춤", "읽기정렬", "읽기정렬가장자리", "격자", "읽기경로", "검출기"), 합의=True, 밀림=False, 깨진=False,
         설정=None, 누락=True, 윗주=False, 방점=True):
    """
    위키 원문(편집 상자의 본문) 한 쪽을 그 쪽 스캔과 맞댄다.
    방점 = 방점 머리가 있는 모델(중세)이면 방점이 다른 음절도 낸다(`방점후보`).
    제목 = 편·장 제목이 종이에 인쇄되는가. None 이면 아는 문헌은 그 설정, 모르는 문헌은 둘 다 해 보고 잘 맞는 쪽.
    합의 = '글자가 다름 · 모르는 자모' 를 다르게 한 번 더 잘라 확인(`c["합의"]`) — 경계 검출기 자르기(B), 안 되면 읽는 기하 + 검출기(C).
           진짜 오타는 어떻게 잘라도 남는다.
    밀림 = '빠짐 · 더 들어감' 도 낼까 — 헛경보가 많아 기본으로 끔.
    깨진 = 전사문만 보고 '깨진 글자'(`깨짐`)도 낼까 — 기본으로 끔(OCR 로 찾는 것만 냄).
    누락 = 독립 OCR와 다른 자르기가 모두 확인한 본문 중간 1~3글자 누락을 낸다.
    설정 = 파일마다 잰 문헌 설정(`기하` 참고) — 주면 slug 대신 그것으로 기하를 잡는다(Toolforge 서버).
    반환 dict — 후보마다 원문 자리(시작 · 끝)와 그림(data: 주소)을 붙인다.
    """
    _인쇄글자.cache_clear()                      # 기억은 이 부름 안에서만
    r, 글자들 = _한번(mdl, slug, ip, raw, 제목, 경계, 기하들, 설정=설정, 윗주=윗주)
    본문 = r.pop("_본문기하", None)
    다른확인 = r.pop("_다른확인", set())
    덜본 = r.pop("_덜본", [])
    r.pop("_같은번호", None)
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
    # 연한구간 · 책머리는 그것을 고른 쪽에서만 합의에도 씀. 읽기 정렬은 경계 검출기와 상관없이 같은 칸이라 합의에 안 씀(제 자신과 늘 같음)
    조건후보 = ("연한구간", "책머리", "연한", "연한가장자리", "끝맞춤", "읽기정렬", "읽기정렬가장자리", "격자", "읽기경로", "검출기")
    정렬후보 = ("읽기정렬", "읽기정렬가장자리", "격자", "읽기경로", "검출기")
    합의기하들 = tuple(p for p in 기하들 if p not in 조건후보 or (p == r.get("기하") and p not in 정렬후보))
    읽기합의 = (True, "판심", "본문", "연한본문", "본문열", "조각열", "가장자리", "조각")
    if r.get("기하") in 조건후보 and r["기하"] not in 정렬후보:
        읽기합의 += (r["기하"],)
    for 이름, 옵 in (("B", dict(경계=True, 기하들=합의기하들)), ("C", dict(경계=True, 기하들=읽기합의))):
        남은 = [c for c in 낱 if not c["합의"]]
        if not 합의 or not 남은:
            break
        r2, 글2 = _한번(mdl, slug, ip, raw, r["제목"], 큰빼기="부호" if r.get("부호빼기") else r.get("큰빼기", False), 설정=설정, 윗주=윗주, **옵)
        r["합의본"].append(이름)
        if r2.get("사유") or len(글2) != len(글자들):
            continue
        for c in 남은:
            c["합의"] = 같은후보(c, r2["후보"])

    # 깨진 글자 — 스캔과 상관없이(맞댄 상자가 있으면 그림도). 기본 끔(위 `깨진`)
    상자번호 = {k: j for j, k in enumerate(r.get("assign", []))}
    for k, g in (enumerate(글자들) if 깨진 else ()):
        왜 = 깨짐(g[0])
        if 왜 and not g[3]:
            r["후보"].append(dict(갈래="깨진글자", 번호=k, 상자번호=상자번호.get(k, -1), 전사=g[0], 스캔="",
                                 전사확률=0.0, 확신=0.0, 점수=0.0, 까닭=왜, 합의=True))
    # 누락 — 글자 수를 전사문에 맞추지 않은 독립 읽기로
    if 누락:
        import 누락대조
        geo = 본문 if 본문 is not None else 기하(slug, ip, 읽기=True, 설정=설정)
        if geo is not None and geo.get("끝맞춤") is not None and len(geo["끝맞춤"]) != len(geo["cols"]):
            geo = dict(geo, 끝맞춤=None)              # 열을 고친 후보 기하에 남은 옛 끝맞춤 구간(`읽기정렬짝` 과 같음)
        if geo is not None:
            for c in 누락대조.후보찾기(mdl, geo, 글자들, raw):
                c["상자번호"] = -1
                if c["갈래"] == "글자수":         # 같은 자리의 접힌 '글자가 다름' 은 이것으로 대신
                    r["후보"] = [x for x in r["후보"] if x["갈래"] not in 낱갈래 or x["합의"]
                                 or not c["번호"] - 1 <= x["번호"] <= c["끝번호"] + 1]
                if 그림:
                    c["그림"] = 조각그림(geo["image"], c["누락이웃"], 1)   # 앞뒤 한 칸씩 함께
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
        방후보, 견줌 = 방점대조(mdl, ip, 글자들, 그림)
        for c in 방후보:
            if c["번호"] not in 덮인:
                r["후보"].append(c)
            elif 견줌 is not None:
                견줌.discard(c["끝번호"])
        방점맞댐(r, 글자들, raw, 견줌)
    차례 = {"바뀜": 0, "모르는자모": 1, "깨진글자": 1, "방점": 1, "누락": 2, "글자수": 2, "빠짐": 2, "더들어감": 2}
    r["후보"].sort(key=lambda c: (not c["합의"], 차례[c["갈래"]], -c["점수"]))

    자리붙이기(r, 글자들)
    for c in r["후보"]:
        if c["갈래"] == "누락":
            continue                           # 글자가 없는 자리: 시작=끝과 앞뒤를 보존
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
