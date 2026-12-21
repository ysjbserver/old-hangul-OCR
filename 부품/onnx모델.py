# -*- coding: utf-8 -*-
"""
ONNX 로 읽는 모델 — torch 없는 곳(Toolforge)에서 `ocr.Model` · `경계검출.검출기` 대신 씀.

모델 파일: 근대 · 중세 `국한문모델.onnx` · `글자표.json`(`혼용모델`) · 순한글 `옛한글모델.onnx`(`모델` · 실험용) · `경계검출.onnx` · 공용 상수 `설정.json`.
겉모습은 둘과 같게 — `align` · `대조.py` 가 그대로 받음:
  · `모델.read(im, boxes)` → (초성번호, 중성번호, 종성번호, 확신) — `ocr.Model.read` 와 같음(확신 = 세 머리 최댓값의 최솟값)
  · `모델.확률(im, boxes)` → 세 머리 확률 — `대조.확률읽기` 와 같음
  · `모델.letter` · `모델.codes` · `모델.Ls/Vs/Ts` · `모델.size`
  · `검출기.경계확률(g, x0, x1)` — `경계검출.검출기` 와 같음
  · `섞음모델(순한글, 국한문)` — '자동': 칸마다 섞어 읽음(겉모습은 위 모델과 같음)
⚠ 그림 오리기는 `ocr.Model.crops` · `경계검출.띠` 와 같은 PIL 셈이어야 함(고치면 셋 다).
⚠ `enable_cpu_mem_arena=False` 필수 — 켜면 메모리가 Toolforge 한도(512MB)를 넘음.
"""
import hashlib
import json
import os
from contextlib import contextmanager

import numpy as np
from PIL import Image
import onnxruntime as ort

from wikitext import 특수표시

경계폭 = 32           # `경계검출.폭` 과 같음


def _세션(경로, 스레드):
    so = ort.SessionOptions()
    so.intra_op_num_threads = 스레드
    so.inter_op_num_threads = 1
    so.enable_cpu_mem_arena = False
    return ort.InferenceSession(경로, so, providers=["CPUExecutionProvider"])


def _펴기(z):
    """소프트맥스(float32 — torch 와 같게)"""
    z = z.astype(np.float32)
    e = np.exp(z - z.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


class 모델:
    def __init__(self, 폴더, 스레드=1, 뭉치=64):
        with open(os.path.join(폴더, "설정.json"), encoding="utf-8") as f:
            v = json.load(f)
        self.설정 = v
        self.Ls, self.Vs, self.Ts = v["초성"], v["중성"], v["종성"]
        self.size = v["그림크기"]
        self.iL = {c: i for i, c in enumerate(self.Ls)}
        self.iV = {c: i for i, c in enumerate(self.Vs)}
        self.iT = {c: i for i, c in enumerate(self.Ts)}
        self.뭉치 = v.get("뭉치", 뭉치)          # 설정.json '뭉치'
        self.세션 = _세션(os.path.join(폴더, "옛한글모델.onnx"), 스레드)
        self.폴더 = 폴더
        self.dev = "onnx"
        self._기억 = []                       # [(그림 열쇠, {상자: (초, 중, 종 확률)})] — 최근 그림 `기억그림수` 장

    def crops(self, im, boxes):
        """`ocr.Model.crops` 와 같은 셈 — numpy (n, 1, size, size) float32"""
        X = np.zeros((len(boxes), 1, self.size, self.size), dtype=np.float32)
        for k, b in enumerate(boxes):
            X[k, 0] = np.asarray(im.crop((b[0]-4, b[1]-4, b[2]+4, b[3]+4))
                                 .resize((self.size, self.size)), dtype=np.float32)
        return (X / 255 - 0.5) / 0.5

    기억그림수 = 6        # 읽기 자간 고르기가 쪽 넷을 배율마다 되읽음
    기억상자수 = 40000    # 모든 그림을 합친 상자 한도

    def _그림기억(self, im):
        """이 그림의 {상자: 확률}(최근에 쓴 그림부터 `기억그림수` 장까지 둠)."""
        열쇠 = self._그림열쇠(im)
        d = next((d for k, d in self._기억 if k == 열쇠), {})
        self._기억 = [(열쇠, d)] + [x for x in self._기억 if x[0] != 열쇠][:self.기억그림수 - 1]
        return d

    def _줄이기(self, 기억, 쓴):
        """상자가 `기억상자수` 를 넘으면 오래된 그림부터, 그다음 이 그림에서 이번에 안 쓴 상자부터 버림."""
        n = sum(len(d) for _, d in self._기억)
        while n > self.기억상자수 and len(self._기억) > 1:
            n -= len(self._기억.pop()[1])
        if n > self.기억상자수:
            버릴 = [k for k in 기억 if k not in 쓴][:n - self.기억상자수]
            for k in 버릴:
                del 기억[k]

    def _그림열쇠(self, im):
        """그림 내용의 열쇠. 같은 그림 객체는 한 번만 해시함(최근 `기억그림수` 장 · 그림을 제자리에서 바꾸지 않을 때만 옳음)."""
        고정 = getattr(self, "_고정그림", None)
        if 고정 is not None and 고정[0] is im:
            return 고정[1]
        본 = getattr(self, "_열쇠기억", [])
        for i, (그림, 열쇠) in enumerate(본):
            if 그림 is im:
                if i:
                    본.insert(0, 본.pop(i))
                return 열쇠
        열쇠 = (im.size, im.mode, hashlib.blake2b(im.tobytes(), digest_size=16).digest())
        self._열쇠기억 = [(im, 열쇠)] + 본[:max(1, self.기억그림수) - 1]
        return 열쇠

    @contextmanager
    def 그림고정(self, im):
        """이 구간 동안 그림 내용 해시를 재사용(그림을 바꾸지 않을 때만 · 계산 잠금 안에서)."""
        이전 = getattr(self, "_고정그림", None)
        self._고정그림 = (im, self._그림열쇠(im))
        try:
            yield
        finally:
            self._고정그림 = 이전

    def _머리들(self, im, boxes, batch):
        # ⚠ 뭉치는 self.뭉치 를 넘지 않게 — 크면 ORT 메모리가 커짐
        batch = min(batch, self.뭉치)
        # 같은 상자는 한 번만 읽음 — 최근 그림들의 결과를 부름 사이에도 기억
        기억 = self._그림기억(im)
        열쇠들 = [tuple(int(v) for v in b) for b in boxes]
        새것 = list(dict.fromkeys(k for k in 열쇠들 if k not in 기억))
        for i in range(0, len(새것), batch):
            덩이 = 새것[i:i + batch]
            x = self.crops(im, 덩이)
            sL, sV, sT = (_펴기(z) for z in self.세션.run(None, {"x": x}))
            for j, k in enumerate(덩이):
                기억[k] = (sL[j], sV[j], sT[j])
        결과 = [np.stack([기억[k][m] for k in 열쇠들]) for m in range(3)]
        self._줄이기(기억, set(열쇠들))
        return 결과

    def read(self, im, boxes, batch=None):
        if not boxes:
            z = np.zeros(0, dtype=np.int64)
            return z, z, z, np.zeros(0)
        sL, sV, sT = self._머리들(im, list(boxes), batch or self.뭉치)
        cf = np.minimum(np.minimum(sL.max(1), sV.max(1)), sT.max(1))
        return sL.argmax(1), sV.argmax(1), sT.argmax(1), cf

    def 확률(self, im, boxes, batch=None):
        if not boxes:
            z = np.zeros((0, 1))
            return z, z, z
        return tuple(s.astype(np.float64) for s in self._머리들(im, list(boxes), batch or self.뭉치))

    def letter(self, l, v, t):
        s = self.Ls[l] + self.Vs[v] + self.Ts[t]
        return 특수표시.get(s, s)

    def codes(self, letters, decompose):
        rL, rV, rT = [], [], []
        for c in letters:
            L, V, T = decompose(c)
            rL.append(self.iL.get(L, -1))
            rV.append(self.iV.get(V, -1))
            rT.append(self.iT.get(T, -1))
        return np.array(rL), np.array(rV), np.array(rT)


def _한자인가(c):
    if len(c) != 1:
        return False
    o = ord(c)
    return 0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x3134F


class 혼용모델(모델):
    """'근대 국한문' 모델(머리 다섯: 갈래 K · 초 L · 중 V · 종 T · 한자 H). 폴더: `국한문모델.onnx` + `글자표.json`.

    한자는 초성 표 뒤 자리(`Ls[nL + k]`) + 빈 중성 · 종성으로 냄 — `Ls[l] + Vs[v] + Ts[t]` 가 곧 그 한자.
    확신 = 한글이면 min(갈래, 초, 중, 종), 한자면 min(갈래, 한자). ⚠ 파이토치 `ocr혼용` 과 같아야 함(고치면 둘 다).
    """

    def __init__(self, 폴더, 설정, 스레드=1):
        with open(os.path.join(폴더, "글자표.json"), encoding="utf-8") as f:
            v = json.load(f)
        self.설정 = 설정                                    # 공용 `설정.json`(스캔너비 · 뭉치)
        self.뭉치 = 설정.get("뭉치", 64)
        Ls, Vs, Ts, Hs = v["초성"], v["중성"], v["종성"], v["한자"]
        self.Hs, self.nL = Hs, len(Ls)
        self.Ls = list(Ls) + list(Hs)
        self.Vs = list(Vs) + ([""] if "" not in Vs else [])
        self.Ts = list(Ts) + ([""] if "" not in Ts else [])
        self.v빈, self.t빈 = self.Vs.index(""), self.Ts.index("")
        self.iL = {c: i for i, c in enumerate(Ls)}
        self.iV = {c: i for i, c in enumerate(Vs)}
        self.iT = {c: i for i, c in enumerate(Ts)}
        self.iH = {c: i for i, c in enumerate(Hs)}
        self.size = v["그림크기"]
        self.자간끝넘기 = v.get("자간끝넘기", True)            # false 면 `page.읽기자간고르기` 가 아래 끝을 안 넘음(중세) — `ocr혼용.load` 짝
        self.작은글자뺌 = v.get("작은글자뺌", True)            # false 면 검출기 길이 작은 글자(독음 · 협주)를 남김(중세) — `ocr혼용.load` 짝
        self.세션 = _세션(os.path.join(폴더, "국한문모델.onnx"), 스레드)
        출력들 = getattr(self.세션, "get_outputs", None)
        self.방점있음 = bool(출력들) and len(출력들()) >= 6        # 여섯째 출력 B = 방점 머리(중세) — `ocr혼용` 짝
        self.폴더 = 폴더
        self.dev = "onnx"
        self._기억 = []

    상위 = 64             # ⚠ 한자 확률은 상자마다 위 64개만 기억(나머지는 0) — 다 들면 메모리 한도를 넘음
    기억그림수 = 1        # 상자가 무거워 마지막 그림 하나만 — 읽기 자간 고르기는 쪽이 바뀔 때마다 다시 읽어 그만큼 느림
    기억상자수 = 20000    # 상자가 무거워 순한글보다 적게

    def _머리들(self, im, boxes, batch):
        # 최근 그림들의 (갈래 · 초 · 중 · 종 · 한자 위 64개 번호 · 확률)을 상자별로 기억
        batch = min(batch, self.뭉치)
        기억 = self._그림기억(im)
        열쇠들 = [tuple(int(v) for v in b) for b in boxes]
        새것 = list(dict.fromkeys(k for k in 열쇠들 if k not in 기억))
        K = self.상위
        for i in range(0, len(새것), batch):
            덩이 = 새것[i:i + batch]
            x = self.crops(im, 덩이)
            나온 = self.세션.run(None, {"x": x})
            sK, sL, sV, sT, sH = [_펴기(z) for z in 나온[:5]]
            pB = _펴기(나온[5]) if self.방점있음 else np.ones((len(덩이), 1), np.float32)
            sB, qB = pB.argmax(1), pB.max(1)
            k = min(K, sH.shape[1])
            번호 = np.argpartition(-sH, k - 1, axis=1)[:, :k]
            값 = np.take_along_axis(sH, 번호, axis=1)
            차례 = np.argsort(-값, axis=1, kind="stable")
            번호 = np.take_along_axis(번호, 차례, axis=1).astype(np.int32)
            값 = np.take_along_axis(값, 차례, axis=1)
            for j, 열 in enumerate(덩이):
                기억[열] = (sK[j], sL[j], sV[j], sT[j], 번호[j], 값[j], int(sB[j]), float(qB[j]))
        결과 = [np.stack([기억[k][m] for k in 열쇠들]) for m in range(6)]
        self._방점들 = np.array([기억[k][6] for k in 열쇠들], np.int64)
        self._방점확신 = np.array([기억[k][7] for k in 열쇠들], np.float32)
        self._줄이기(기억, set(열쇠들))
        return 결과

    def 방점(self, im, boxes, batch=None, 확신=False):
        """상자마다 방점(0 없음 · 1 한 점 · 2 두 점) — 방점 머리가 없는 모델이면 None. 같은 상자를 `read` 한 뒤면 기억에서.
        확신: (방점, 그 확률) 둘을 돌려줌(전사대조)."""
        if not self.방점있음:
            return None
        if not boxes:
            z = np.zeros(0, dtype=np.int64)
            return (z, np.zeros(0, np.float32)) if 확신 else z
        self._머리들(im, list(boxes), batch or self.뭉치)
        return (self._방점들, self._방점확신) if 확신 else self._방점들

    def read(self, im, boxes, batch=None):
        if not boxes:
            z = np.zeros(0, dtype=np.int64)
            return z, z, z, np.zeros(0)
        sK, sL, sV, sT, 번호, 값 = self._머리들(im, list(boxes), batch or self.뭉치)
        한 = sK[:, 1] > sK[:, 0]
        l = np.where(한, 번호[:, 0] + self.nL, sL.argmax(1))
        v = np.where(한, self.v빈, sV.argmax(1))
        t = np.where(한, self.t빈, sT.argmax(1))
        c = np.where(한, np.minimum(sK[:, 1], 값[:, 0]),
                     np.minimum(np.minimum(sK[:, 0], sL.max(1)), np.minimum(sV.max(1), sT.max(1))))
        return l, v, t, c

    def 확률(self, im, boxes, batch=None):
        """`대조.확률읽기` 용 — 세 머리 꼴(초 · 중 · 종). 갈래로 한글 · 한자를 가르고 그쪽 머리 확률 × 갈래 확률.
        한자는 초성 표 뒤 자리에, 중 · 종은 빈 자리만 1 — 1순위가 `read` 와 같음. 초성 표는 float32(큼)."""
        if not boxes:
            z = np.zeros((0, 1))
            return z, z, z
        sK, sL, sV, sT, 번호, 값 = self._머리들(im, list(boxes), batch or self.뭉치)
        n = len(sK)
        한 = sK[:, 1] > sK[:, 0]
        L = np.zeros((n, self.nL + len(self.Hs)), dtype=np.float32)
        V = np.zeros((n, len(self.Vs))); T = np.zeros((n, len(self.Ts)))
        하 = ~한
        L[하, :self.nL] = (sL[하].astype(np.float64) * sK[하, :1]).astype(np.float32)
        V[하, :sV.shape[1]] = sV[하]
        T[하, :sT.shape[1]] = sT[하]
        한줄 = np.flatnonzero(한)
        if len(한줄):
            L[한줄[:, None], self.nL + 번호[한줄]] = (값[한줄].astype(np.float64) * sK[한줄, 1:2]).astype(np.float32)
            V[한줄, self.v빈] = 1.0
            T[한줄, self.t빈] = 1.0
        return L, V, T

    def codes(self, letters, decompose):
        rL, rV, rT = [], [], []
        for c in letters:
            if _한자인가(c):
                h = self.iH.get(c, -1)
                rL.append(h + self.nL if h >= 0 else -1); rV.append(self.v빈); rT.append(self.t빈)
                continue
            L, V, T = decompose(c)
            rL.append(self.iL.get(L, -1)); rV.append(self.iV.get(V, -1)); rT.append(self.iT.get(T, -1))
        return np.array(rL), np.array(rV), np.array(rT)


class 섞음모델:
    """'자동' — 순한글로 읽고, 확신이 `물을문턱` 밑인 칸만 국한문 모델에 물어 한자면 그 칸을 국한문 글자로.
    한 번 읽는 상자 가운데 한자 칸이 `전환몫` 넘으면 전부 국한문으로. 글자표 = 순한글 표 뒤에 국한문 표(번호를 그만큼 밀어 냄).
    `확률` · `codes`(전사대조)는 순한글 그대로. `셈` = 읽은 칸 · 물은 칸 · 바꾼 칸 · 전환한 칸(부르는 쪽이 비우고 읽음)."""

    물을문턱 = 0.8
    전환몫 = 0.3
    국확신문턱 = 0.0      # 국한문 확신이 이 밑인 한자는 안 바꿈(0 = 끔)

    def __init__(self, 순, 국):
        self.순, self.국 = 순, 국
        self.Ls, self.Vs, self.Ts = list(순.Ls) + list(국.Ls), list(순.Vs) + list(국.Vs), list(순.Ts) + list(국.Ts)
        self.밈 = (len(순.Ls), len(순.Vs), len(순.Ts))
        self.셈 = dict(칸=0, 물음=0, 바꿈=0, 전환=0)

    def __getattr__(self, k):                      # 설정 · size · crops · 그림고정 · iL … 은 순한글 모델 것
        return getattr(self.__dict__["순"], k)

    def read(self, im, boxes, batch=None):
        boxes = list(boxes)
        L, V, T, c = self.순.read(im, boxes, batch)
        n = len(boxes)
        self.셈["칸"] += n
        물을 = np.flatnonzero(np.asarray(c) < self.물을문턱)
        if not len(물을):
            return L, V, T, c
        self.셈["물음"] += len(물을)
        kL, kV, kT, kc = self.국.read(im, [boxes[i] for i in 물을], batch)
        한 = np.array([_한자인가(self.국.letter(a, b, d)) and f >= self.국확신문턱 for a, b, d, f in zip(kL, kV, kT, kc)], dtype=bool)
        if not 한.any():
            return L, V, T, c
        oL, oV, oT = self.밈
        if 한.sum() >= self.전환몫 * n:             # 한자가 많은 쪽 — 전부 국한문으로
            self.셈["전환"] += n
            kL, kV, kT, kc = self.국.read(im, boxes, batch)
            return np.asarray(kL) + oL, np.asarray(kV) + oV, np.asarray(kT) + oT, np.asarray(kc)
        L, V, T, c = (np.array(x) for x in (L, V, T, c))
        c = c.astype(np.float64)
        j = 물을[한]
        L[j], V[j], T[j], c[j] = np.asarray(kL)[한] + oL, np.asarray(kV)[한] + oV, np.asarray(kT)[한] + oT, np.asarray(kc)[한]
        self.셈["바꿈"] += len(j)
        return L, V, T, c

    def letter(self, l, v, t):
        s = self.Ls[l] + self.Vs[v] + self.Ts[t]
        return 특수표시.get(s, s)

    def 확률(self, im, boxes, batch=None):
        return self.순.확률(im, boxes, batch)

    def codes(self, letters, decompose):
        return self.순.codes(letters, decompose)


def 띠(g, x0, x1):
    """`경계검출.띠` 와 같은 셈 — 쪽 그림(np.uint8 H×W)의 열 [x0, x1) → (띠, 배율)"""
    x0, x1 = max(0, int(x0)), min(g.shape[1], int(x1))
    s = 경계폭 / max(1, x1 - x0)
    h = max(8, int(round(g.shape[0] * s)))
    im = Image.fromarray(g[:, x0:x1]).resize((경계폭, h), Image.BICUBIC)
    return (np.asarray(im, dtype=np.float32) / 255.0 - 0.5) / 0.5, s


class 검출기:
    def __init__(self, 폴더, 스레드=1):
        self.세션 = _세션(os.path.join(폴더, "경계검출.onnx"), 스레드)

    def 경계확률(self, g, x0, x1):
        b, s = 띠(g, x0, x1)
        z = self.세션.run(None, {"x": b[None, None]})[0][0]
        p = 1.0 / (1.0 + np.exp(-z.astype(np.float64)))      # float64 — `경계검출.검출기` 와 같게
        ys = np.arange(g.shape[0]) * s
        return np.interp(ys, np.arange(len(p)), p)


def 설정읽기(폴더):
    """묶음 `모델/공용/설정.json` — 자르기 · 읽기 상수(스캔너비 · 뭉치 …)."""
    with open(os.path.join(폴더, "공용", "설정.json"), encoding="utf-8-sig") as f:
        return json.load(f)


def 끼우기(폴더, 스레드=1):
    """`폴더`(묶음의 `모델/`)에서 근대 모델(`혼용모델`)을 돌려주고, `align` 의 경계 검출기도 ONNX 것으로 끼움.
    폴더: `근대 국한문/`(국한문모델.onnx · 글자표.json) · `공용/`(경계검출.onnx · 설정.json)"""
    import align
    align._검출기 = 검출기(os.path.join(폴더, "공용"), 스레드)
    return 혼용모델(os.path.join(폴더, "근대 국한문"), 설정읽기(폴더), 스레드)


def 시대모델(폴더, 시대폴더, 스레드=1):
    """`폴더/<시대폴더>/`(국한문모델.onnx · 글자표.json — 예: `중세 국한문`)가 있으면 그 `혼용모델`, 없으면 None."""
    d = os.path.join(폴더, 시대폴더)
    if not os.path.isfile(os.path.join(d, "글자표.json")):
        return None
    return 혼용모델(d, 설정읽기(폴더), 스레드)
