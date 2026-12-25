# -*- coding: utf-8 -*-
"""
옛한글 OCR — Toolforge 웹 도구

위키문헌 소도구(OCR · 전사대조)와 영역 지정 화면이 묻는 서버. 셈은 `부품/` 그대로, 모델은 `onnx모델.py`(ONNX · CPU).
⚠ 만들어진 사본 — 손으로 고치지 말 것(원본 `근원/툴포지/app.py`).

돌리기
  · Toolforge — `Procfile` 의 gunicorn 이 `app:app` 을 띄움(포트 8000)
  · 내 컴퓨터 — `python old-hangul-ocr-toolforge/app.py` → http://localhost:8761/

주소
  /                       첫 화면(쓰는 법)
  /ocr.js  /소도구.js       OCR 소도구(서버 주소를 스스로 채움)
  /compare.js /전사대조.js  전사대조 소도구
  /area/ /영역지정/          영역 지정 화면 (/region/ → /area/)
  GET  /api/inspect?file=     파일의 판형 · 자간비 · 판짜임 (처음 한 번 뒤에서 잼 — 끝날 때까지 되물음)
  POST /api/reinspect       {file}                  → 기억한 판형을 버리고 다시 잼(끝까지는 /api/inspect 로)
  POST /api/read            {file, page}            → OCR 결과
  POST /api/compare         {file, page, text}      → 전사대조 결과
  POST /api/boxes           {file, page, boxes}     → 상자마다 글자(영역 지정 화면)
  POST /api/edge            {file, page, x0, x1}    → 열의 글자 경계 확률(영역 지정 화면)
  POST /api/area-read       {file, page, width, height, model} → 쪽 전체의 글자·확신·상자·빈(뒤를 띄우는가)(영역 지정 화면)
  POST /api/detect          {file, page, box?, model?} → 글자 검출 상자들(영역 지정 화면 — 쪽 전체 또는 box 안)
  GET  /api/tables?model=   그 모델의 글자표(번호 → 글자)
  GET  /api/health          모델 · 판 정보
  선택 값 — model("modern" 근대 · 기본 — 옛 이름 hangul · hanmun · auto 도 받음 · "medieval" 중세 — `모델/중세 국한문/` 이 있을 때) ·
    styles(/api/read — true 면 밑줄 · 쌍밑줄 · 물결밑줄을 위키 틀로 · /api/compare — true 면 그 틀도 견줌, 둘 다 기본 끔) ·
    spacing(/api/read — false 면 띄어쓰기 감지 끔 · /api/compare — true 면 띄어쓰기도 견줌, 기본 끔). 단은 늘 자동(tiers · /api/area-read 의 ratio 는 무시)
"""
import hashlib
import json
import os
import re
import sys

# 서버가 불러오는 부품의 바이트코드 캐시를 만들지 않음.
sys.dont_write_bytecode = True

import tempfile
import threading
import time
import traceback
import urllib.parse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

여기 = os.path.dirname(os.path.abspath(__file__))
os.chdir(여기)
for p in (여기, os.path.join(여기, "부품")):      # 부품/ — 엔진 · 대조(전사대조) · step1_collect
    if p not in sys.path:
        sys.path.insert(0, p)
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

import numpy as np
from PIL import Image

import align
import page
import scan
import onnx모델
import step1_collect
from 표시 import 줄글월, 표시문턱
import 대조
import 곁글지움
import 글자검출
import 서식
import 윗주

켠때 = time.time()
정적 = os.path.join(여기, "정적")
스레드 = int(os.environ.get("OCR_THREADS", "1"))
캐시 = os.environ.get("OCR_CACHE") or os.path.join(tempfile.gettempdir(), "oldhangul-ocr")
캐시최대 = int(os.environ.get("OCR_CACHE_FILES", "1500"))     # 스캔 그림을 이만큼 넘게 두지 않음(오래된 것부터 지움)
캐시최대바이트 = int(os.environ.get("OCR_CACHE_MB", "2048")) * 2**20   # 스캔 그림을 모두 합쳐 이만큼 넘게 두지 않음
캐시정리간격 = 30                    # 캐시 폴더를 훑는 간격(초)
os.makedirs(캐시, exist_ok=True)

모델 = onnx모델.끼우기(os.path.join(여기, "모델"), 스레드)       # 근대 모델(`모델/근대 국한문/`) · 상수는 `모델/공용/설정.json`
중세모델 = onnx모델.시대모델(os.path.join(여기, "모델"), "중세 국한문", 스레드)   # 중세 모델(`모델/중세 국한문/` — 없으면 None)
너비 = 모델.설정.get("스캔너비", 1920)
계산 = threading.Lock()            # CPU 가 적어 모델 셈은 한 번에 하나씩
_곁글파일 = os.path.join(여기, "모델", "공용", "곁글검출.onnx")
곁글검출 = 곁글지움.검출기(_곁글파일, 스레드) if os.path.exists(_곁글파일) else None   # 없으면 곁글 지우기 · 윗주 가르기 없이
_서식파일 = os.path.join(여기, "모델", "공용", "밑줄판별.onnx")
서식망 = 서식.판별기(_서식파일, 스레드) if os.path.exists(_서식파일) else None       # 서식 감지(styles) — 없으면 요청해도 서식 없이
# 글자 검출기 — 인식 · 영역 자동 읽기는 이 길로만, 전사대조는 기하 후보 하나로. 없거나 `OCR_DETECTOR=0` 이면 인식 · 영역 자동 읽기는 404
_검출파일 = os.path.join(여기, "모델", "공용", "글자검출.onnx")
검출망 = (글자검출.불러(_검출파일, 스레드=스레드, 아레나=False)
         if os.path.exists(_검출파일) and os.environ.get("OCR_DETECTOR", "1") != "0" else None)
_중세검출파일 = os.path.join(여기, "모델", "중세 국한문", "글자검출.onnx")      # 중세 모델이 쓰는 검출기(없으면 공용)
중세검출망 = (글자검출.불러(_중세검출파일, 스레드=스레드, 아레나=False)
              if 검출망 is not None and 중세모델 is not None and os.path.exists(_중세검출파일) else None)


def 모델검출망(m):
    """글자 모델 m 이 쓰는 글자 검출기 — 중세는 제 것, 그 밖은 공용 · 검출기를 안 쓰면 None. 파일 살피기(윗주 책 판정)는 늘 공용."""
    return 중세검출망 if 검출망 is not None and 중세검출망 is not None and m is 중세모델 else 검출망


if 검출망 is not None:
    대조.검출기 = lambda m, im: 글자검출.읽기(m, 모델검출망(m), im, 원상자=True)
계산동시 = int(os.environ.get("OCR_QUEUE", "3"))    # 모델 셈을 하거나 기다리는 요청 수 — 넘으면 503
_계산자리 = threading.BoundedSemaphore(계산동시)
요청동시 = int(os.environ.get("OCR_REQUESTS", "3"))   # 무거운 요청(파일 정보 · 스캔 받기 · 셈) 수 — 넘으면 503(gunicorn 스레드 수보다 작게 · health · 정적 파일 몫을 남김)
_요청자리 = threading.BoundedSemaphore(요청동시)


def _무겁게(일, *a):
    """무거운 요청 전체(받기 포함) — `요청동시` 를 넘으면 기다리지 않고 503."""
    if not _요청자리.acquire(blocking=False):
        raise 손님오류("서버가 다른 요청들을 처리하느라 바쁩니다 — 잠시 뒤에 다시", 503, {"상태": "붐빔"})
    try:
        return 일(*a)
    finally:
        _요청자리.release()


@contextmanager
def 계산차례():
    """요청의 모델 셈 — 기다리는 요청이 `계산동시` 를 넘으면 기다리지 않고 503."""
    if not _계산자리.acquire(blocking=False):
        raise 손님오류("서버가 다른 요청들을 처리하느라 바쁩니다 — 잠시 뒤에 다시", 503, {"상태": "붐빔"})
    try:
        with 계산:
            yield
    finally:
        _계산자리.release()

# 요청 · 일의 한도(넘으면 400 · 503)
요청최대바이트 = 1_000_000
본문최대글자 = 20_000                # /api/compare 의 text(한 쪽 원문 — 길수록 맞대는 셈이 가파르게 늚)
그림최대바이트 = 30 * 1024 * 1024    # 받는 스캔 한 장
그림최대세로배 = 4                   # 너비를 맞춘 뒤 높이 ≤ 너비 × 이 값
원본최대화소 = 40_000_000            # 줄이기 전 원본
살피기동시 = 1                       # 판형 살피기를 함께 돌리는 수
오류유지 = 30                        # 살피기 오류를 이 초 동안 그대로 알림(그 뒤 부르면 다시 살핌)
살피기대기 = 8                       # 그 밖에 기다리게 둘 수 — 넘으면 503
기억최대 = 2000                      # 파일 정보를 기억하는 파일 수
파일정보유지 = 600                   # 파일 정보(쪽수 · 해시)를 다시 묻는 간격(초) — 같은 이름으로 새로 올린 파일을 알아챔
판형기억최대 = 10_000               # 판형 기억 파일 수(넘으면 오래 안 쓴 것부터 지움)
판형기억날수 = 365                  # 이 날수 동안 안 쓴 판형 기억은 지움
판형기억쓰기간격 = 600              # 쓴 날만 바뀌었을 때 파일에 다시 쓰는 간격(초)
그림호스트 = {"upload.wikimedia.org", "thumb.wikimedia.org"}   # 스캔을 받을 수 있는 곳
_받기제한 = threading.BoundedSemaphore(step1_collect.WORKERS)   # 위키미디어에서 함께 받는 수(살피기 · 요청 모두)
# 사람이 기다리는 서버 — 받기 실패는 최악 1분 40초쯤에 끝냄(3번 · 30초 · 쉼 10초 이하). 자료 모으기는 6번 · 90초 · 60초 그대로
step1_collect.시도수, step1_collect.응답대기, step1_collect.최대대기 = 3, 30, 10

# 글자 모델 — 열쇠 → 화면 이름 · 모델(`onnx모델.혼용모델`) · 켤 때 불러 둠
# 옛 이름(hangul · hanmun · auto)은 별칭(옛 소도구 · 기억된 값). 화면은 모델이 둘 이상일 때만 고르기를 보임
모델이름들 = {"modern": "근대"}
모델별칭 = {"hangul": "modern", "hanmun": "modern", "auto": "modern"}
기본모델 = "modern"
_모델들 = {"modern": 모델}
if 중세모델 is not None:
    모델이름들["medieval"] = "중세"
    _모델들["medieval"] = 중세모델
검출모델들 = set(모델이름들)              # 검출기로 읽는 모델(/api/health 가 알림)
_모델잠금 = threading.Lock()


def 모델열쇠(이름):
    """요청의 model → 모델 열쇠(빈 값은 기본 · 옛 이름은 별칭)."""
    if 이름 is None or 이름 == "":
        return 기본모델
    if not isinstance(이름, str) or 모델별칭.get(이름, 이름) not in 모델이름들:
        raise 손님오류("모르는 모델입니다: " + str(이름)[:40])
    return 모델별칭.get(이름, 이름)


def 모델얻기(이름):
    return _모델들[모델열쇠(이름)]


판정보 = {}
try:
    with open(os.path.join(여기, "판.json"), encoding="utf-8") as f:
        판정보 = json.load(f)
except Exception:
    pass


# ── 스캔 받기 ────────────────────────────────────────────────────────
# ⚠ 여러 쪽 파일은 API 가 요청한 너비를 무시함 → 주소를 한 번 받아 `/page{쪽}-1920px-` 만 갈아 끼움
_파일정보 = {}
_파일정보때 = {}                          # 파일 → 물은 때(없으면 늘 새것으로 봄)
_파일잠금 = threading.Lock()


def 파일정보(파일):
    """{여러쪽, 쪽수, 해시, 틀(여러 쪽 파일) | 주소(한 장짜리)}. `파일정보유지` 초마다 다시 물음(못 물으면 옛 정보)."""
    with _파일잠금:
        옛 = _파일정보.get(파일)
        if 옛 is not None and time.time() - _파일정보때.get(파일, time.time()) < 파일정보유지:
            return 옛
    try:
        r = step1_collect.api(action="query", prop="imageinfo", titles="File:" + 파일,
                              iiprop="url|size|mime|sha1", iiurlwidth=500, iiurlparam="page1-500px")
    except Exception:
        if 옛 is None:
            raise
        return 옛
    ii = (r.get("query", {}).get("pages") or [{}])[0].get("imageinfo")
    if not ii:
        raise 손님오류(f"위키미디어 공용에서 파일을 찾지 못했습니다: {파일}")
    ii = ii[0]
    m = ii.get("mime") or ""
    if m and not (m.startswith("image/") or m == "application/pdf"):
        raise 손님오류(f"그림 · PDF · DjVu 파일이 아닙니다({m}): {파일}")
    u = (ii.get("thumburl") or ii.get("url") or "").split("?")[0]
    if "/page1-500px-" in u:
        v = dict(여러쪽=True, 쪽수=ii.get("pagecount") or 0, 틀=u.replace("/page1-500px-", f"/page{{N}}-{너비}px-", 1))
    else:                                       # 한 장짜리 그림 — 1920px 썸네일(원본이 작으면 원본)
        r2 = step1_collect.api(action="query", prop="imageinfo", titles="File:" + 파일, iiprop="url", iiurlwidth=너비)
        ii2 = r2["query"]["pages"][0]["imageinfo"][0]
        v = dict(여러쪽=False, 쪽수=1, 주소=(ii2.get("thumburl") or ii2["url"]).split("?")[0])
    v["해시"] = ii.get("sha1") or ""
    주소 = v.get("틀") or v.get("주소")
    if urllib.parse.urlsplit(주소).hostname not in 그림호스트:
        raise 손님오류("위키미디어 공용의 그림 주소가 아닙니다")
    with _파일잠금:
        _파일정보.pop(파일, None)              # 새로 물은 것을 맨 뒤로
        _파일정보[파일] = v
        _파일정보때[파일] = time.time()
        while len(_파일정보) > 기억최대:
            _파일정보때.pop(next(iter(_파일정보)), None)
            del _파일정보[next(iter(_파일정보))]
    return v


def _캐시정리():
    """스캔 그림이 `캐시최대` 장이나 `캐시최대바이트` 를 넘으면 오래된 것부터 지움(조금 더 지워 자주 돌지 않게)."""
    파일들, 합 = [], 0
    for 뿌리, _, 이름들 in os.walk(캐시):
        for n in 이름들:
            if n.endswith((".jpg", ".png")):
                p = os.path.join(뿌리, n)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                파일들.append((st.st_mtime, st.st_size, p))
                합 += st.st_size
    if len(파일들) <= 캐시최대 and 합 <= 캐시최대바이트:
        return
    파일들.sort()
    남길수, 남길바이트 = max(0, 캐시최대 - 100), 캐시최대바이트 * 9 // 10
    수 = len(파일들)
    for _, 크기, p in 파일들:
        if 수 <= 남길수 and 합 <= 남길바이트:
            break
        try:
            os.remove(p)
        except OSError:
            pass
        수, 합 = 수 - 1, 합 - 크기


try:                                    # 리눅스(glibc)만 — 다 쓴 메모리를 운영체제에 돌려줌
    import ctypes
    _malloc_trim = ctypes.CDLL("libc.so.6").malloc_trim
except (OSError, AttributeError):
    _malloc_trim = None


def 메모리돌려주기():
    """살피기 · 읽기를 마칠 때 부름."""
    if _malloc_trim:
        _malloc_trim(0)


def 기억비우기():
    """쪽마다 둔 셈 기억(스캔 그림 · 경계 · 잉크 · 상자 확률)을 비움 — 살피기 앞뒤(살피기 쪽은 읽을 쪽과 거의 안 겹침)."""
    with _그림잠금:
        _그림들.clear()
    with scan._그림잠금:
        scan._그림기억.clear()
    scan._가름기억.clear()
    align._경계기억 = []
    align._잉크판기억 = []
    with _모델잠금:
        for m in {id(m): m for m in [모델, *_모델들.values()]}.values():
            m._기억 = []
            m._열쇠기억 = []


def 쪽검사(정보, 쪽):
    """쪽 번호가 그 파일에 있는지 — 없으면 400. 한 장짜리는 1쪽뿐, 여러 쪽은 1~쪽수."""
    if isinstance(쪽, bool) or not isinstance(쪽, int) or 쪽 < 1:
        raise 손님오류("page(쪽 번호)는 1 이상의 정수여야 합니다")
    if not 정보["여러쪽"]:
        if 쪽 != 1:
            raise 손님오류(f"이 파일은 한 장짜리 그림이라 1쪽만 있습니다(요청 {쪽}쪽)")
    elif 정보["쪽수"] and 쪽 > 정보["쪽수"]:
        raise 손님오류(f"이 파일은 {정보['쪽수']}쪽까지입니다")


def _크기검사(w, h):
    """원본 크기 (w, h) — 너비를 맞춘 뒤 너무 길거나 원본이 너무 크면 400."""
    if w < 1 or h < 1 or w * h > 원본최대화소 or h > 그림최대세로배 * w:
        raise 손님오류(f"원문 이미지의 크기({w}×{h})가 처리 한도를 넘습니다")


def 스캔(파일, 쪽):
    """그 쪽 스캔의 로컬 경로(받아 둠). 1920px."""
    정보 = 파일정보(파일)
    쪽검사(정보, 쪽)                       # 캐시 폴더를 만들기 전에
    열쇠 = 파일 + ("\n" + 정보["해시"] if 정보.get("해시") else "")    # 새로 올린 파일은 다른 폴더
    d = os.path.join(캐시, hashlib.sha1(열쇠.encode("utf-8")).hexdigest()[:16])
    os.makedirs(d, exist_ok=True)
    try:
        if 정보["여러쪽"]:
            p = os.path.join(d, f"{쪽:04d}.jpg")
            with _받기제한:
                r = step1_collect.fetch_one(정보["틀"], 쪽, p, 최대=그림최대바이트)
            if r not in ("ok", "skip"):
                raise 손님오류(f"원문 이미지를 받지 못했습니다({r}) — {파일} {쪽}쪽")
            with Image.open(p, formats=("JPEG",)) as im:     # 여러 쪽 파일의 쪽 그림 — JPEG 만
                크기 = im.size
            try:
                _크기검사(*크기)
            except 손님오류:
                os.remove(p)
                raise
        else:
            p = os.path.join(d, "0001.png")
            with _한장잠금(p):                 # 같은 그림을 동시에 받지 않게(다른 그림은 따로) · 다 쓴 뒤 옮김(반쯤 쓴 그림을 읽지 않게)
                if not os.path.exists(p):
                    with _받기제한:
                        b = step1_collect._open(정보["주소"], 최대=그림최대바이트)
                    try:
                        원 = Image.open(__import__("io").BytesIO(b), formats=한장꼴)   # 누구나 올린 원본일 수 있음 — 꼴을 좁힘
                    except Image.UnidentifiedImageError:
                        raise 손님오류(f"이 그림 꼴은 읽지 못합니다({', '.join(한장꼴)} 만): {파일}")
                    with 원:
                        _크기검사(*원.size)          # 픽셀을 풀기 전에
                        im = 원.convert("L")
                    if im.size[0] != 너비:
                        im = im.resize((너비, round(im.size[1] * 너비 / im.size[0])), Image.BICUBIC)
                    im.save(p + ".part", "PNG")
                    os.replace(p + ".part", p)
    except step1_collect.너무큼:
        raise 손님오류(f"원문 이미지 파일이 처리 한도({그림최대바이트 // 2**20}MB)보다 큽니다")
    os.utime(p)
    if time.time() - _정리때[0] >= 캐시정리간격 and r_정리.acquire(blocking=False):
        try:
            _정리때[0] = time.time()
            _캐시정리()
        finally:
            r_정리.release()
    return p


def 진단정보(파일, 쪽, 경로, 결과):
    """전사대조에 쓴 스캔 · 서버 판을 재현할 짧은 정보."""
    정보 = 파일정보(파일)
    주소 = 정보["틀"].replace("{N}", str(쪽)) if 정보["여러쪽"] else 정보["주소"]
    with open(경로, "rb") as f:
        그림바이트 = f.read()
    with Image.open(경로) as im:
        크기 = [int(im.width), int(im.height)]
    진단 = {
        "파일": 파일,
        "쪽": int(쪽),
        "주소": 주소,
        "캐시": hashlib.sha256(경로.encode("utf-8")).hexdigest()[:16],
        "크기": 크기,
        "그림해시": hashlib.sha256(그림바이트).hexdigest()[:16],
        "판": 판정보,
    }
    if 결과 and not 결과.get("사유"):
        글자 = 결과.get("스캔글자", [])
        원문 = "".join(글자)
        진단.update({
            "OCR글자수": len(글자),
            "OCR해시": hashlib.sha256(원문.encode("utf-8")).hexdigest()[:16],
            "OCR전체": 원문,
            "상세": 결과.get("진단", {}),
            "시도기록": 결과.get("시도기록", []),
        })
    return 진단


r_정리 = threading.Lock()
_정리때 = [0.0]                           # 캐시 폴더를 마지막으로 훑은 때
한장꼴 = ("JPEG", "PNG", "GIF", "TIFF", "WEBP")   # 한 장짜리 그림으로 받는 꼴(Pillow 의 다른 해독기는 안 씀)
_한장자리 = {}                            # 경로 → [잠금, 쓰는 스레드 수]
_한장자리잠금 = threading.Lock()


@contextmanager
def _한장잠금(p):
    """한 장짜리 그림 경로마다 잠금 — 같은 그림만 차례로(느린 받기 하나가 다른 그림을 막지 않게 · 쓴 뒤 버림)."""
    with _한장자리잠금:
        칸 = _한장자리.setdefault(p, [threading.Lock(), 0])
        칸[1] += 1
    try:
        with 칸[0]:
            yield
    finally:
        with _한장자리잠금:
            칸[1] -= 1
            if not 칸[1]:
                del _한장자리[p]
_그림들 = OrderedDict()                   # 스캔 경로 → (PIL 회색 그림, numpy) — 최근 6쪽
_그림잠금 = threading.Lock()


def 그림(파일, 쪽):
    """그 쪽 스캔. 늘 `스캔` 을 거쳐 경로로 찾음 — 같은 이름으로 새로 올린 파일(해시가 다름)은 다른 경로."""
    열쇠 = 스캔(파일, 쪽)
    with _그림잠금:
        if 열쇠 in _그림들:
            _그림들.move_to_end(열쇠)
            return _그림들[열쇠]
    with Image.open(열쇠) as 원:
        im = 원.convert("L")
    v = (im, np.asarray(im))
    with _그림잠금:
        _그림들[열쇠] = v
        while len(_그림들) > 6:
            _그림들.popitem(last=False)
    return v


# ── 파일마다 처음 한 번 — 판형 · 자간비 · 판짜임 (`읽기.js` `판형살피기` 와 같은 셈) ─────
판형판 = 9                              # 판정 규칙을 바꾸면 올림(기억한 값을 버림) — `읽기.js` `판형판` 과 같은 뜻
판형기억꼴 = 2                            # 기억 파일의 꼴


def _판형기억자리():
    """오래 둘 자리(`OCR_DATA` · Toolforge tool 홈 `TOOL_DATA_DIR`)가 쓸 수 있으면 거기, 아니면 임시 캐시."""
    for d in (os.environ.get("OCR_DATA"), os.environ.get("TOOL_DATA_DIR")):
        if d and os.path.isdir(d) and os.access(d, os.W_OK):
            return d, True
    return 캐시, False


판형기억폴더, 판형기억오래 = _판형기억자리()
판형기억파일 = os.path.join(판형기억폴더, "판형기억.json")
_살핀 = {}                               # 파일 → {값, 해시, 쓴날}
_윗주살핀 = {}                             # 파일 → {값: {윗주}, 해시, 쓴날} — 윗주 책인지만 본 것(인식용 · 판형을 다 재면 지움)
_살핌일 = {}                              # 파일(윗주만이면 (파일, "윗주")) → {진행, 오류}
_살핌잠금 = threading.Lock()
_살핌조회중 = set()
_판형기억 = {"쓴때": 0.0, "바뀜": False}


def _날(더할날=0):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 더할날 * 86400))


def _판형기억쓰기():
    """`_살핌잠금` 안에서 부름. 오래 안 쓴 것 · 상한을 넘는 것을 지우고 파일에 씀(못 쓰면 메모리로만 계속)."""
    끝날 = _날(-판형기억날수)
    for 곳 in (_살핀, _윗주살핀):
        for k in [k for k, v in 곳.items() if v.get("쓴날", "") < 끝날]:
            del 곳[k]
        if len(곳) > 판형기억최대:
            for k in sorted(곳, key=lambda k: 곳[k].get("쓴날", ""))[:len(곳) - 판형기억최대]:
                del 곳[k]
    _판형기억.update(쓴때=time.time(), 바뀜=False)
    새 = f"{판형기억파일}.{os.urandom(4).hex()}.새"          # 다시 켤 때 두 서버가 겹쳐도 안 섞이게
    try:
        with open(새, "w", encoding="utf-8") as f:
            json.dump({"판": 판형판, "꼴": 판형기억꼴, "값": _살핀, "윗주": _윗주살핀}, f, ensure_ascii=False)
        os.replace(새, 판형기억파일)
    except OSError:
        traceback.print_exc()
        try:
            os.remove(새)
        except OSError:
            pass


def _판형기억읽기():
    try:
        with open(판형기억파일, encoding="utf-8") as f:
            v = json.load(f)
    except FileNotFoundError:
        return
    except Exception:
        traceback.print_exc()
        return
    if (v.get("판"), v.get("꼴")) != (판형판, 판형기억꼴):
        return
    끝날 = _날(-판형기억날수)
    for 곳, 이름 in ((_살핀, "값"), (_윗주살핀, "윗주")):
        곳.update({k: e for k, e in (v.get(이름) or {}).items()
                  if isinstance(e, dict) and isinstance(e.get("값"), dict) and e.get("쓴날", "") >= 끝날})
    for e in _살핀.values():
        e["값"].pop("읽기자간비", None)          # 옛 기억 — 지금은 안 씀(쪽마다 `대조.검출간격`)


_판형기억읽기()


def 고르게쪽(n, k):
    쪽들 = range(1, n + 1)
    if k <= 0 or n <= k:
        return list(쪽들)
    return list(쪽들[::max(1, n // k)][:k])


def _살피기(파일):
    try:
        정보 = 파일정보(파일)
        n = 정보["쪽수"] if 정보["여러쪽"] else 0
        if not n:
            값 = {"단": 1}
        else:
            가름쪽, 단쪽 = 고르게쪽(n, 12), 고르게쪽(n, 8)
            모두 = 가름쪽 + [p for p in 단쪽 if p not in 가름쪽]
            가름, 단, 길, 짜임 = {}, {}, {}, []
            # 진행 — 받는 동안 "다운로드 n/N쪽"(받은 장 수), 다 받은 뒤 "계산 k%"(잰 쪽 + 윗주를 본 쪽의 몫)
            일 = _살핌일[파일]
            잰쪽 = [0]
            def 진행(*_):
                받은 = sum(1 for f in 받을것 if f.done())
                if 받은 < len(모두):
                    일["진행"] = f"다운로드 {받은}/{len(모두)}쪽"
                else:
                    일["진행"] = f"계산 {min(99, 100 * 잰쪽[0] // (len(모두) + len(단쪽)))}%"
            def 쟀음():
                잰쪽[0] += 1
                진행()
            # 스캔은 `step1_collect.WORKERS` 장씩 함께 받고(위키미디어 권장 상한), 재기는 쪽 차례대로
            받기 = ThreadPoolExecutor(max_workers=step1_collect.WORKERS)
            받을것 = [받기.submit(스캔, 파일, p) for p in 모두]
            진행()
            for f in 받을것:
                f.add_done_callback(진행)
            try:
                for i, p in enumerate(모두):
                    try:
                        ip = 받을것[i].result()
                        if p in 가름쪽:
                            가름[p] = scan.가름줄측정(ip)
                        if p in 단쪽:
                            단[p] = scan.tier_measure(ip)
                            길[p] = ip
                        with Image.open(ip) as im:
                            g = np.array(im.convert("L"))
                        xp, cols = scan.find_columns(g)
                        짜임.append((xp, len(cols)) if xp and cols else None)
                    except 손님오류:
                        raise
                    except Exception:
                        traceback.print_exc()
                        가름[p] = None
                        단[p] = None
                    쟀음()
            finally:
                받기.shutdown(wait=False, cancel_futures=True)
            판형, _ = page.판형정하기([가름.get(p) for p in 가름쪽], [단.get(p) for p in 단쪽])
            잰 = scan.estimate_ratio([길[p] for p in 단쪽 if p in 길], 판형)   # 너무 크면 다시 잼(scan.RATIO_RECHECK)
            값 = {"단": list(판형) if isinstance(판형, (list, tuple)) else 판형}
            with _살핌잠금:
                앞 = _윗주살핀.get(파일) or {}
            아님 = 앞.get("해시") and 앞["해시"] == 정보.get("해시") and not 앞["값"].get("윗주")     # 인식 때 이미 봄
            곁 = _곁글살피기([길[p] for p in 단쪽 if p in 길], 판형, 쟀음) if 곁글검출 and not 아님 else None
            if 곁:
                값["곁글"], 값["윗주"] = 곁, True
            with _살핌잠금:                       # 인식은 여기까지만 기다림
                _윗주살핀[파일] = _기억칸({"윗주": bool(곁)}, 정보)
            if 잰:
                값["자간비"] = float(잰)
            짜 = page.판짜임정하기(짜임)
            if 짜:
                값["판짜임"] = 짜
        with _살핌잠금:
            _살핀.pop(파일, None)                 # 새로 잰 것을 맨 뒤로
            _살핀[파일] = _기억칸(값, 정보)
            _윗주살핀.pop(파일, None)
            _살핌일.pop(파일, None)
            _판형기억쓰기()
    except Exception as e:
        _살핌오류(파일, e)


def _기억칸(값, 정보):
    return {"값": 값, "해시": 정보.get("해시") or "", "쓴날": _날()}


def _살핌오류(열쇠, e):
    traceback.print_exc()
    with _살핌잠금:
        _살핌일[열쇠] = {"진행": "", "오류": str(e) if isinstance(e, 손님오류) else "판형을 살피다 서버에서 오류가 났습니다",
                       "코드": e.코드 if isinstance(e, 손님오류) else 500, "때": time.time()}
        오류들 = [k for k, v in _살핌일.items() if v.get("오류")]
        for k in 오류들[:-64]:               # 아무도 되묻지 않은 오류는 64개까지만
            del _살핌일[k]


def _윗주만살피기(파일):
    """인식용 — 윗주 책인지만 봄(`_살피기` 와 같은 쪽 · 같은 판정). 절반 넘는 쪽이 한쪽으로 기울면 거기서 끝."""
    열쇠 = (파일, "윗주")
    try:
        정보 = 파일정보(파일)
        쪽들 = 고르게쪽(정보["쪽수"], 8) if 정보["여러쪽"] and 정보["쪽수"] and 곁글검출 and 검출망 is not None else []
        일 = _살핌일[열쇠]
        수 = []
        if 쪽들:
            받기 = ThreadPoolExecutor(max_workers=step1_collect.WORKERS)
            받을것 = [받기.submit(스캔, 파일, p) for p in 쪽들]
            def 진행(*_):
                받은 = sum(1 for f in 받을것 if f.done())
                일["진행"] = (f"다운로드 {받은}/{len(쪽들)}쪽" if 받은 < len(쪽들) else
                            f"계산 {min(99, 100 * len(수) // len(쪽들))}%")
            진행()
            for f in 받을것:
                f.add_done_callback(진행)
            try:
                for f in 받을것:
                    try:
                        수.append(_윗주세기(f.result())[0])
                    except 손님오류:
                        raise
                    except Exception:
                        traceback.print_exc()
                    진행()
                    if _윗주기움(수, len(쪽들)):
                        break
            finally:
                받기.shutdown(wait=False, cancel_futures=True)
        with _살핌잠금:
            _윗주살핀.pop(파일, None)
            _윗주살핀[파일] = _기억칸({"윗주": bool(수) and float(np.median(수)) >= 윗주.책최소}, 정보)
            _살핌일.pop(열쇠, None)
            _판형기억쓰기()
    except Exception as e:
        _살핌오류(열쇠, e)


def _윗주세기(ip):
    """쪽 하나 → (윗주 상자 수, 윗주 지도(참거짓))."""
    with Image.open(ip) as im:
        g = im.convert("L")
    with 계산:
        p = 곁글검출.지도(np.asarray(g)) > 곁글지움.문턱
        return 윗주.상자세기(검출망, p, g), p


def _윗주기움(수, 쪽수):
    """남은 쪽이 어떻든 중앙값 판정(`윗주.책최소`)이 안 바뀌는가."""
    위 = sum(1 for v in 수 if v >= 윗주.책최소)
    return max(위, len(수) - 위) * 2 > 쪽수


def _곁글쪽자간(그림들, 판형):
    vals = []
    for q in 그림들:
        try:
            vals.append(scan.page_ratio(q, 단=판형))
        except Exception:
            vals.append(None)
    return 곁글지움.곁글자간(vals)


def _곁글살피기(단쪽그림, 판형, 알림=lambda: None):
    """윗주 책 판정 — 책의 고른 쪽마다 윗주 상자 수(`윗주.상자세기`) 중앙값이 `윗주.책최소` 이상이면
    {윗주상자, 몫, 자간비(지운 쪽들로 · `곁글자간` — 전사대조용)} — 아니면 None(지운 그림도 치움).
    책의 `자간비` 는 그대로 둠. 알림 — 한 쪽을 볼 때마다 부름."""
    if not 단쪽그림 or 검출망 is None:
        return None
    자리, 수 = [], []
    for ip in 단쪽그림:
        n, p = _윗주세기(ip)
        수.append(n)
        알림()
        자리.append((p.shape, np.packbits(p)))              # 지도는 비트로만 들고 있음(메모리)
        if n < 윗주.책최소 and _윗주기움([v for v in 수 if v < 윗주.책최소], len(단쪽그림)):
            break                                       # 윗주 책이 아님이 굳음
    if float(np.median(수)) < 윗주.책최소:
        for ip in 단쪽그림:                                  # 앞서 윗주 책으로 봤을 때 남긴 그림
            try:
                os.remove(곁글지움.지운자리(ip))
            except OSError:
                pass
        return None
    지운 = []
    for ip, ((높이, 너비), 비트) in zip(단쪽그림, 자리):
        with 계산:
            지운.append(곁글지움.지우기(곁글검출, ip, np.unpackbits(비트, count=높이 * 너비).reshape(높이, 너비) > 0))
    몫 = float(np.median([m for _, m in 지운]))
    그림 = [q for q, _ in 지운]
    잰 = _곁글쪽자간(그림, 판형)
    곁 = {"윗주상자": float(np.median(수)), "몫": round(몫, 4)}
    if 잰:
        곁["자간비"] = float(잰)
    return 곁


def 곁글적용(s, ip):
    """윗주(곁글) 책이면 (지운 자간 설정, 지운 그림 경로) — 아니면 (s, ip) 그대로. 전사대조만 씀(인식은 윗주를 갈라 읽음)."""
    곁 = s.get("곁글")
    if not (곁 and 곁글검출 and 곁.get("자간비")):
        return s, ip
    q = 곁글지움.지운자리(ip)
    if not os.path.exists(q):
        with 계산:
            q, _ = 곁글지움.지우기(곁글검출, ip)
    return dict(s, 자간비=곁["자간비"]), q


_살핌자리 = threading.BoundedSemaphore(살피기동시)
_윗주자리 = threading.BoundedSemaphore(1)      # 윗주만 보는 것은 따로 — 다른 파일의 긴 살피기를 안 기다림


def _살피기차례(파일, 윗주만=False):
    열쇠 = (파일, "윗주") if 윗주만 else 파일
    with _윗주자리 if 윗주만 else _살핌자리:
        with _살핌잠금:
            if 열쇠 in _살핌일:
                _살핌일[열쇠]["진행"] = "시작"
        기억비우기()
        try:
            (_윗주만살피기 if 윗주만 else _살피기)(파일)
        finally:
            기억비우기()
            메모리돌려주기()


def _살핌기억(파일, 윗주만):
    """`_살핌잠금` 안에서. 판형을 다시 재는 동안 인식은 새 윗주 판정만 봄."""
    if not 윗주만:
        return _살핀.get(파일)
    일 = _살핌일.get(파일)
    return _윗주살핀.get(파일) or (None if 일 and not 일.get("오류") else _살핀.get(파일))


def _살핌다음(파일, 다시, 해시=None, 윗주만=False):
    """`_살핌잠금` 안에서 기억한 판형을 내거나 살피기를 맡김."""
    기억 = _살핌기억(파일, 윗주만)
    if 기억 and not 다시 and not (해시 and 기억.get("해시") and 해시 != 기억["해시"]):
        if 기억.get("쓴날") != _날():
            기억["쓴날"] = _날()
            _판형기억["바뀜"] = True
        if _판형기억["바뀜"] and time.time() - _판형기억["쓴때"] >= 판형기억쓰기간격:
            _판형기억쓰기()
        return {"상태": "끝", "값": 기억["값"]}
    if sum(1 for k, v in _살핌일.items() if isinstance(k, tuple) == 윗주만 and not v.get("오류")) >= 살피기동시 + 살피기대기:
        return {"상태": "바쁨", "진행": ""}
    if 다시:
        _윗주살핀.pop(파일, None)
        with _파일잠금:
            if 파일 in _파일정보:
                _파일정보때[파일] = 0
    _살핌일[(파일, "윗주") if 윗주만 else 파일] = {"진행": "차례 기다림"}
    threading.Thread(target=_살피기차례, args=(파일, True) if 윗주만 else (파일,), daemon=True).start()
    return {"상태": "진행", "진행": "차례 기다림"}


def 살핌상태(파일, 다시=False, 조회요청=False, 윗주만=False):
    """판형 상태를 돌려줌. `다시`면 새로 재고, `조회요청`이면 파일 정보 확인에 요청 자리를 잡음.
    `윗주만`(인식)이면 윗주 책인지만 — 판형을 잰 파일은 그 값, 재는 중이면 거기서 나온 판정."""
    열쇠 = (파일, "윗주") if 윗주만 else 파일
    with _살핌잠금:
        일 = _살핌일.get(열쇠)
        if 일 and 일.get("오류") and (다시 or time.time() - 일.get("때", 0) >= 오류유지):
            _살핌일.pop(열쇠, None)
            일 = None
        if 윗주만 and not 일:
            온 = _살핌일.get(파일)
            if 온 and not 온.get("오류") and 온["진행"] != "차례 기다림" and 파일 not in _윗주살핀:
                일 = 온
        if 일:
            if 일.get("오류"):
                return {"상태": "오류", "오류": 일["오류"]}
            return {"상태": "진행", "진행": 일["진행"]}
        if 파일 in _살핌조회중:
            if 다시 or 조회요청:
                return {"상태": "바쁨" if 다시 else "붐빔", "진행": ""}
            raise 손님오류("이 파일의 정보를 확인하는 중입니다 — 잠시 뒤에 다시", 503, {"상태": "붐빔"})
        if 다시 or not _살핌기억(파일, 윗주만):
            return _살핌다음(파일, 다시, 윗주만=윗주만)
        if 조회요청 and not _요청자리.acquire(blocking=False):
            return {"상태": "붐빔", "진행": ""}
        _살핌조회중.add(파일)
    try:
        try:
            해시 = 파일정보(파일).get("해시")
        except Exception:
            해시 = None
        with _살핌잠금:
            return _살핌다음(파일, 다시, 해시, 윗주만)
    finally:
        with _살핌잠금:
            _살핌조회중.remove(파일)
        if 조회요청:
            _요청자리.release()


def 살핀값(파일, 윗주만=False):
    s = 살핌상태(파일, 윗주만=윗주만)
    if s["상태"] == "바쁨":
        raise 손님오류("서버가 다른 파일의 판형을 살피느라 바쁩니다 — 잠시 뒤에 다시", 503, s)
    if s["상태"] == "오류":
        raise 손님오류(s["오류"], _살핌일.get((파일, "윗주") if 윗주만 else 파일, {}).get("코드", 400))
    if s["상태"] != "끝":
        raise 손님오류("이 파일의 판형을 아직 살피는 중입니다 — /api/inspect 로 끝난 뒤에 다시", 409, s)
    return s["값"]


# ── 일 ───────────────────────────────────────────────────────────────
class 손님오류(Exception):
    def __init__(self, 글, 코드=400, 덧=None):
        super().__init__(글)
        self.코드, self.덧 = 코드, 덧 or {}


_완료들 = OrderedDict()  # 완성 결과 캐시 — 계산 잠금 안에서만 접근
결과수명 = 120
결과최대바이트 = 4 * 1024 * 1024
결과최대개수 = 16


def _작업실행(이름, ip, 조건, 작업, 단계, 시작):
    """같은 스캔 · 입력의 완성 결과는 재사용(잠금 안에서 확인)."""
    t = time.perf_counter()
    with open(ip, "rb") as f:
        그림해시 = hashlib.sha256(f.read()).hexdigest()
    열쇠 = (이름, 그림해시, hashlib.sha256(json.dumps(
        조건, ensure_ascii=False, sort_keys=True, default=_json기본).encode("utf-8")).hexdigest())
    단계["입력확인"] = time.perf_counter() - t
    대기 = time.perf_counter()
    with 계산차례():
        t = time.perf_counter()
        단계["대기"] = t - 대기
        for k in list(_완료들):
            if _완료들[k][0] <= t:
                del _완료들[k]
        사용 = os.environ.get("OCR_RESULT_CACHE", "1") != "0"
        저장 = _완료들.get(열쇠) if 사용 else None
        재사용 = 저장 is not None
        if 재사용:
            _완료들.move_to_end(열쇠)
            답 = json.loads(저장[1])  # 매번 새 객체
        else:
            try:
                답 = 작업()
            finally:
                메모리돌려주기()
            if 사용 and not 답.get("사유"):
                b = json.dumps(답, ensure_ascii=False, default=_json기본).encode("utf-8")
                if len(b) <= 결과최대바이트:
                    _완료들[열쇠] = (time.perf_counter() + 결과수명, b)
                    while (len(_완료들) > 결과최대개수 or
                           sum(len(v[1]) for v in _완료들.values()) > 결과최대바이트):
                        _완료들.popitem(last=False)
        단계["계산"] = time.perf_counter() - t
    답["초"] = round(단계["대기"] + 단계["계산"], 3)
    단계["전체"] = time.perf_counter() - 시작
    답["단계초"] = {k: round(v, 6) for k, v in 단계.items()}
    답["결과재사용"] = 재사용
    return 답


def 읽기(파일, 쪽, 문턱=표시문턱, 모델이름=None, 띄움=True, 서식켬=False):
    """OCR 한 쪽. 서식켬 = 밑줄 갈래를 위키 틀로(`서식`)."""
    서식켬 = bool(서식켬) and 서식망 is not None
    시작 = time.perf_counter()
    열쇠 = 모델열쇠(모델이름)
    모델 = _모델들[열쇠]
    윗책 = bool(살핀값(파일, 윗주만=True).get("윗주")) and 곁글검출 is not None
    s = {"윗주": 윗책}
    단계 = {"준비": time.perf_counter() - 시작}
    t = time.perf_counter()
    ip = 스캔(파일, 쪽)
    단계["스캔"] = time.perf_counter() - t
    def 작업():
        t = time.perf_counter()
        줄, 검출, g, 붙음 = _검출읽기(모델, ip, 윗책)
        단계["검출"] = time.perf_counter() - t
        빈 = (align.띄울자리(np.asarray(g), [(z[0], 글자검출.칸상자(z[4])) for z in 줄])
             if 줄 and align.SPACE and 띄움 else None)
        윗묶음, 표들 = 0, None
        if 줄 and 붙음 is not None:               # 윗주 책 — 윗주를 본문 묶음 뒤에 평문으로
            줄들, 표들, 윗묶음 = 윗주.줄들만들기(줄, 붙음, 빈)
        elif 빈 is not None:
            줄들 = [align.부호빼기(z[0], z[1], b) for z, b in zip(줄, 빈)]
        else:
            줄들 = [align.부호빼기(z[0], z[1])[:2] for z in 줄]
        줄들 = [z for z in 줄들 if z[0]]
        n = sum(len(z[0]) for z in 줄들)
        틀, 서식수 = None, 0
        if 서식켬 and n:
            t = time.perf_counter()
            틀, 서식수 = _서식틀(g, 줄, 표들)
            단계["서식"] = time.perf_counter() - t
        글월, 교정용, 셀 = 줄글월(줄들, 문턱, 틀) if n else ("", "", 0)
        답 = dict(판정=_읽은판정(줄들), 글월=글월, 교정용=교정용, 표시비=셀 / n if n else 0, 상자수=n, 글자수=n,
                 살핀=s, 길="검출기", 검출=검출)
        if 붙음 is not None:
            답["윗주"] = 윗묶음
        if 서식켬:
            답["서식"] = 서식수
        return 답
    return _작업실행("read", ip, [파일, 쪽, s, 열쇠, 문턱, 띄움, 서식켬], 작업, 단계, 시작)


def _서식틀(g, 줄, 표들=None):
    """읽은 줄 → (내보낼 줄마다 `서식.틀끼움`, 틀 수). 표들 = 줄마다 윗주표(`윗주.줄들만들기` · 부호만 있던 줄은 빠져 있음)."""
    토막들 = 서식.감지(서식망, g, [z[4] for z in 줄])
    out, 표들 = [], iter(표들) if 표들 is not None else None
    for z, 토 in zip(줄, 토막들):
        남긴 = [k for k, c in enumerate(z[0]) if c not in align.PUNCT_DROP]
        if 남긴:
            out.append(서식.틀끼움(토, 남긴, next(표들) if 표들 is not None else None))
    return out, sum(sum(map(bool, a)) for a, _ in out)


def _읽은판정(줄들):
    """'못씀'(화면이 편집 상자에 넣지 않고 보여만 줌) — 글자가 없거나 확신이 `표시문턱` 이상인 글자가 하나도 없는 쪽(빈 쪽 · 그림)."""
    if not 줄들:
        return dict(등급="못씀", 까닭=["글자를 찾지 못했습니다"])
    if not any(c >= 표시문턱 for z in 줄들 for c in z[1]):
        return dict(등급="못씀", 까닭=["확실하게 읽은 글자가 없습니다"])
    return dict(등급="좋음", 까닭=[])


def _검출읽기(모델, ip, 윗책=False):
    """글자 검출기로 한 쪽 → (줄 목록 — 끝에 검출 상자들, 까닭, 회색 그림, 윗주 붙음 또는 None).
    윗책: 윗주 지도로 윗주 상자를 갈라 따로 읽고 본문 글자에 붙임(`윗주`)."""
    망 = 모델검출망(모델)
    if 망 is None:
        raise 손님오류("이 서버에는 글자 검출기가 없습니다", 404)
    with Image.open(ip) as im:
        g = im.convert("L")
    if 윗책:
        줄, 윗줄, 까닭 = 윗주.읽기(모델, 망, 곁글검출.지도(np.asarray(g)), g, 판심뺌=True)
        return 줄, 까닭, g, 윗주.붙이기(줄, 윗줄)
    줄 = 글자검출.읽기(모델, 망, g, 원상자=True, 방점=True, 판심뺌=True) or []     # 방점 머리가 있는 모델(중세)만 〮 · 〯 를 붙임
    return 줄, 글자검출.읽기.까닭, g, None


def 맞대기(파일, 쪽, 본문, 모델이름=None, 띄움=False, 서식켬=False):
    """전사대조 한 쪽. 띄움 = 띄어쓰기도 견줌(`띄움대조`) · 서식켬 = 밑줄 갈래 틀도 견줌(`서식`)."""
    서식켬 = bool(서식켬) and 서식망 is not None
    시작 = time.perf_counter()
    쓴 = 모델열쇠(모델이름)
    모델 = _모델들[쓴]
    s0 = 살핀값(파일)
    단계 = {"준비": time.perf_counter() - 시작}
    t = time.perf_counter()
    ip0 = 스캔(파일, 쪽)
    s, ip = 곁글적용(s0, ip0)                   # 윗주 길이 못 맞대면 지운 그림으로
    윗책 = bool(s0.get("윗주")) and 곁글검출 is not None and 검출망 is not None
    단계["스캔"] = time.perf_counter() - t
    def 윗주맞대기():
        """윗주 책 — 원본을 윗주 길로 읽고(`윗주.대조줄`) 전사 윗주 글자도 넣어 맞댐(다시 자르기 확인 없음)."""
        옛훅 = 대조.검출기
        대조.검출기 = lambda m, im: 윗주.대조줄(m, 모델검출망(m), 곁글검출.지도(np.asarray(im.convert("L"))), im)
        try:
            return 대조.한쪽(모델, None, ip0, 본문, 설정=s0, 기하들=("검출기",), 합의=False, 윗주=True)
        finally:
            대조.검출기 = 옛훅
    def 작업():
        try:
            r = 대조.한쪽(모델, None, ip, 본문, 설정=s, **({"띄움": True} if 띄움 else {}),
                         **({"서식망": 서식망, "서식그림": ip0} if 서식켬 else {}))       # 본문은 지운 그림 그대로
            if 윗책 and not r.get("사유"):              # 윗주 자리 후보만 윗주 길에서 더함
                try:
                    r = 대조.윗주후보더하기(r, 윗주맞대기(), 본문)
                except 대조.정렬너무큼:
                    raise
                except Exception:                  # 윗주 길이 못 하면 본문 결과만
                    traceback.print_exc()
        except 대조.정렬너무큼 as e:
            raise 손님오류(str(e) + " — 전사문을 줄여 다시 해 주세요")
        답 = _대조응답(파일, 쪽, ip, 본문, r)
        답["모델"] = 쓴
        if r.get("윗주"):
            답["윗주"] = True
        return 답
    return _작업실행("compare", ip0, [파일, 쪽, s, 쓴, 본문, 윗책, 띄움, 서식켬], 작업, 단계, 시작)


def _대조응답(파일, 쪽, ip, 본문, r):
    답 = dict(사유=r.get("사유"), 아는문헌=True)
    답["debug"] = 진단정보(파일, 쪽, ip, r)
    if not r.get("사유"):
        # 원문 자리를 JS 문자열 자리(UTF-16)로 — BMP 밖 글자가 있으면 파이썬 자리와 갈림
        if any(ord(ch) > 0xFFFF for ch in 본문):
            앞 = [0]
            for ch in 본문:
                앞.append(앞[-1] + (2 if ord(ch) > 0xFFFF else 1))
            for c in r["후보"] + r.get("뺀열", []):
                c["시작"], c["끝"] = 앞[c["시작"]], 앞[c["끝"]]
        답.update(일치=r["일치"], 맞댐=r.get("맞댐"), 방점수=r.get("방점수"), 방점본=r.get("방점본"), 상자없는글자=r.get("상자없는글자"), 흔들림=r["흔들림"], 흔들린열=r["흔들린열"], 뺀열=r.get("뺀열", []), 기하=r["기하"], 제목=r["제목"], 차례다름=r.get("차례다름"),
                 글자수=r["글자수"], 시도기록=r.get("시도기록", []), 진단=r.get("진단", {}),
                 후보=[c.copy() for c in r["후보"]])
        if "띄움본" in r:
            답.update(띄움본=r["띄움본"], 띄움까닭=r["띄움까닭"])
        if "서식본" in r:
            답.update(서식본=r["서식본"], 서식까닭=r["서식까닭"])
    return 답


def _아는윗주책(파일):
    with _살핌잠금:
        살핀 = (_윗주살핀.get(파일) or _살핀.get(파일) or {}).get("값") or {}
    return bool(살핀.get("윗주")) and 곁글검출 is not None


def 영역자동읽기(파일, 쪽, 모델이름=None, 너비확인=None, 높이확인=None):
    """영역 화면의 쪽 전체 자동 읽기(파일 판형은 새로 안 잼)."""
    시작 = time.perf_counter()
    열쇠 = 모델열쇠(모델이름)
    모델 = _모델들[열쇠]
    단계 = {"준비": time.perf_counter() - 시작}
    t = time.perf_counter()
    ip = 스캔(파일, 쪽)
    with Image.open(ip) as im:
        너비, 높이 = im.size
    윗책 = _아는윗주책(파일)                       # 이미 살핀 책이면 윗주 책인지(살피기를 새로 하지는 않음)
    단계["스캔"] = time.perf_counter() - t
    if ((너비확인 is not None and 너비확인 != 너비) or
            (높이확인 is not None and 높이확인 != 높이)):
        raise 손님오류("서버와 화면의 원문 이미지 크기가 다릅니다 — 쪽을 다시 불러오세요")
    def 작업():
        t = time.perf_counter()
        줄, 검출, g, 붙음 = _검출읽기(모델, ip, 윗책)
        단계["검출"] = time.perf_counter() - t
        빈들 = (align.띄울자리(np.asarray(g), [(z[0], 글자검출.칸상자(z[4])) for z in 줄])
               if 줄 and align.SPACE else [[False] * len(z[0]) for z in 줄])      # `/api/read` 와 같은 띄어쓰기 — 넣을지는 화면이 고름
        줄들 = []
        for i, (글, 확, _, _, 원) in enumerate(줄):
            if 붙음 is not None:             # 윗주 책 — 윗주 글자를 본문 묶음 뒤에(상자도)
                G, F, B, _, V = 윗주.열상자(글, 확, 원, 붙음[i], 빈=빈들[i])
                if G:
                    줄들.append(dict(글자=G, 확신=[float(x) for x in F], 상자=[_상자칸(b, 너비, 높이) for b in B],
                                      빈=V))
                continue
            남길 = [j for j, c in enumerate(글) if c not in align.PUNCT_DROP]
            if 남길:
                줄들.append(dict(글자=[글[j] for j in 남길], 확신=[float(확[j]) for j in 남길],
                                  상자=[_상자칸(원[j], 너비, 높이) for j in 남길],
                                  빈=[bool(v) for v in align.부호빼기(글, 확, 빈들[i])[2]]))
        return dict(줄들=줄들, 너비=너비, 높이=높이, 길="검출기", 검출=검출)
    return _작업실행("area-read", ip, [파일, 쪽, 열쇠, 윗책], 작업, 단계, 시작)


def _상자칸(b, 너비, 높이):
    """검출 상자 → 그림 안 정수 상자 [x0, y0, x1, y1]."""
    x0, y0 = min(너비 - 1, max(0, int(b[0]))), min(높이 - 1, max(0, int(b[1])))
    return [x0, y0, max(x0 + 1, min(너비, int(np.ceil(b[2])))), max(y0 + 1, min(높이, int(np.ceil(b[3]))))]


def 검출하기(파일, 쪽, 상자=None, 모델이름=None):
    """영역 지정 화면의 글자 검출 — 쪽 전체(본문 거르기 전) 또는 상자 [x0, y0, x1, y1] 안 → 검출 상자들(쪽 좌표 · 점수). 검출기는 모델 것."""
    열쇠 = 모델열쇠(모델이름)
    망 = 모델검출망(_모델들[열쇠])
    if 망 is None:
        raise 손님오류("이 서버에는 글자 검출기가 없습니다", 404)
    시작 = time.perf_counter()
    ip = 스캔(파일, 쪽)
    with Image.open(ip) as im:
        g = im.convert("L")
    if 상자 is not None:
        if not isinstance(상자, list) or len(상자) != 4:
            raise 손님오류("box는 [x0, y0, x1, y1]이어야 합니다")
        b = [_좌표(v, "box") for v in 상자]
        if not (0 <= b[0] < b[2] and 0 <= b[1] < b[3]):
            raise 손님오류("box의 좌표 순서나 크기가 올바르지 않습니다")
        if b[2] > g.width or b[3] > g.height:
            raise 손님오류("box가 이미지 경계를 벗어납니다")
        if b[2] - b[0] < 8 or b[3] - b[1] < 8:
            raise 손님오류("box가 너무 작습니다")
    윗책 = _아는윗주책(파일)                       # 윗주 책이면 상자마다 윗주 표지(영역 지정이 갈라 읽고 붙임)
    단계 = {"스캔": time.perf_counter() - 시작}
    def 작업():
        if 상자 is None:
            찾은 = 글자검출.상자찾기(망, g)
        else:
            찾은 = [(x0 + b[0], y0 + b[1], x1 + b[0], y1 + b[1], s)
                    for x0, y0, x1, y1, s in 글자검출.상자찾기(망, g.crop(tuple(b)))]
        답 = dict(상자=[[float(v) for v in c] for c in 찾은], 너비=g.width, 높이=g.height)
        if 윗책:
            답["윗주"] = 윗주.표지(찾은, 곁글검출.지도(np.asarray(g)))
        return 답
    return _작업실행("detect", ip, [파일, 쪽, 상자, 윗책, 열쇠], 작업, 단계, 시작)


def 서식자리(파일, 쪽, 모델이름=None, 너비확인=None, 높이확인=None):
    """영역 지정 화면의 서식 감지 — 쪽 전체에서 밑줄 갈래가 있는 글자 자리(`서식.쪽자리`). 화면이 읽은 글자를 여기에 맞춤."""
    열쇠 = 모델열쇠(모델이름)
    망 = 모델검출망(_모델들[열쇠])
    if 서식망 is None or 망 is None:
        raise 손님오류("이 서버는 서식 인식을 지원하지 않습니다", 404)
    시작 = time.perf_counter()
    ip = 스캔(파일, 쪽)
    with Image.open(ip) as im:
        g = im.convert("L")
    if ((너비확인 is not None and 너비확인 != g.width) or
            (높이확인 is not None and 높이확인 != g.height)):
        raise 손님오류("서버와 화면의 원문 이미지 크기가 다릅니다 — 쪽을 다시 불러오세요")
    윗책 = _아는윗주책(파일)
    단계 = {"스캔": time.perf_counter() - 시작}
    def 작업():
        상자 = 글자검출.상자찾기(망, g)
        if 상자 and 윗책:                           # 윗주 글자는 빼고 본문만
            상자 = 윗주.가르기(상자, 곁글검출.지도(np.asarray(g)))[0]
        return dict(토막=서식.쪽자리(서식망, g, 상자), 너비=g.width, 높이=g.height)
    return _작업실행("styles", ip, [파일, 쪽, 윗책, 열쇠], 작업, 단계, 시작)


# 영역 지정 요청의 크기 한도
상자최대개수 = 5000
상자최대화소 = 1_048_576
상자합계최대화소 = 16_777_216
경계최대확대 = 4
경계최대높이 = 8192


def _좌표(v, 이름):
    if type(v) is int or (type(v) is float and v.is_integer()):
        return int(v)
    raise 손님오류(이름 + "는 유한한 정수 좌표여야 합니다")


def _상자목록(상자들):
    if not isinstance(상자들, list):
        raise 손님오류("boxes는 상자 목록이어야 합니다")
    if len(상자들) > 상자최대개수:
        raise 손님오류(f"상자가 너무 많습니다(최대 {상자최대개수}개)")
    결과, 합계 = [], 0
    for i, b in enumerate(상자들):
        이름 = f"boxes[{i}]"
        if not isinstance(b, list) or len(b) != 4:
            raise 손님오류(이름 + "는 [x0, y0, x1, y1]이어야 합니다")
        x0, y0, x1, y1 = [_좌표(v, 이름) for v in b]
        if not (0 <= x0 < x1 and 0 <= y0 < y1):
            raise 손님오류(이름 + "의 좌표 순서나 크기가 올바르지 않습니다")
        화소 = (x1 - x0 + 8) * (y1 - y0 + 8)  # 모델.crops의 사방 4px 여백 포함
        합계 += 화소
        if 화소 > 상자최대화소 or 합계 > 상자합계최대화소:
            raise 손님오류("상자 크기 또는 합계가 처리 한도를 넘습니다")
        결과.append([x0, y0, x1, y1])
    return 결과


def 글자표지문(m):
    """글자표(초 · 중 · 종)의 짧은 지문 — 영역 지정 화면이 가진 표가 서버 모델과 같은지 확인."""
    try:
        표 = [list(m.Ls), list(m.Vs), list(m.Ts)]
    except TypeError:                     # 글자표가 없는 모의 모델(시험)
        return None
    return hashlib.sha256(json.dumps(표, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def 상자읽기(파일, 쪽, 상자들, 모델이름=None):
    상자들 = _상자목록(상자들)
    im, _ = 그림(파일, 쪽)
    for i, b in enumerate(상자들):
        if b[2] > im.width or b[3] > im.height:
            raise 손님오류(f"boxes[{i}]가 이미지 경계를 벗어납니다")
    모델 = 모델얻기(모델이름)
    with 계산차례():
        kL, kV, kT, cf = 모델.read(im, 상자들)
        bj = 모델.방점(im, 상자들) if getattr(모델, "방점있음", False) is True else None
    답 = dict(초=[int(v) for v in kL], 중=[int(v) for v in kV], 종=[int(v) for v in kT], 확신=[float(v) for v in cf])
    if bj is not None:
        답["방점"] = [int(v) for v in bj]            # 0 없음 · 1 한 점 · 2 두 점(중세) — 영역 지정이 한글 음절 뒤에 붙임
    표 = 글자표지문(모델)
    if 표:
        답["표"] = 표
    return 답


def 경계읽기(파일, 쪽, x0, x1):
    x0, x1 = _좌표(x0, "x0"), _좌표(x1, "x1")
    if not 0 <= x0 < x1:
        raise 손님오류("열 좌표는 0 <= x0 < x1이어야 합니다")
    배율 = onnx모델.경계폭 / (x1 - x0)
    if 배율 > 경계최대확대:
        raise 손님오류("열이 너무 좁습니다: 경계 검출 확대는 최대 4배입니다")
    _, g = 그림(파일, 쪽)
    if x1 > g.shape[1]:
        raise 손님오류("열 좌표가 이미지 경계를 벗어납니다")
    if max(8, int(round(g.shape[0] * 배율))) > 경계최대높이:
        raise 손님오류("경계 검출 이미지 높이가 처리 한도를 넘습니다")
    with 계산차례():
        p = align._검출기.경계확률(g, x0, x1)
    return dict(확률=[float(v) for v in p], 높이=int(g.shape[0]))


# ── WSGI ─────────────────────────────────────────────────────────────
def _json기본(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError(type(o))


공통머리 = [("Access-Control-Allow-Origin", "*"),
           ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
           ("Access-Control-Allow-Headers", "Content-Type"),
           ("X-Content-Type-Options", "nosniff")]

갈래 = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml", ".txt": "text/plain; charset=utf-8",
        ".md": "text/plain; charset=utf-8", ".onnx": "application/octet-stream"}

# 바깥 주소 → 정적 파일(앞에 서버 주소를 붙여 줄 소도구는 따로)
# 소도구는 한 묶음(공용 · 인식 · 교정) — 옛 주소 compare.js 도 같은 묶음(두 줄을 다 두어도 한 번만 섬)
소도구묶음 = ("공용.js", "소도구.js", "전사대조.js")
소도구들 = {"/ocr.js": 소도구묶음, "/소도구.js": 소도구묶음, "/compare.js": 소도구묶음, "/전사대조.js": 소도구묶음}
영역길 = ("/area/", "/영역지정/")
옛영역길 = "/region"                 # → /area/ 로 넘김


공개호스트 = "old-hangul-ocr.toolforge.org"
로컬호스트 = {"localhost", "127.0.0.1", "::1"}


def _주소검증(주소):
    """주소 검사 — HTTP(S) · 호스트 · 선택 경로만(제어문자는 먼저 거름)."""
    if not isinstance(주소, str) or not re.fullmatch(r"[A-Za-z0-9._~:/%\[\]-]+", 주소):
        raise ValueError("주소 문자")
    u = urllib.parse.urlsplit(주소)
    host = u.hostname
    if u.scheme not in ("http", "https") or not host or u.username or u.password or u.query or u.fragment:
        raise ValueError("주소 형식")
    if host != "::1" and not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*", host):
        raise ValueError("호스트 형식")
    if u.netloc.endswith(":") or (u.port is not None and not 1 <= u.port <= 65535):
        raise ValueError("포트")
    return u


def _바탕주소(env):
    # OCR_BASE 가 있으면 그 주소만 씀(요청 헤더 무시)
    base = os.environ.get("OCR_BASE")
    if base:
        try:
            _주소검증(base)
        except ValueError:
            raise 손님오류("OCR_BASE 주소 설정이 올바르지 않습니다", 500)
        return base.rstrip("/") + "/"
    # 전달 헤더도 허용 호스트만
    host = env.get("HTTP_X_FORWARDED_HOST") or env.get("HTTP_HOST") or "localhost"
    proto = env.get("HTTP_X_FORWARDED_PROTO") or env.get("wsgi.url_scheme", "http")
    try:
        u = _주소검증(f"{proto}://{host}")
        if proto not in ("http", "https") or u.path or u.hostname not in 로컬호스트 | {공개호스트}:
            raise ValueError("허용되지 않은 주소")
        if u.hostname == 공개호스트:
            if u.port not in (None, 443):
                raise ValueError("공개 포트")
            proto = "https"            # 공개 주소는 늘 HTTPS
    except ValueError:
        raise 손님오류("서버 주소 헤더가 올바르지 않습니다")
    return f"{proto}://{u.netloc.lower()}/"


def _서버문장(env, 유지=False):
    # JSON 문자열로 넣어 JS 에 안전하게
    주소 = json.dumps(_바탕주소(env), ensure_ascii=True)
    앞 = "window.옛한글OCR서버 || " if 유지 else ""
    return f"window.옛한글OCR서버 = {앞}{주소};\n".encode("utf-8")


def _경로(env):
    p = env.get("PATH_INFO") or "/"
    try:
        p = p.encode("latin-1").decode("utf-8")      # WSGI 는 경로를 latin-1 로 넘김
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return urllib.parse.unquote(p)


def _정적(start, 이름, 앞=b"", env=None):
    # 이름이 여럿이면 줄바꿈으로 이어 붙임(소도구 묶음)
    b = 앞
    for i, 하나 in enumerate((이름,) if isinstance(이름, str) else 이름):
        p = os.path.normpath(os.path.join(정적, 하나))
        if not p.startswith(os.path.normpath(정적) + os.sep) or not os.path.isfile(p):
            return _응답(start, {"오류": "없는 주소"}, 404)
        with open(p, "rb") as f:
            b += (b"\n" if i else b"") + f.read()
    # 브라우저가 가진 것과 같으면 본문 없이 304(편집 창을 열 때마다 소도구를 다시 받지 않게)
    꼬리표 = '"' + hashlib.sha256(b).hexdigest()[:20] + '"'
    if env is not None and 꼬리표 in [v.strip().removeprefix("W/") for v in (env.get("HTTP_IF_NONE_MATCH") or "").split(",")]:
        start("304 Not Modified", 공통머리 + [("ETag", 꼬리표), ("Cache-Control", "no-cache")])
        return [b""]
    머리 = 공통머리 + [("Content-Type", 갈래.get(os.path.splitext(p)[1], "application/octet-stream")),
                    ("Content-Length", str(len(b))), ("Cache-Control", "no-cache"), ("ETag", 꼬리표)]
    start("200 OK", 머리)
    return [b]


def _응답(start, obj, 코드=200):
    b = json.dumps(obj, ensure_ascii=False, default=_json기본).encode("utf-8")
    글 = {200: "200 OK", 400: "400 Bad Request", 404: "404 Not Found", 409: "409 Conflict", 500: "500 Internal Server Error",
         503: "503 Service Unavailable"}
    start(글.get(코드, f"{코드} Error"), 공통머리 + [("Content-Type", "application/json; charset=utf-8"),
                                                ("Content-Length", str(len(b))), ("Cache-Control", "no-store")])
    return [b]


def _몸(env):
    try:
        n = int(env.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        raise 손님오류("요청 길이가 올바르지 않습니다")
    if n < 0:
        raise 손님오류("요청 길이가 올바르지 않습니다")
    if n > 요청최대바이트:
        raise 손님오류("요청이 너무 큽니다")
    try:
        몸 = json.loads(env["wsgi.input"].read(n).decode("utf-8") or "{}") if n else {}
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise 손님오류("요청 본문은 올바른 UTF-8 JSON이어야 합니다")
    if not isinstance(몸, dict):
        raise 손님오류("요청 본문은 JSON 객체여야 합니다")
    return 몸


def _파일쪽(q):
    파일 = q.get("file") or q.get("파일") or ""
    if not isinstance(파일, str):
        raise 손님오류("file(파일 이름)은 문자열이어야 합니다")
    파일 = 파일.strip().replace("_", " ")
    for 머리 in ("File:", "파일:"):
        if 파일.startswith(머리):
            파일 = 파일[len(머리):]
    파일 = 파일.strip()
    if not 파일:
        raise 손님오류("file(파일 이름)이 없습니다")
    # 미디어위키 제목 규칙 — 255바이트까지 · 제어문자와 # < > [ ] | { } 는 못 씀
    if len(파일.encode("utf-8", "replace")) > 255 or re.search(r"[\x00-\x1f\x7f#<>\[\]|{}]", 파일):
        raise 손님오류("file(파일 이름)이 올바르지 않습니다")
    쪽 = q.get("page", q.get("쪽", 1))
    try:
        if isinstance(쪽, bool) or not isinstance(쪽, (str, int, float)) or (isinstance(쪽, float) and not 쪽.is_integer()):
            raise ValueError
        쪽 = int(쪽)
        if 쪽 < 1:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise 손님오류("page(쪽 번호)는 1 이상의 정수여야 합니다")
    return 파일, 쪽


def app(env, start):
    방식 = env.get("REQUEST_METHOD", "GET")
    경로 = _경로(env)
    if 방식 == "OPTIONS":
        start("204 No Content", 공통머리 + [("Access-Control-Max-Age", "86400")])
        return [b""]
    try:
        if 경로 in ("/", "/index.html"):
            return _정적(start, "index.html", env=env)
        if 경로 in 소도구들:
            앞 = _서버문장(env, 유지=True)
            return _정적(start, 소도구들[경로], 앞, env=env)
        if 경로 == 옛영역길 or 경로.startswith(옛영역길 + "/"):
            새 = "/area/" + 경로[len(옛영역길):].lstrip("/")
            qs = env.get("QUERY_STRING", "")
            start("301 Moved Permanently", [("Location", urllib.parse.quote(새) + ("?" + qs if qs else ""))])
            return [b""]
        for 길 in 영역길:
            if 경로 == 길.rstrip("/"):
                qs = env.get("QUERY_STRING", "")
                start("301 Moved Permanently", [("Location", urllib.parse.quote(길) + ("?" + qs if qs else ""))])
                return [b""]
            if 경로.startswith(길):
                이름 = 경로[len(길):] or "index.html"
                if 이름 == "서버.js":                # 영역 지정 화면을 서버 모드로(모델은 서버에서)
                    b = _서버문장(env)
                    start("200 OK", 공통머리 + [("Content-Type", "text/javascript; charset=utf-8"), ("Content-Length", str(len(b)))])
                    return [b]
                return _정적(start, os.path.join("영역지정", 이름), env=env)
        if 경로 == "/api/health":
            return _응답(start, dict(모델=판정보, 스레드=스레드, 살핀파일=len(_살핀), 판형기억오래둠=판형기억오래,
                                  켠지초=round(time.time() - 켠때), 검출기=검출망 is not None, 서식감지=서식망 is not None,
                                  검출모델들=sorted(검출모델들) if 검출망 is not None else [],
                                  따로검출기=["medieval"] if 검출망 is not None and 중세검출망 is not None else [],
                                  모델들=dict(모델이름들)))
        q = {k: v[0] for k, v in urllib.parse.parse_qs(env.get("QUERY_STRING", "")).items()}
        if 경로 == "/api/inspect":
            파일, _ = _파일쪽(q)
            s = 살핌상태(파일, 조회요청=True, 윗주만=q.get("for") == "read")     # 인식은 윗주 판정만
            return _응답(start, s, 503 if s["상태"] in ("바쁨", "붐빔") else 200)
        if 경로 == "/api/tables":
            m = 모델얻기(q.get("model"))
            return _응답(start, dict(초성=m.Ls, 중성=m.Vs, 종성=m.Ts, 표=글자표지문(m), 작은글자뺌=getattr(m, "작은글자뺌", True)))
        if 방식 != "POST":
            return _응답(start, {"오류": "없는 주소"}, 404)
        몸 = _몸(env)
        파일, 쪽 = _파일쪽(몸)
        if 경로 == "/api/reinspect":
            s = 살핌상태(파일, 다시=True)
            return _응답(start, s, 503 if s["상태"] == "바쁨" else 200)
        if 경로 == "/api/read":
            문턱 = 몸.get("threshold", 표시문턱)
            try:
                if isinstance(문턱, bool):
                    raise ValueError
                문턱 = float(문턱)
                if not 0 <= 문턱 <= 1:
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                raise 손님오류("threshold(확신 문턱)는 0~1 사이의 숫자여야 합니다")
            return _응답(start, _무겁게(읽기, 파일, 쪽, 문턱, 몸.get("model"), 몸.get("spacing") is not False, 몸.get("styles") is True))
        if 경로 == "/api/compare":
            본문 = 몸.get("text") if 몸.get("text") is not None else 몸.get("본문")
            if not isinstance(본문, str):
                raise 손님오류("text(본문)가 없습니다")
            if len(본문) > 본문최대글자:
                raise 손님오류(f"text(본문)가 너무 깁니다(최대 {본문최대글자:,}자)")
            return _응답(start, _무겁게(맞대기, 파일, 쪽, 본문, 몸.get("model"), 몸.get("spacing") is True, 몸.get("styles") is True))
        if 경로 == "/api/boxes":
            상자 = 몸.get("boxes", [])
            return _응답(start, _무겁게(상자읽기, 파일, 쪽, 상자, 몸.get("model")))
        if 경로 == "/api/area-read":
            return _응답(start, _무겁게(영역자동읽기, 파일, 쪽, 몸.get("model"), 몸.get("width"), 몸.get("height")))
        if 경로 == "/api/edge":
            return _응답(start, _무겁게(경계읽기, 파일, 쪽, 몸.get("x0"), 몸.get("x1")))
        if 경로 == "/api/detect":
            return _응답(start, _무겁게(검출하기, 파일, 쪽, 몸.get("box"), 몸.get("model")))
        if 경로 == "/api/styles":
            return _응답(start, _무겁게(서식자리, 파일, 쪽, 몸.get("model"), 몸.get("width"), 몸.get("height")))
        return _응답(start, {"오류": "없는 주소"}, 404)
    except 손님오류 as e:
        return _응답(start, dict({"오류": str(e)}, **e.덧), e.코드)
    except Exception:
        traceback.print_exc()                  # 자세한 것은 서버 기록에만
        return _응답(start, {"오류": "서버에서 오류가 났습니다"}, 500)


if __name__ == "__main__":                     # 내 컴퓨터에서 시험 — python old-hangul-ocr-toolforge/app.py [포트]
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server

    class 여럿(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class 조용히(WSGIRequestHandler):
        def log_message(self, fmt, *a):
            pass

    문 = int(sys.argv[1]) if len(sys.argv) > 1 else 8761
    with make_server("127.0.0.1", 문, app, server_class=여럿, handler_class=조용히) as s:
        print(f"옛한글 OCR 서버 — http://localhost:{문}/  (멈추려면 Ctrl+C)")
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            print("멈췄습니다.")
