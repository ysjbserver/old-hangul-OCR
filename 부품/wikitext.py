# -*- coding: utf-8 -*-
"""
전사문 — 위키문헌 문법을 걷어내고 종이에 인쇄된 글자만 남긴다.
"""
import re

import numpy as np

# 버리는 틀 — 종이에 없거나 본문 열 밖(여백)에 인쇄됨
DROP = {"절", "marginNote", "nop", "upe", "여백", "점선 요약", "목차용 점선",
        "references", "reflist", "pagequality", "-"}
LAST  = {"왼쪽 여백"}                  # {{왼쪽 여백|2em|본문}} → 본문
JOIN  = {"분주",                        # {{분주|윗줄|아랫줄}} → 윗줄아랫줄
         "정음"}                        # {{정음|한자|독음}} → 한자독음
FIRST = {"u", "du", "wu", "물결밑줄", "밑줄", "더크게", "더더크게", "더더더크게", "더더더더크게",   # 첫 인자 = 본문(서식만 입힘)
         "크게", "작게", "가운데", "복원", "SIC", "sc", "글자크기",
         "C", "Sic", "쌍밑줄", "할주", "*", "오른쪽", "세로쓰기", "머리글자 장식",
         "드러냄표", "가늘게", "내어쓰기", "다크 모드 반전",
         "Suspect", "Reconstruct", "문자 주석", "Ruby",   # 첫 인자가 보이는 글 — Ruby 는 {{ruby|본문|곁글}}
         "윗주", "더 크게"}                                # {{윗주|본문|곁글}} — 곁글(작은 글)은 정답에서 뺌 · `더 크게` = `더크게`
# 일부러 안 넣음(버림): `더작게` · `더더작게` · `?` · `앵커` · `분수` · 숫자 인자 틀
FIRST_NOLATIN = {"오른쪽 띄우기"}           # 첫 인자 = 본문(열 아래에 붙여 찍힘) — 로마자가 들었으면 버림(가로로 찍힌 영문 곡명 등)
SECOND = {"색상", "배경색상", "배경 색상", "Color",   # {{색상|white|本義}} → 本義
          "윗주2"}                                   # {{윗주2|곁글|본문}} — 틀:윗주2 = {{윗주|{{{2}}}|{{{1}}}}}
VARIANT = {"이체자"}                       # {{이체자|정자|이체}} → 이체(종이 꼴) · {{이체자|정자}}(부호 없는 이체) → 정자 — 위키 화면과 같음
SPACED = {"자간"}                          # {{자간|2em|군|말}} → 군말 (둘째 · 셋째 인자)


def 틀이름(name):
    """MediaWiki 처럼 맞춘 틀 이름 — 밑줄 = 빈칸, 첫 글자 대소문자 무시(`sic` = `Sic`, `du` = `Du`)."""
    n = re.sub(r'[\s_]+', ' ', name).strip()
    return n[:1].upper() + n[1:]


_표 = {}


def 남길인자(name, n, 첫=""):
    """틀 하나 → 남길 인자 번호 목록(인자 n 개 · 첫 = 첫 인자의 글). `대조._틀남길것` 도 이것을 씀."""
    if not _표:                        # 처음 부를 때 이름을 맞춰 둠(표를 고치면 `_표.clear()`)
        for 이름, 표 in (("DROP", DROP), ("LAST", LAST), ("JOIN", JOIN), ("FIRST", FIRST),
                       ("SECOND", SECOND), ("SPACED", SPACED), ("FIRST_NOLATIN", FIRST_NOLATIN), ("VARIANT", VARIANT)):
            _표[이름] = {틀이름(x) for x in 표}
    k = 틀이름(name)
    if k in _표["DROP"] or k.startswith("왼쪽 여백/"):
        return []
    if k in _표["JOIN"]:   return list(range(min(n, 2)))
    if k in _표["LAST"]:   return [n - 1] if n else []
    if k in _표["FIRST"]:  return [0] if n else []
    if k in _표["FIRST_NOLATIN"]: return [0] if n and not re.search(r'[A-Za-z]', 첫) else []
    if k in _표["SECOND"]: return [1] if n > 1 else []
    if k in _표["SPACED"]: return list(range(1, min(n, 3)))
    if k in _표["VARIANT"]: return [1] if n > 1 else ([0] if n else [])
    return []                          # 모르는 틀은 서식·주석으로 보고 버린다


def _template(name, args):
    return "".join(args[i] for i in 남길인자(name, len(args), args[0] if args else ""))


주석 = re.compile(r'<!--.*?(?:-->|\Z)', re.S)          # HTML 주석(닫히지 않으면 끝까지) — 틀 · 태그보다 먼저 걷음
각주 = re.compile(r'<ref\b[^>]*?/>|<ref\b[^>]*>.*?</ref\s*>', re.S | re.I)   # <ref>편집자 각주</ref> — 안쪽 글째 뺌(종이에 없음)
_번호인자 = re.compile(r'\s*(\d+)\s*=')
_이름인자 = re.compile(r'^\s*[A-Za-z-]+\s*=')
번호인자최대 = 50


def 틀조각(s):
    """틀 안 글 `이름|인자|…` → [(시작, 끝), …](첫 조각 = 이름). `[[링크|표시]]` 안의 `|` 는 가르지 않음. `대조.인쇄글자` 도 씀."""
    out, a, 깊, i = [], 0, 0, 0
    while i < len(s):
        if s.startswith("[[", i):
            깊 += 1; i += 2; continue
        if 깊 and s.startswith("]]", i):
            깊 -= 1; i += 2; continue
        if s[i] == "|" and not 깊:
            out.append((a, i)); a = i + 1
        i += 1
    out.append((a, len(s)))
    return out


def 틀인자(s, 조각):
    """인자 조각 → 1, 2, … 차례의 인자 구간. `이름=` 은 버림 · `1=` `2=` 는 그 번호 자리(앞뒤 빈칸 뺌 · 뒤가 이김) · 빈 번호는 빈 구간."""
    자리, n = {}, 0
    for a, b in 조각:
        m = _번호인자.match(s, a, b)
        if m:
            k = int(m.group(1))
            if 1 <= k <= 번호인자최대:
                v, e = m.end(), b
                while v < e and s[v].isspace():
                    v += 1
                while e > v and s[e - 1].isspace():
                    e -= 1
                자리[k] = (v, e)
        elif not _이름인자.match(s[a:b]):
            n += 1
            자리[n] = (a, b)
    return [자리.get(k, (0, 0)) for k in range(1, max(자리) + 1)] if 자리 else []


# 표 문법 `{| … |}` — 칸 글자는 남기고 표시 · 속성만 걷음. 쪽에 `{|` 가 있을 때만.
_속성 = re.compile(r'^\s*[A-Za-z-]+\s*=')


def 표구간(t, 표):
    """표 문법 자리 → [(시작, 끝, [남길 (a, b) …]), …] (차례대로 · 겹치지 않음). `대조.인쇄글자` 도 이것을 씀."""
    if not 표:
        return []
    out = []
    for m in re.finditer(r'^[ \t]*(\{\||\|\}|\|-|\|\+|\||!)(.*)$', t, flags=re.M):
        a, b, s, 표시 = m.start(), m.end(), m.start(2), m.group(1)
        if 표시 in ("{|", "|-"):                   # 표 · 줄 속성 — 줄째
            out.append((a, b, []))
            continue
        if 표시 == "|}":                           # 표 끝 — 표시만
            out.append((a, s, []))
            continue
        칸들, p = [], s                            # 칸(`||`, 머리칸은 `!!` 도) — `속성 | 글자` 면 글자만
        for d in re.finditer(r'\|\||!!' if 표시 == "!" else r'\|\|', t[s:b]):
            칸들.append((p, s + d.start())); p = s + d.end()
        칸들.append((p, b))
        남길 = []
        for ca, cb in 칸들:
            i = t.find("|", ca, cb)
            if i >= 0 and _속성.match(t[ca:i]):
                ca = i + 1
            남길.append((ca, cb))
        out.append((a, b, 남길))
    return out


# 혼자 한 줄을 차지한 `오른쪽 띄우기` — 종이에서는 다음 줄 글의 아래에 찍히므로 그 뒤로 옮겨 읽는다. `대조.인쇄글자` 도 이것을 씀.
띄우기줄 = re.compile(r'^[ \t]*(\{\{\s*오른쪽[ _]띄우기\s*\|(?:[^{}]|\{\{[^{}]*\}\})*\}\})[ \t\r]*\n(?:[ \t\r]*\n)*([^\n]+)', re.M)


def 표있나(raw):
    return bool(re.search(r'(?<!\{)\{\|', raw))


def printed_text(t, keep_headings=False):
    """
    위키문헌 원문 → 인쇄된 글자만 이어 붙인 한 줄.

    keep_headings: `== 제목 ==` 을 살릴지(문헌 설정 `corpus.heading_printed`).
    ⚠ `대조.인쇄글자` 에 같은 정규식 — 고치면 둘 다.
    """
    t = 주석.sub('', t)
    t = 각주.sub('', t)
    표 = 표있나(t)
    t = re.sub(r'<noinclude>.*?</noinclude>', '', t, flags=re.S)
    t = 띄우기줄.sub(lambda m: m.group(2) + m.group(1), t)
    while True:                        # 안쪽 틀부터 하나씩 푼다
        m = re.search(r'\{\{([^{}]*)\}\}', t)
        if not m:
            break
        s = m.group(1)
        조각 = 틀조각(s)
        args = [s[a:b] for a, b in 틀인자(s, 조각[1:])]
        t = t[:m.start()] + _template(s[조각[0][0]:조각[0][1]], args) + t[m.end():]
    t = re.sub(r'^\s*=+\s*(.*?)\s*=+\s*$', (r'\1' if keep_headings else ''),
               t, flags=re.M)                            # 편·장 제목
    t = re.sub(r'^[ \t]*:+', '', t, flags=re.M)         # 줄 머리 `:` = 위키 들여쓰기
    t = re.sub(r'^[ \t]*-{4,}', '', t, flags=re.M)      # 줄 머리 `----` = 가로줄
    t = re.sub(r"'{2,}", '', t)                          # `''기울임''` · `'''굵게'''`
    t = re.sub(r'\[\[\s*(?:File|Image|파일|그림)\s*:[^\]]*\]\]', '', t, flags=re.I)        # 그림 링크 — 통째로
    t = re.sub(r'\[\[[^|\]]*\|([^\]]*)\]\]', r'\1', t)
    t = re.sub(r'\[\[([^\]]*)\]\]', r'\1', t)
    nt, p = [], 0                                        # 표 문법 (위 `표구간`)
    for a, b, 남길 in 표구간(t, 표):
        nt.append(t[p:a]); nt.extend(t[x:y] for x, y in 남길); p = b
    t = "".join(nt) + t[p:]
    t = re.sub(r'<[^>]+>', '', t)
    t = re.sub(r'&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z]+);', '', t)          # HTML 개체(&bull; · &nbsp; …) — 뺌
    return re.sub(r'[\s​]+', '', t)


def letters(s):
    """첫가끝 자모열(ᄆ+ᆞ+ᆷ)을 한 글자로 묶어 목록으로. 확장 초성(U+A960~)은 새 글자를 엶 · 확장 중 · 종성(U+D7B0~)은 붙음."""
    out, cur = [], ''
    for ch in s:
        o = ord(ch)
        tail = (0x1160 <= o <= 0x11FF) or (0xD7B0 <= o <= 0xD7FF)
        if tail and cur:
            cur += ch
        else:
            if cur: out.append(cur)
            cur = ch
    if cur: out.append(cur)
    return out


def page_letters(path, keep_headings=False):
    """전사문 파일 → (원문, 인쇄된 글자 목록)."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    return raw, letters(printed_text(raw, keep_headings))


# ── 첫가끝 ───────────────────────────────────────────────────────────
LBASE, VBASE, TBASE = 0x1100, 0x1161, 0x11A7


# 첫가끝으로 안 갈리는 글자 — 채움 문자로 세 조각에 싣는다(〇 → ○). 읽기.js `모델.글자` 짝.
특수글자 = {"ㅣ": ("ᅟ", "ᅵ", ""),
            "○": ("○", "ᅠ", ""), "〇": ("○", "ᅠ", ""),
            "々": ("々", "ᅠ", ""),
            "ㅅ": ("ᄉ", "ᅠ", ""),
            ",": (",", "ᅠ", ""), ".": (".", "ᅠ", "")}
# 칸을 차지하지만 결과에는 안 낼 부호 — 쉼표 칸(`,`)에 묶어 배우고 읽은 결과에서는 뺀다(`align.PUNCT_DROP`).
부호묶음 = ("(", ")", "「", "」", "【", "】", "｢", "｣")
부호묶기 = True       # False 면 묶지 않음(빈 조각 → 학습에서 빠짐)
# 환경 변수 OCR_부호묶기=0 이면 끔(학습 자식 프로세스까지 넘기려고)
import os as _os
if _os.environ.get("OCR_부호묶기") == "0":
    부호묶기 = False
특수표시 = {"ᅟᅵ": "ㅣ", "○ᅠ": "○", "々ᅠ": "々", "ᄉᅠ": "ㅅ", ",ᅠ": ",", ".ᅠ": "."}     # 모델이 읽은 조각 → 보여 줄 글자


def decompose(cl):
    """글자 한 개 → (초성, 중성, 종성). 종성이 없으면 빈 문자열."""
    if cl in 특수글자:
        return 특수글자[cl]
    if 부호묶기 and cl in 부호묶음:
        return 특수글자[","]
    if len(cl) == 1 and 0xAC00 <= ord(cl) <= 0xD7A3:       # 현대 완성형은 나눗셈으로
        i = ord(cl) - 0xAC00
        return (chr(LBASE + i // 588),
                chr(VBASE + (i % 588) // 28),
                chr(TBASE + i % 28) if i % 28 else '')
    L = V = T = ''                                          # 첫가끝은 범위로 갈라낸다
    if len(cl) > 1 and any(0xAC00 <= ord(ch) <= 0xD7A3 for ch in cl):   # 완성형 + 옛 종성(`쥬ᇰ` · 중세 전사) — 완성형을 풀어서
        cl = ''.join(''.join(c for c in decompose(ch)) if 0xAC00 <= ord(ch) <= 0xD7A3 else ch for ch in cl)
    for ch in cl:
        o = ord(ch)
        if   0x1100 <= o <= 0x115F or 0xA960 <= o <= 0xA97F: L += ch      # 확장 초성
        elif 0x1160 <= o <= 0x11A7 or 0xD7B0 <= o <= 0xD7CA: V += ch      # 확장 중성
        elif 0x11A8 <= o <= 0x11FF or 0xD7CB <= o <= 0xD7FF: T += ch      # 확장 종성
    return L, V, T


def 한자인가(c):
    if len(c) != 1:
        return False
    o = ord(c)
    return 0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x3134F


# ── 모델 클래스의 `codes` — torch(`ocr` · `ocr혼용`)와 ONNX(`onnx모델`)가 함께 씀 ──
def 자모번호(self, letters, decompose):
    """전사 글자들을 이 모델의 (초성, 중성, 종성) 번호로. 배운 적 없는 자모는 -1."""
    rL, rV, rT = [], [], []
    for c in letters:
        L, V, T = decompose(c)
        rL.append(self.iL.get(L, -1))
        rV.append(self.iV.get(V, -1))
        rT.append(self.iT.get(T, -1))
    return np.array(rL), np.array(rV), np.array(rT)


def 혼용번호(self, letters, decompose):
    """`자모번호` 와 같되 한자는 초성 표 뒤 자리(`nL + k`) + 빈 중성 · 종성."""
    rL, rV, rT = [], [], []
    for c in letters:
        if 한자인가(c) or c in self.iH:      # 한자표에 든 `々` 도 한자 길로
            h = self.iH.get(c, -1)
            rL.append(h + self.nL if h >= 0 else -1); rV.append(self.v빈); rT.append(self.t빈)
            continue
        L, V, T = decompose(c)
        rL.append(self.iL.get(L, -1)); rV.append(self.iV.get(V, -1)); rT.append(self.iT.get(T, -1))
    return np.array(rL), np.array(rV), np.array(rT)


def compose(L, V, T):
    """(초성, 중성, 종성) → 글자. 첫가끝으로 이어 붙인다."""
    return (L or '') + (V or '') + (T or '')
