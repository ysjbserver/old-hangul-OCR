# -*- coding: utf-8 -*-
"""
1단계 — 이미 전사된 페이지를 모아 온다.

사용법:
    python 근원/부품/step1_collect.py "신약젼셔 (1904년).pdf"
    python 근원/부품/step1_collect.py "신약젼셔 (1904년).pdf" --max 20      # 우선 20쪽만 시험
    python 근원/부품/step1_collect.py "신약젼셔 (1904년).pdf" --as 신약1904  # 폴더 이름 지정
    python 근원/부품/step1_collect.py --adopt "신약젼셔 (1904년).pdf"        # v1 폴더 넘겨받기

결과:
    data/신약젼셔_1904년/text/0757.txt
    data/신약젼셔_1904년/img/0757.jpg
    data/신약젼셔_1904년/문헌.txt
"""
import os, re, sys, time, json, shutil, threading
import urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from PIL import Image

import 경로

# ─────────────────────────────────────────────────────────────────────
#  CONTACT — User-Agent 에 넣을 연락처(위키미디어 규칙). 영문·숫자만(HTTP 헤더).
#  돌릴 때 환경변수 OCR_CONTACT에서 읽음.
#  Toolforge 에서는 `toolforge envvars create OCR_CONTACT "<연락처>"` 로 넣음 · 없으면 연락처 없이 요청.
CONTACT = ""


def _연락처():
    v = os.environ.get("OCR_CONTACT", "").strip()
    if not v and not 경로.묶음:
        try:
            with open(os.path.join(경로.자료, "연락처.txt"), encoding="utf-8") as f:
                v = f.read().strip()
        except OSError:
            pass
    return v or CONTACT


_연 = _연락처()
UA      = (f"OldHangulOCR/0.4 ({_연})" if _연 else "OldHangulOCR/0.4").encode("ascii", "ignore").decode()
WORKERS = 3        # 동시 내려받기 수(위키미디어 권장 상한 3)
WIDTH   = 1920     # 썸네일 폭. 1280 과 1920 만 받아집니다.
# ─────────────────────────────────────────────────────────────────────

API = "https://ko.wikisource.org/w/api.php"
_print_lock = threading.Lock()

def slugify(pdf):
    s = re.sub(r"\.(pdf|djvu)$", "", pdf, flags=re.I)
    s = re.sub(r"[()\[\]{}]", "", s)
    s = re.sub(r'[\\/:*?"<>|]', "", s)
    return re.sub(r"\s+", "_", s.strip()) or "문헌"

class 너무큼(Exception):
    """받은 것이 `_open(최대=)` 를 넘음 — 다시 시도하지 않음."""


최대대기 = 60                 # Retry-After 를 이 초까지만 따름(받기 자리를 오래 쥐지 않게)
시도수 = 6                    # `_open` 의 시도 횟수 · 한 번의 응답 기다림(초) — 서버(app.py)는 짧게 바꿈
응답대기 = 90
API최대 = 64 * 2**20         # 위키 API 응답 한 번의 바이트 한도


def _기다릴초(값, attempt):
    """Retry-After(초 · 날짜 꼴 · 잘못된 값) → 기다릴 초(최대 `최대대기`)."""
    try:
        초 = max(0, int(str(값).strip()))
    except (TypeError, ValueError):
        초 = 5
    return min(최대대기, 초 + attempt * 5)


허용도메인 = ("wikimedia.org", "wikisource.org", "wikipedia.org", "wikidata.org")   # 받는 곳 · 주소 이동 대상 모두


class 허용밖(ValueError):
    """https 위키미디어 주소가 아님(처음 주소 · 주소 이동 대상) — 다시 시도하지 않음."""


def 허용주소(url):
    u = urllib.parse.urlsplit(url)
    h = (u.hostname or "").lower()
    return u.scheme == "https" and any(h == d or h.endswith("." + d) for d in 허용도메인)


class _이동검사(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not 허용주소(newurl):
            raise 허용밖(f"허용하지 않는 주소로 이동: {urllib.parse.urlsplit(newurl).hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_여는것 = urllib.request.build_opener(_이동검사)


def _open(url, method="GET", timeout=None, 최대=None):
    """429/503 을 만나면 Retry-After 만큼 기다렸다 다시 시도한다. `최대` 바이트를 넘으면 `너무큼`.
    https 위키미디어 주소(`허용도메인`)만 — 처음 주소 · 주소 이동 대상 모두 아니면 `허용밖`."""
    if not 허용주소(url):
        raise 허용밖(f"허용하지 않는 주소: {urllib.parse.urlsplit(url).hostname}")
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method=method)
    for attempt in range(시도수):
        마지막 = attempt + 1 >= 시도수                # 마지막 시도 뒤에는 쉬지 않고 바로 실패
        try:
            with _여는것.open(req, timeout=timeout or 응답대기) as res:
                if 최대 is None:
                    return res.read()
                data = res.read(최대 + 1)
            if len(data) > 최대:
                raise 너무큼(url)
            return data
        except (너무큼, 허용밖):
            raise
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                if 마지막:
                    break
                wait = _기다릴초(e.headers.get("Retry-After") or 5, attempt)
                with _print_lock:
                    print(f"    (서버가 잠시 쉬라고 합니다 — {wait}초 대기)")
                time.sleep(wait); continue
            raise
        except Exception:
            if not 마지막:
                time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"요청에 계속 실패했습니다: {url[:80]}…")

def api(**params):
    params.setdefault("format", "json")
    params.setdefault("formatversion", "2")
    return json.loads(_open(API + "?" + urllib.parse.urlencode(params), 최대=API최대).decode("utf-8"))

판파일 = "판번호.json"      # data/<문헌>/ — 쪽마다 받은 판 번호(`제작/자료갱신.py` 가 견줌)


def list_pages(pdf, 판=False):
    """전사된 (쪽번호, 위키텍스트) — 판=True 면 (쪽번호, 위키텍스트, 판 번호). 한 번에 50쪽씩 받아 온다."""
    out, cont = [], {}
    최소 = int(os.environ.get("OCR_받기최소단계", "0"))    # 3 이면 교정 · 검증된 쪽만(텍스트 레이어 필요 색인 — 안 된 쪽은 원문 글자층)
    while True:
        r = api(action="query", generator="allpages", gapnamespace=250,
                gapprefix=pdf + "/", gaplimit=50,
                prop="revisions|proofread" if 최소 else "revisions", rvprop="content|ids", rvslots="main", **cont)
        for p in r.get("query", {}).get("pages", []):
            m = re.search(r"/(\d+)$", p["title"])
            if 최소 and p.get("proofread", {}).get("quality", 0) < 최소:
                continue
            if m and "revisions" in p:
                rev = p["revisions"][0]
                out.append((int(m.group(1)), rev["slots"]["main"]["content"]) + ((rev["revid"],) if 판 else ()))
        if "continue" in r:
            cont = r["continue"]
        else:
            break
    return sorted(out)

def url_pattern(pdf):
    """
    썸네일 주소를 한 번만 물어 쪽번호 · 폭을 갈아 끼울 틀로.
    ⚠ API 는 요청한 너비를 무시하므로 `/page{N}-1920px-` 을 주소에 직접 넣음.
    """
    r = api(action="query", prop="imageinfo", titles="File:" + pdf,
            iiprop="url", iiurlwidth=500, iiurlparam="page1-500px")
    ii = r["query"]["pages"][0].get("imageinfo")
    if not ii or not ii[0].get("thumburl"):
        raise RuntimeError(f"'{pdf}' 의 썸네일 주소를 찾지 못했습니다. 파일명을 확인해 주세요.")
    u = ii[0]["thumburl"].split("?")[0]
    return re.sub(r"/page\d+-\d+px-", f"/page{{N}}-{WIDTH}px-", u, count=1)

def _width_of(path):
    """이미 있는 파일의 가로 크기. 열 수 없으면 0."""
    try:
        with Image.open(path, formats=("JPEG",)) as im:        # 받는 쪽 그림은 JPEG 만(`_fetch_one` 머리 확인과 같게)
            return im.size[0]
    except Exception:
        return 0

_받는쪽 = {}                    # 파일 경로 → [잠금, 쓰는 스레드 수] — 같은 쪽은 한 번에 한 스레드만 받음
_받는쪽잠금 = threading.Lock()

def fetch_one(pat, n, path, 최대=None):
    열쇠 = os.path.abspath(path)
    with _받는쪽잠금:
        칸 = _받는쪽.setdefault(열쇠, [threading.Lock(), 0])
        칸[1] += 1
    try:
        with 칸[0]:
            return _fetch_one(pat, n, path, 최대)
    finally:
        with _받는쪽잠금:                       # 기다리는 스레드가 없으면 잠금을 버림(쌓이지 않게)
            칸[1] -= 1
            if not 칸[1]:
                del _받는쪽[열쇠]

def _fetch_one(pat, n, path, 최대=None):
    # 이미 있어도 너비가 WIDTH 가 아니면 다시 받는다.
    if os.path.exists(path):
        if _width_of(path) == WIDTH:
            return "skip"
        os.remove(path)
    data = _open(pat.replace("{N}", str(n)), 최대=최대)
    if not data.startswith(b"\xff\xd8"):          # JPEG인지 확인
        return "fail"
    # 임시 파일에 다 쓴 뒤 옮김 — 다른 프로세스가 반쯤 쓴 그림을 읽지 않게
    tmp = f"{path}.{os.getpid()}.part"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        if _width_of(tmp) != WIDTH:               # 엉뚱한 크기를 받았으면 실패 처리
            return "small"
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return "ok"

def collect(pdf, slug, limit=None):
    root = os.path.join(경로.데이터, slug)
    tdir, idir = os.path.join(root, "text"), os.path.join(root, "img")
    os.makedirs(tdir, exist_ok=True); os.makedirs(idir, exist_ok=True)
    with open(os.path.join(root, "문헌.txt"), "w", encoding="utf-8") as f:
        f.write(pdf + "\n")

    print(f"[1/3] '{pdf}' 의 전사된 페이지를 찾는 중…")
    pages = list_pages(pdf, 판=True)
    if limit: pages = pages[:limit]
    print(f"      {len(pages)}쪽 발견  →  data/{slug}/")

    print("[2/3] 위키텍스트 저장 중…")
    for n, body, _ in pages:
        with open(os.path.join(tdir, f"{n:04d}.txt"), "w", encoding="utf-8") as f:
            f.write(body)
    판경로 = os.path.join(root, 판파일)                 # 내용과 같은 응답에서 받은 판 번호 — 그 사이 고친 판을 놓치지 않게
    옛 = json.load(open(판경로, encoding="utf-8")) if os.path.exists(판경로) else {}
    옛.setdefault("판", {}).update({f"{n:04d}": rev for n, _, rev in pages})
    옛["받은때"] = time.strftime("%Y-%m-%d %H:%M")
    with open(판경로, "w", encoding="utf-8") as f:
        json.dump(옛, f, ensure_ascii=False, indent=1)

    print(f"[3/3] 스캔 이미지 내려받는 중 (동시 {WORKERS}개)…")
    pat = url_pattern(pdf)
    done = {"ok": 0, "skip": 0, "fail": 0, "small": 0}
    t0 = time.time()

    def work(item):
        n = item[0]
        try:
            res = fetch_one(pat, n, os.path.join(idir, f"{n:04d}.jpg"))
        except Exception as e:
            res = "fail"
            with _print_lock: print(f"      {n}쪽 실패 — {e}")
        with _print_lock:
            done[res] += 1
            c = sum(done.values())
            if c % 10 == 0 or c == len(pages):
                el = time.time() - t0
                rate = c / el if el else 0
                left = (len(pages) - c) / rate if rate else 0
                print(f"      {c}/{len(pages)}쪽  ({rate:.1f}쪽/초, 남은 시간 약 {left/60:.1f}분)")

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        list(ex.map(work, pages))

    print(f"\n완료 — 새로 받음 {done['ok']}쪽 / 이미 있음 {done['skip']}쪽 "
          f"/ 실패 {done['fail']}쪽 / 크기이상 {done['small']}쪽")
    print(f"       걸린 시간 {(time.time()-t0)/60:.1f}분  →  data/{slug}/")
    if done["small"]:
        print(f"\n※ {done['small']}쪽이 요청한 {WIDTH}px 이 아닌 크기로 왔습니다.")
        print("  WIDTH 를 1280 으로 바꿔 다시 실행해 보세요. 둘 중 하나는 반드시 받아집니다.")

def adopt(pdf):
    slug = slugify(pdf); dst = os.path.join(경로.데이터, slug)
    if not (os.path.isdir(os.path.join(경로.데이터, "text")) or os.path.isdir(os.path.join(경로.데이터, "img"))):
        print("옮길 data/text, data/img 폴더가 없습니다."); return
    os.makedirs(dst, exist_ok=True)
    for sub in ("text", "img"):
        src = os.path.join(경로.데이터, sub)
        if not os.path.isdir(src): continue
        os.makedirs(os.path.join(dst, sub), exist_ok=True)
        n = 0
        for name in os.listdir(src):
            shutil.move(os.path.join(src, name), os.path.join(dst, sub, name)); n += 1
        os.rmdir(src)
        print(f"  data/{sub}/ 의 {n}개 파일 → data/{slug}/{sub}/")
    with open(os.path.join(dst, "문헌.txt"), "w", encoding="utf-8") as f:
        f.write(pdf + "\n")
    print(f"\n완료 — '{pdf}' 로 정리했습니다.")

def main(args=None):
    args = sys.argv[1:] if args is None else args
    if not args: print(__doc__); sys.exit(1)
    if args[0] == "--adopt":
        if len(args) < 2: print('사용법: python 근원/부품/step1_collect.py --adopt "<파일명>.pdf"'); sys.exit(1)
        adopt(args[1]); return

    pdf = args[0]
    slug = args[args.index("--as") + 1] if "--as" in args else slugify(pdf)
    limit = int(args[args.index("--max") + 1]) if "--max" in args else None

    if os.path.isdir(os.path.join(경로.데이터, "text")) or os.path.isdir(os.path.join(경로.데이터, "img")):
        print("잠깐 — 이전 버전이 만든 data/text 또는 data/img 폴더가 남아 있습니다.")
        print("어느 문헌 것인지 알 수 없어 그대로 두면 섞입니다. 먼저 아래를 실행해 주세요:\n")
        print('    python 근원/부품/step1_collect.py --adopt "<그 문헌의 파일명>.pdf"\n')
        sys.exit(1)

    collect(pdf, slug, limit)

if __name__ == "__main__":
    main()
