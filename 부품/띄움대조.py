# -*- coding: utf-8 -*-
"""
전사대조 — 전사문의 띄어쓰기를 스캔의 글자 사이 빈틈과 견줌(모델 없이 · `대조.한쪽(띄움=True)` 일 때만).

검출기 줄과 전사문이 같게 읽힌 이웃 글자 쌍만 봄. 붙인 쌍 · 띄운 쌍의 빈틈 가운데값을 그 쪽 전사문으로 재고,
잉크 빈틈과 검출 상자 빈틈이 **둘 다** 다른 무리 쪽에 또렷이 붙은 쌍만 냄.
⚠ 열이 바뀌는 자리 · 줄바꿈 · 틀이나 부호가 낀 자리는 못 봄. 전사문과 스캔의 띄어쓰기가 통째로 다른 쪽(붙여 찍은 책 …)은 안 봄.
"""
import difflib
import unicodedata

import numpy as np

import align
from wikitext import decompose

최소쌍 = 8          # 붙인 쌍 · 띄운 쌍이 저마다 이만큼은 있어야
벌어짐 = 0.15       # 두 무리 빈틈 가운데값의 차(글자 높이 몫)가 이만큼은 돼야
띔문턱 = 0.7        # 붙인 쌍의 몫(0 = 붙은 무리 · 1 = 띄운 무리)이 이보다 크면 '스캔은 띄움'
붙문턱 = 0.3        # 띄운 쌍의 몫이 이보다 작으면 '스캔은 붙임'
섞임최대 = 0.1      # 다른 무리 쪽에 든 쌍이 이 몫을 넘으면 그 쪽은 안 봄
열최소 = 6          # 글자가 이보다 적은 열(벌려 찍은 제목)은 안 냄


def _몫(쌍들, 칸):
    붙 = [z[칸] for z in 쌍들 if not z["띔"]]
    띔 = [z[칸] for z in 쌍들 if z["띔"]]
    if len(붙) < 최소쌍 or len(띔) < 최소쌍:
        return None
    a, b = float(np.median(붙)), float(np.median(띔))
    return [(z[칸] - a) / (b - a) for z in 쌍들] if b - a >= 벌어짐 else None


def 고르기(쌍들):
    """쌍들 = [{잉크, 상자(빈틈 몫), 띔(전사문), 열, 열글자, 부호곁}] → ([(번호, 몫)], None) · 볼 수 없는 쪽이면 ([], 까닭)."""
    if sum(z["띔"] for z in 쌍들) < 최소쌍:
        return [], "전사문에 띄어 쓴 곳이 거의 없음"
    몫들 = [_몫(쌍들, k) for k in ("잉크", "상자")]
    if None in 몫들:
        return [], "원문 이미지에서 띄운 자리와 붙인 자리의 빈틈이 갈리지 않음"
    작, 큰 = [min(v) for v in zip(*몫들)], [max(v) for v in zip(*몫들)]
    if sum(큰[i] < 0.5 if z["띔"] else 작[i] > 0.5 for i, z in enumerate(쌍들)) > 섞임최대 * len(쌍들):
        return [], "원문 이미지와 전사문의 띄어쓰기가 많이 다름"
    열붙 = {}
    for i, z in enumerate(쌍들):
        if not z["띔"]:
            열붙.setdefault(z["열"], []).append(작[i])
    벌린열 = {c for c, v in 열붙.items() if np.median(v) > 0.5}     # 글자를 벌려 찍은 열
    out = []
    for i, z in enumerate(쌍들):
        if z["열글자"] < 열최소 or z["열"] in 벌린열 or z["부호곁"]:
            continue
        if 큰[i] < 붙문턱 if z["띔"] else 작[i] > 띔문턱:
            out.append((i, 큰[i] if z["띔"] else 작[i]))
    return out, None


def _열쇠(c):
    """완성형 · 자모 꼴을 한 꼴로 — 풀리지 않는 글자(한자 · 부호)는 NFC."""
    return "".join(decompose(c)) or unicodedata.normalize("NFC", c)


def 쌍모으기(글자들, raw, 줄, 원상자, 차례줄=None, 방점글자=()):
    """줄 = 검출기 줄(종이 차례) · 원상자 = {모델에 준 상자: 검출 상자} · 차례줄 = 전사문 차례로 늘어놓은 줄(있으면 맞대기는 그것으로)."""
    import 글자검출
    그림 = 줄["그림"]
    빈틈 = {}
    for c, z in enumerate(줄["줄"]):
        상 = [tuple(b) for b in z[2]]
        if len(상) < 2 or any(b not in 원상자 for b in 상):
            continue
        원 = [원상자[b] for b in 상]
        칸 = 글자검출.칸상자(원)
        h = float(np.median([b[3] - b[1] for b in 칸]))
        잉 = align.빈틈값(z[0], 칸, [align._잉크위아래(그림, b) for b in 칸])
        for k, x in enumerate(잉):
            if x is not None and h > 0:
                빈틈[상[k], 상[k + 1]] = (x, (원[k + 1][1] - 원[k][3]) / h, c, len(상), k)
    R = [(글, tuple(b)) for z in (차례줄 or 줄["줄"]) for 글, b in zip(z[0], z[2])]
    T = [k for k, g in enumerate(글자들) if g[0] not in 방점글자]
    sm = difflib.SequenceMatcher(None, [_열쇠(g) for g, _ in R], [_열쇠(글자들[k][0]) for k in T], autojunk=False)
    out = []
    for p, q, m in sm.get_matching_blocks():
        for j in range(m - 1):
            v = 빈틈.get((R[p + j][1], R[p + j + 1][1]))
            k, k2 = T[q + j], T[q + j + 1]
            앞끝 = 글자들[k2 - 1][2]                     # 방점이 붙었으면 방점 뒤
            사이 = raw[앞끝:글자들[k2][1]]
            if v is None or 글자들[k][3] or 글자들[k2][3] or 사이 and (not 사이.isspace() or "\n" in 사이):
                continue
            out.append(dict(잉크=v[0], 상자=v[1], 띔=bool(사이), 열=v[2], 열글자=v[3], 칸=v[4],
                            부호곁=any(unicodedata.category(글자들[n][0][0])[0] == "P" for n in (k, k2)),
                            번호=k, 끝번호=k2, 시작=앞끝, 끝=글자들[k2][1]))
    return out


def 후보찾기(글자들, raw, 그림, 줄, 원상자, 차례줄=None, 방점글자=()):
    """→ (후보들, 본 쌍 수, 못 본 까닭). 후보 범위는 두 글자 사이 — 빈칸이면 지울 곳(스캔 "") · 비었으면 넣을 곳(스캔 " ")."""
    if not 줄 or not 원상자:
        return [], 0, "글자 검출기가 없음"
    쌍들 = 쌍모으기(글자들, raw, dict(그림=np.asarray(그림), 줄=줄), 원상자, 차례줄, 방점글자)
    고른, 까닭 = 고르기(쌍들)
    out = []
    for i, 몫 in 고른:
        z = 쌍들[i]
        상 = [tuple(b) for b in 줄[z["열"]][2]]
        a, b = 상[z["칸"]], 상[z["칸"] + 1]
        덮 = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
        확 = min(1.0, max(0.0, 1 - 몫 if z["띔"] else 몫))
        out.append(dict(갈래="띄움", 번호=z["번호"], 끝번호=z["끝번호"], 상자번호=-1, 누락상자=list(덮),
                        시작=z["시작"], 끝=z["끝"], 전사=raw[z["시작"]:z["끝"]], 스캔="" if z["띔"] else " ",
                        앞="".join(g[0] for g in 글자들[max(0, z["끝번호"] - 5):z["끝번호"]]),
                        뒤="".join(g[0] for g in 글자들[z["끝번호"]:z["끝번호"] + 5]),
                        전사확률=1 - 확, 확신=확, 점수=확, 합의=True,
                        _상자들=상[:z["칸"]] + [덮] + 상[z["칸"] + 2:], _상자=z["칸"]))
    return out, 0 if 까닭 else len(쌍들), 까닭
