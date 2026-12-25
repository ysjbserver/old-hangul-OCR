/*
 * 옛한글 OCR — 영역 지정 화면의 읽기 셈 (파이썬을 옮긴 것)
 *
 * ⚠ 파이썬과 짝 — 규칙이 같아야 함:
 *   scan.py        열찾기 · 가장자리후보 · 광곽 · 글자구간 · 자를후보 · 열가르기 · 쪽기하 · 가름줄 판형
 *   page.py        쪽건강 · 테두리열버리기(안 씀) · 기하 · 판형정하기
 *   align.py       자를계획 · 열마다읽기 · 가장자리다듬기 · 쪽읽기
 *   ocr.py         오리기 · 글자
 *   step4_read.py  확신표시 · 줄글월
 */
(function (전역) {
"use strict";

// ════════════════════════════════════════════════════════════════════
//  파이썬의 셈을 그대로 옮긴 것들 — ⚠ "대충 같은 것" 으로 바꾸지 말 것
// ════════════════════════════════════════════════════════════════════

/**
 * 파이썬 `round()` — 은행가 반올림(0.5 는 짝수 쪽). `Math.round` 와 다름
 * ⚠ `est` 와 빠진 열 채우기에서 결과가 바뀜
 */
function 반올림(x) {
  const f = Math.floor(x), d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return (f % 2 === 0) ? f : f + 1;
}

/** numpy `np.median` — 짝수 개면 가운데 **둘의 평균**. */
function 중앙값(a) {
  if (!a.length) return NaN;
  const s = Float64Array.from(a).sort();
  const m = s.length >> 1;
  return (s.length % 2) ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** numpy `np.percentile` 의 기본값(선형 보간). */
function 백분위(a, q) {
  if (!a.length) return NaN;
  const s = Float64Array.from(a).sort();
  const p = (s.length - 1) * q / 100;
  const lo = Math.floor(p), hi = Math.ceil(p);
  return lo === hi ? s[lo] : s[lo] * (hi - p) + s[hi] * (p - lo);
}

/** 파이썬 `int()` — 0 쪽으로 자름. 음수에서 `Math.floor` 와 다릅니다. */
const 자름 = Math.trunc;

/** numpy `np.percentile`(선형) — 0~255 값의 셈표(`셈`)로, 정렬 없이. n = 값 개수 */
function 백분위8(셈, n, q) {
  const v = (n - 1) * (q / 100), lo = Math.floor(v), t = v - lo;
  const 값 = function (k) { let c = 0; for (let x = 0; x < 256; x++) { c += 셈[x]; if (c > k) return x; } return 255; };
  const a = 값(lo), b = 값(Math.min(n - 1, lo + 1)), d = b - a;
  return t >= 0.5 ? b - d * (1 - t) : a + d * t;
}

// ════════════════════════════════════════════════════════════════════
//  회색조 그림 한 장 — {너비, 높이, 값}  값[y*너비 + x]
// ════════════════════════════════════════════════════════════════════

/**
 * RGBA → 회색조.
 * ⚠ `PIL.convert("L")` 과 같은 고정소수점 식 — `0.299R+…` 반올림은 1 씩 어긋남
 */
function 그림만들기(rgba, 너비, 높이) {
  const v = new Uint8Array(너비 * 높이);
  for (let i = 0, j = 0; i < v.length; i++, j += 4) {
    v[i] = (rgba[j] * 19595 + rgba[j + 1] * 38470 + rgba[j + 2] * 7471 + 32768) >> 16;
  }
  return 종이만({ 너비: 너비, 높이: 높이, 값: v });
}

// `scan.PAPER_BAND` — (아주 어두움, 줄의 어두운 몫, 덩이 넓이, 가장자리 가까이) · null = 끔
const PAPER_BAND = [60, 0.6, 0.04, 0.08];

/** `scan._가장자리띠` — 가장자리 가까이에서 시작하는 넓은 검은 덩이의 안쪽 [a, b) */
function 가장자리띠(띠, 넓이, 가까이) {
  const n = 띠.length;
  let a = 0, b = n, i = 0;
  while (i < n) {
    if (띠[i]) {
      let j = i;
      while (j < n && 띠[j]) j++;
      if (j - i >= 넓이 * n) {
        if (i <= 가까이 * n) a = Math.max(a, j);
        if (j >= (1 - 가까이) * n) b = Math.min(b, i);
      }
      i = j;
    } else i++;
  }
  return b - a > 0.3 * n ? [a, b] : [0, n];
}

/** `scan._종이만` — 스캐너 검은 띠(종이 밖)를 흰색으로. 띠가 없으면 그대로(같은 객체) */
function 종이만(g) {
  if (!PAPER_BAND) return g;
  const [문턱, 몫, 넓이, 가까이] = PAPER_BAND, W = g.너비, H = g.높이, v = g.값;
  const 줄 = new Array(H);
  for (let y = 0; y < H; y++) {
    let k = 0;
    for (let x = 0, o = y * W; x < W; x++) if (v[o + x] < 문턱) k++;
    줄[y] = k / W > 몫;
  }
  const [y0, y1] = 가장자리띠(줄, 넓이, 가까이);
  const 셈 = new Float64Array(W);
  for (let y = y0; y < y1; y++) for (let x = 0, o = y * W; x < W; x++) if (v[o + x] < 문턱) 셈[x]++;
  const 칸 = new Array(W);
  for (let x = 0; x < W; x++) 칸[x] = 셈[x] / (y1 - y0) > 몫;
  const [x0, x1] = 가장자리띠(칸, 넓이, 가까이);
  if (y0 === 0 && y1 === H && x0 === 0 && x1 === W) return g;
  const out = new Uint8Array(W * H).fill(255);
  for (let y = y0; y < y1; y++) out.set(v.subarray(y * W + x0, y * W + x1), y * W + x0);
  return { 너비: W, 높이: H, 값: out };
}

/** 이미지/캔버스 → 회색조 그림. */
function 그림읽기(src) {
  const w = src.naturalWidth || src.width;
  const h = src.naturalHeight || src.height;
  let cv;
  if (typeof OffscreenCanvas !== "undefined") cv = new OffscreenCanvas(w, h);
  else { cv = document.createElement("canvas"); cv.width = w; cv.height = h; }
  const cx = cv.getContext("2d", { willReadFrequently: true });
  cx.drawImage(src, 0, 0);
  return 그림만들기(cx.getImageData(0, 0, w, h).data, w, h);
}

// ════════════════════════════════════════════════════════════════════
//  scan.py
// ════════════════════════════════════════════════════════════════════

let INK = 120;          // 이보다 어두우면 잉크로 본다
let GLYPH = 0.35;       // 글자가 있는 줄은 열 폭의 이만큼 이상이 잉크다
let SPAN_EXTEND = true, SPAN_LOW = 0.15, SPAN_REACH = 1.5, SPAN_GAP = 0.4;   // scan._이어잡기
let SPAN_ALIGN = [0.3, 1.5], SPAN_ALIGN_Q = 75;   // scan._끝맞추기 — (읽을 때만) 꽉 찬 열의 끝을 맞춘 구간을 후보로(null = 끔)
let GRID = [1.15, 1.5, 0.01];   // scan.GRID — (읽을 때만) 판짜임 열 간격으로 열을 다시 짠 격자 후보(`격자기하`) [넓음, 틈, 잉크몫] (null = 끔)
let SPAN_FAINT = 160;   // scan._연한머리잇기 — 흐린 열 머리를 이 밝기 미만으로 다시 찾음(0 = 끔)
let INK_FAINT = [70, 45];   // scan.INK_FAINT — (읽을 때만) 흐린 잉크 쪽의 잉크 문턱(`연한잉크문턱`). null = 끔
let INK_DARK = [40, 6];     // scan.INK_DARK — (읽을 때만) 어두운 종이: 종이 중앙값 − [0] 이 INK − [1] 이하이면 그 값을 문턱으로. null = 끔
const GRID_STARVED = 2.0;  // align.GRID_STARVED — 격자가 글자를 이 배 넘게 읽고 확신 글자도 많으면 격자(`잉크골라`)
let FAINT_PICK = 0.93;     // align.FAINT_PICK — 흐린 쪽 두 기하 중 이 확신 넘는 글자가 많은 쪽(`잉크골라`)
let TAIL_RULED = 0.5;   // scan.TAIL_RULED — 열 쌍의 이 몫 넘게 세로줄이 있을 때만 꼬리선(아래 가는 가로줄 빼기)을 끔. 0 = 한 쌍만 있어도 끔
let FRAME_LOCAL = true, FRAME_LOCAL_FILL = 0.6, FRAME_LOCAL_REACH = 0.35, FRAME_LOCAL_EDGE = 8;   // scan._열광곽
let FRAME_CURVE = 160, FRAME_CURVE_BAND = 0.08, FRAME_CURVE_FILL = [0.8, 0.6], FRAME_CURVE_REACH = 1.0, FRAME_CURVE_JUMP = 0.3, FRAME_CURVE_BG = 0.75;   // scan._휜광곽(0 = 끔)
let YX_RATIO = 0.867;   // 세로 자간 ÷ 가로 자간 (기본값)

let FRAME_SEG = 300, FRAME_FILL = 0.85, FRAME_AGREE = 0.6;   // scan.py 와 같은 값
let FRAME_GUTTER = 0.6;   // scan.FRAME_GUTTER — (읽을 때) 옛 광곽 줄은 옆 고랑의 이 몫 넘게 찬 것만 (null = 끔)
let FRAME_ONESIDE = true;   // scan.FRAME_ONESIDE — (읽을 때) 위 · 아래 광곽을 둘 다 못 찾은 쪽은 한쪽씩 다시
let FRAME_GUTTER_CUT = 0.6;   // scan.FRAME_GUTTER_CUT — 자르는 경로의 같은 규칙(대조용 — 브라우저는 읽기만 함)

/**
 * `scan.세로줄있나` — x 가 [xa, xb) 인 띠에 끊기지 않은 세로줄(광곽 선·제본 골)이
 * 있는가. [T, B) 를 토막으로 나눠, 토막마다 어느 x 한 줄이라도 잉크가 덮개 이상이면
 * 그 토막에 줄이 있다. 토막의 합의 이상에 있으면 참.
 */
function 세로줄있나(g, xa, xb, T, B) {
  const a = Math.trunc(Math.min(xa, xb)), b = Math.trunc(Math.max(xa, xb));
  if (b - a < 3) return false;
  const v = g.값, W = g.너비;
  let 칸 = 0, 맞 = 0;
  for (let y = T; y < B - Math.floor(FRAME_SEG / 2); y += FRAME_SEG) {
    const y1 = Math.min(B, y + FRAME_SEG), 줄수 = y1 - y;
    칸++;
    for (let x = a; x < b; x++) {
      let s = 0;
      for (let yy = y; yy < y1; yy++) if (v[yy * W + x] < INK) s++;
      if (s >= FRAME_FILL * 줄수) { 맞++; break; }
    }
  }
  return 칸 > 0 && 맞 >= 칸 * FRAME_AGREE;
}

/**
 * `scan.칸모양` — 상자 [x0,y0,x1,y1] 안 잉크의 [가로 폭 비율, 한 행이 폭을 채운
 * 최대 비율]. 잉크가 없으면 [0, 0].
 */
function 칸모양(g, b) {
  const v = g.값, W = g.너비;
  const x0 = Math.max(0, b[0]), x1 = Math.min(W, b[2]);
  const y0 = Math.max(0, b[1]), y1 = Math.min(g.높이, b[3]);
  const w = x1 - x0;
  if (w <= 0 || y1 <= y0) return [0.0, 0.0];
  let 왼 = -1, 오른 = -1, 행최대 = 0;
  for (let y = y0; y < y1; y++) {
    let s = 0; const o = y * W;
    for (let x = x0; x < x1; x++) {
      if (v[o + x] < INK) {
        s++;
        if (왼 < 0 || x - x0 < 왼) 왼 = x - x0;
        if (x - x0 > 오른) 오른 = x - x0;
      }
    }
    if (s > 행최대) 행최대 = s;
  }
  if (왼 < 0) return [0.0, 0.0];
  return [(오른 - 왼 + 1) / w, 행최대 / w];
}

let EDGE_MOVE = true, EDGE_MOVE_GAP = 0.45, EDGE_MOVE_MIN = 0.6, EDGE_MOVE_INK = 0.45;   // scan.py 와 같은 값

/** `scan.세로줄자리` — 줄이 있으면 [줄 왼끝, 줄 오른끝](토막마다의 중앙값), 없으면 null. */
function 세로줄자리(g, xa, xb, T, B) {
  const a = Math.trunc(Math.min(xa, xb)), b = Math.trunc(Math.max(xa, xb));
  if (b - a < 3) return null;
  const v = g.값, W = g.너비;
  let 칸 = 0; const 왼 = [], 오 = [];
  for (let y = T; y < B - Math.floor(FRAME_SEG / 2); y += FRAME_SEG) {
    const y1 = Math.min(B, y + FRAME_SEG), 줄수 = y1 - y;
    칸++;
    let 첫 = -1, 끝 = -1;
    for (let x = a; x < b; x++) {
      let s = 0;
      for (let yy = y; yy < y1; yy++) if (v[yy * W + x] < INK) s++;
      if (s >= FRAME_FILL * 줄수) { if (첫 < 0) 첫 = x; 끝 = x; }
    }
    if (첫 >= 0) { 왼.push(첫); 오.push(끝); }
  }
  if (칸 === 0 || 왼.length < 칸 * FRAME_AGREE) return null;
  return [중앙값(왼), 중앙값(오)];
}

/** `scan._줄에서비키기` — 쪽 끝 후보 열 상자 안으로 세로줄이 지나면 줄 안쪽으로 옮긴다. */
function 줄에서비키기(g, cols0, xpitch, T, B) {
  const cols = cols0.map(function (c) { return [c[0], c[1]]; });
  const n = cols.length;
  if (n < 6) return cols;
  const w = Math.trunc(중앙값(cols.map(function (c) { return c[1] - c[0]; })));
  const 가 = function (c) { return (c[0] + c[1]) / 2; };
  const W = g.너비, v = g.값;
  const 잉크 = function (a, b) {
    const x0 = Math.max(0, a), x1 = Math.min(W, Math.max(0, b));
    if (b <= a || x1 <= x0 || B <= T) return 0.0;
    let s = 0;
    for (let y = T; y < B; y++) { const o = y * W; for (let x = x0; x < x1; x++) if (v[o + x] < INK) s++; }
    return s / ((B - T) * (x1 - x0));
  };
  const 가운데들 = [];
  for (let i = 3; i < n - 3; i++) 가운데들.push(잉크(cols[i][0], cols[i][1]));
  const 기준잉크 = n > 6 ? 중앙값(가운데들) : 0.0;
  const m = Math.min(3, n >> 1), ks = [];
  for (let k = 0; k < m; k++) ks.push(k);
  for (let k = n - 1; k > n - 1 - m; k--) ks.push(k);
  ks.forEach(function (k) {
    const a = cols[k][0], b = cols[k][1];
    const 줄 = 세로줄자리(g, a, b, T, B);
    if (줄 === null) return;
    const 오른끝 = k < (n >> 1);
    const 안 = 오른끝 ? cols[k + 1] : cols[k - 1];
    let c;
    if (오른끝) {
      c = Math.max(줄[0] - xpitch * EDGE_MOVE_GAP, 가(안) + xpitch * EDGE_MOVE_MIN);
      if (c >= 가([a, b])) return;
    } else {
      c = Math.min(줄[1] + xpitch * EDGE_MOVE_GAP, 가(안) - xpitch * EDGE_MOVE_MIN);
      if (c <= 가([a, b])) return;
    }
    const 새 = [Math.trunc(c - w / 2), Math.trunc(c + w / 2)];
    if (잉크(새[0], 새[1]) < 기준잉크 * EDGE_MOVE_INK) return;
    cols[k] = 새;
  });
  return cols;
}

/** 열 [x0,x1) 에서 y 줄마다 잉크 픽셀 수. */
function 열잉크(g, x0, x1) {
  const p = new Float64Array(g.높이), v = g.값, W = g.너비;
  for (let y = 0; y < g.높이; y++) {
    let s = 0; const o = y * W;
    for (let x = x0; x < x1; x++) if (v[o + x] < INK) s++;
    p[y] = s;
  }
  return p;
}

/** `scan._columns_at` — 한 문턱으로 잉크 덩어리를 잡아 [덩어리들, 자간]. */
function 덩어리잡기(ink, W, th, 얇음) {
  let runs = [];
  let s = null;
  for (let x = 0; x < W; x++) {
    if (ink[x] > th && s === null) s = x;
    else if (ink[x] <= th && s !== null) { if (x - s > 10) runs.push([s, x]); s = null; }
  }
  if (s !== null && W - s > 10) runs.push([s, W]);
  if (얇음) runs = runs.filter(function (r) { return r[1] - r[0] >= 얇음; });   // 점선 계선(`PITCH_THIN`)
  if (runs.length < 3) return null;

  const wmed = 중앙값(runs.map(function (r) { return r[1] - r[0]; }));
  const r2 = runs.filter(function (r) { return (r[1] - r[0]) > wmed * 0.55; });
  if (r2.length < 3) return null;

  const cen = r2.map(function (r) { return (r[0] + r[1]) / 2; });
  const d = [];
  for (let i = 1; i < cen.length; i++) {
    const gg = cen[i] - cen[i - 1];
    if (gg > 40) d.push(gg);
  }
  if (!d.length) return null;
  return [r2, 중앙값(d)];
}

/** `scan._drop_margin_column` — 양 끝에서 이웃과 유난히 먼 열(판심)을 뗀다. */
function 판심떼기(cols, ratio) {
  if (ratio === undefined) ratio = 1.18;
  for (let t = 0; t < 2; t++) {
    if (cols.length < 5) break;
    const cen = cols.map(function (c) { return (c[0] + c[1]) / 2; });
    const gaps = [];
    for (let i = 0; i + 1 < cen.length; i++) gaps.push(cen[i + 1] - cen[i]);
    const med = 중앙값(gaps);
    if (!(med > 0)) break;
    if (gaps[0] > med * ratio) cols = cols.slice(1);
    else if (gaps[gaps.length - 1] > med * ratio) cols = cols.slice(0, -1);
    else break;
  }
  return cols;
}

/**
 * `scan.find_columns` — 열 간격이 일정하다는 성질로 열 찾기. 반환 {자간, 열} (오른쪽 열부터)
 * ① 잉크로 대략 잡기 ② 쪽번호 걸러내기 ③ 쪼개진 열 합치기 ④ 빠진 열 끼우기 ⑤ 판심 떼기
 * 판심뗌=false 는 읽을 때(한 단)만 — `쪽기하` 가 `가장자리후보` 를 붙임
 * ⚠ 문턱을 두 번 시험하는 것이 핵심 (흐린 쪽에서는 첫 문턱이 너무 높음)
 */
let PITCH_OFF = 0.15, PITCH_ON = 0.12, PITCH_USE = true;   // scan.py · page.py 와 같은 값
let PITCH_MORE = 1.5;   // 간격이 가까워도 다른 문턱이 열을 이 배 넘게 더 찾으면 바꿈
let PITCH_SCAN = [0.2, 0.3, 0.4, 0.5], PITCH_THIN = 0.25;   // scan.PITCH_SCAN · PITCH_THIN — 그래도 벗어나면 가는 덩이 빼고 · 더 높은 문턱
let PITCH_FILL = 1.6;   // scan.PITCH_FILL — 빠진 열 채울 칸수를 표준 간격으로 다시 셈(잰 간격 ≤ 표준 × 이것일 때만). 0 = 끔
let PITCH_NEAR = 0.0;   // scan.PITCH_NEAR — 조각 문턱: 고른 간격이 PITCH_ON 넘게 벗어나면 열 수 ±1 이고 간격이 표준의 이 몫 안인 다른 문턱으로. 0 = 끔

/** `scan._열수` — ③④ 를 거친 뒤의 열 수(후보 견주기용) */
function 열수(runs, pitch) {
  const merged = [runs[0].slice()];
  for (let i = 1; i < runs.length; i++) {
    const r = runs[i], last = merged[merged.length - 1];
    if ((r[0] + r[1]) / 2 - (last[0] + last[1]) / 2 < pitch * 0.6) last[1] = r[1];
    else merged.push(r.slice());
  }
  const cen = merged.map(function (r) { return (r[0] + r[1]) / 2; });
  if (cen.length > 2) {
    const d = [];
    for (let i = 1; i < cen.length; i++) d.push(cen[i] - cen[i - 1]);
    pitch = 중앙값(d);
  }
  let n = 1;
  for (let i = 1; i < cen.length; i++) n += Math.max(1, 반올림((cen[i] - cen[i - 1]) / pitch));
  return n;
}
let INK_EDGE = 0.0, EDGE_ZONE = 0.03, STRIP_FILL = 0.6;   // scan.INK_EDGE · EDGE_ZONE · STRIP_FILL — 스캔 끝 제본 그림자 띠(자르는 경로만). 기본 끔(`끝띠=true` 로만)

/** `scan._끝띠지우기` — 양 끝 `몫` 에 걸친 진한 띠(높이의 STRIP_FILL 넘게 잉크)와 그 바깥을 0 으로 */
function 끝띠지우기(ink, 높이, W, 몫) {
  const e = 자름(W * 몫);
  if (e <= 0) return ink;
  const 진 = function (x) { return ink[x] > 높이 * STRIP_FILL; };
  const out = Float64Array.from(ink);
  let 왼 = -1;
  for (let x = 0; x < e; x++) if (진(x)) 왼 = x;
  if (왼 >= 0) {
    let b = 왼;
    while (b < W && 진(b)) b++;
    for (let x = 0; x < b; x++) out[x] = 0;
  }
  let 오 = -1;
  for (let x = W - e; x < W; x++) if (진(x)) { 오 = x; break; }
  if (오 >= 0) {
    let a = 오;
    while (a >= 0 && 진(a)) a--;
    for (let x = a + 1; x < W; x++) out[x] = 0;
  }
  return out;
}

function 열찾기(g, 판심뗌, 표준자간, 끝띠) {
  if (판심뗌 === undefined) 판심뗌 = true;
  const H = g.높이, W = g.너비, v = g.값;
  const y0 = 자름(H * 0.12), y1 = 자름(H * 0.88);
  let ink = new Float64Array(W);
  for (let y = y0; y < y1; y++) {
    const o = y * W;
    for (let x = 0; x < W; x++) if (v[o + x] < INK) ink[x]++;
  }
  // 스캔 끝의 제본 그림자 띠 — 자르는 경로(판심뗌)만. 읽는 경로는 `가장자리다듬기` 가 가림
  const 몫 = 끝띠 === undefined || 끝띠 === null ? INK_EDGE : (끝띠 ? EDGE_ZONE : 0.0);
  if (몫 && 판심뗌) ink = 끝띠지우기(ink, y1 - y0, W, 몫);
  let mx = 0;
  for (let x = 0; x < W; x++) if (ink[x] > mx) mx = ink[x];
  if (!(mx > 0)) return { 자간: null, 열: [] };

  let 골랐 = null;
  const 잡은 = [];
  const 문턱들 = [mx * 0.12, 백분위(ink, 90) * 0.25];
  for (let t = 0; t < 문턱들.length; t++) {
    const got = 덩어리잡기(ink, W, 문턱들[t]);
    잡은.push(got);
    if (got === null) continue;
    if (골랐 === null) 골랐 = got;          // 둘 다 통과 못 하면 첫 번째
    const wm = 중앙값(got[0].map(function (r) { return r[1] - r[0]; }));
    if (wm > got[1] * 0.18) { 골랐 = got; break; }
  }
  if (골랐 === null) return { 자간: null, 열: [] };
  // 읽을 때만 — 자간이 표준에서 PITCH_OFF 넘게 벗어나거나 다른 문턱이 열을 PITCH_MORE 배 넘게 더 찾으면,
  // PITCH_ON 안인 다른 문턱으로
  if (표준자간) {
    const 멀다 = Math.abs(골랐[1] - 표준자간) > 표준자간 * PITCH_OFF, n0 = 골랐[0].length;
    if (멀다 || PITCH_MORE) {
      if (잡은.length < 2) 잡은.push(덩어리잡기(ink, W, 문턱들[1]));   // 첫 문턱에서 끝났으면 둘째도
      for (let t = 0; t < 잡은.length; t++) {
        const got = 잡은[t];
        if (got !== null && got !== 골랐 && Math.abs(got[1] - 표준자간) <= 표준자간 * PITCH_ON
            && (멀다 || got[0].length >= n0 * PITCH_MORE)) {
          골랐 = got; break;
        }
      }
    }
    if (PITCH_NEAR && Math.abs(골랐[1] - 표준자간) > 표준자간 * PITCH_ON) {   // 조각 문턱
      const n1 = 열수(골랐[0], 골랐[1]);
      for (let t = 0; t < 잡은.length; t++) {
        const got = 잡은[t];
        if (got !== null && got !== 골랐 && Math.abs(got[1] - 표준자간) <= 표준자간 * PITCH_NEAR
            && Math.abs(열수(got[0], got[1]) - n1) <= 1) { 골랐 = got; break; }
      }
    }
    if (PITCH_SCAN.length && Math.abs(골랐[1] - 표준자간) > 표준자간 * PITCH_OFF) {
      const 얇 = 표준자간 * PITCH_THIN;
      const 문턱2 = 문턱들.concat(PITCH_SCAN.map(function (f) { return mx * f; }));
      const 시험 = [];
      for (let t = 0; t < 2; t++) 시험.push([문턱2[t], 얇]);
      for (let t = 2; t < 문턱2.length; t++) 시험.push([문턱2[t], 0]);
      for (let t = 2; t < 문턱2.length; t++) 시험.push([문턱2[t], 얇]);
      const 넓다 = 골랐[1] > 표준자간, n0 = 열수(골랐[0], 골랐[1]);
      for (let t = 0; t < 시험.length; t++) {
        const got = 덩어리잡기(ink, W, 시험[t][0], 시험[t][1]);
        if (got !== null && Math.abs(got[1] - 표준자간) <= 표준자간 * PITCH_ON &&
            !(넓다 && 열수(got[0], got[1]) < n0)) { 골랐 = got; break; }
      }
    }
  }
  const runs = 골랐[0];
  let pitch = 골랐[1];

  const merged = [runs[0].slice()];                     // ③ 쪼개진 열 합치기
  for (let i = 1; i < runs.length; i++) {
    const r = runs[i], last = merged[merged.length - 1];
    if ((r[0] + r[1]) / 2 - (last[0] + last[1]) / 2 < pitch * 0.6) last[1] = r[1];
    else merged.push(r.slice());
  }
  const cen = merged.map(function (r) { return (r[0] + r[1]) / 2; });
  if (cen.length > 2) {
    const d = [];
    for (let i = 1; i < cen.length; i++) d.push(cen[i] - cen[i - 1]);
    pitch = 중앙값(d);
  }

  const 원자간 = pitch;
  pitch = 빠진열자간(cen, pitch, 표준자간);
  const wmed2 = 중앙값(merged.map(function (r) { return r[1] - r[0]; }));
  const boxes = [merged[0].slice()];                    // ④ 빠진 열 채우기
  for (let i = 1; i < merged.length; i++) {
    const r = merged[i], c = (r[0] + r[1]) / 2;
    const prev = boxes[boxes.length - 1], pc = (prev[0] + prev[1]) / 2;
    let k = Math.max(1, 반올림((c - pc) / pitch));
    if (표준자간 && PITCH_FILL && pitch <= 표준자간 * PITCH_FILL && k >= 2 &&
        Math.abs((c - pc) / k - 표준자간) > 표준자간 * PITCH_ON) {   // 간격이 말려 작게 잰 쪽 — 표준 간격으로 센 칸수
      const k2 = Math.max(1, 반올림((c - pc) / 표준자간));
      if (Math.abs((c - pc) / k2 - 표준자간) <= 표준자간 * PITCH_ON) k = k2;
    }
    for (let t = 1; t < k; t++) {
      const mid = pc + (c - pc) * t / k;
      boxes.push([자름(mid - wmed2 / 2), 자름(mid + wmed2 / 2)]);
    }
    boxes.push(r.slice());
  }
  let out = boxes.map(function (bb) {          // 지나치게 넓어진 열은 가운데만
    let a = bb[0], b = bb[1];
    if (b - a > pitch * 0.8) {
      const c = (a + b) / 2;
      a = 자름(c - wmed2 / 2); b = 자름(c + wmed2 / 2);
    }
    return [Math.max(0, a), Math.min(W, b)];
  });
  let 복구 = null;
  if (pitch !== 원자간) {
    복구 = 빠진열다듬기(g, out, merged, pitch);
    out = 복구.열;
  }
  if (판심뗌) out = 판심떼기(out);                          // ⑤ 판심 걸러내기
  out.reverse();
  return { 자간: pitch, 열: out, 본문범위: 복구 && 복구.범위, 짧은열: 복구 ? 복구.짧은열 : [] };
}

/** 표준 간격의 정수 배로 모이는 열 사이 거리에서 빠진 열을 감안한다. */
function 빠진열자간(cen, pitch, standard) {
  if (!standard || cen.length < 4 || Math.abs(pitch - standard) <= standard * 0.15) return pitch;
  const good = []; let multiple = false;
  for (let i = 1; i < cen.length; i++) {
    const gap = cen[i] - cen[i - 1], k = Math.max(1, 반올림(gap / standard)), v = gap / k;
    if (Math.abs(v - standard) <= standard * 0.12) { good.push(v); if (k >= 2) multiple = true; }
  }
  if (good.length < 3 || good.length / (cen.length - 1) < 0.8 || !multiple) return pitch;
  return 중앙값(good);
}

/** 끼워 넣은 열의 잉크 중심을 긴 본문 열의 높이 안에서 다시 찾는다. */
function 빠진열다듬기(g, cols, merged, pitch) {
  const TB = 광곽(g, merged, true), bounds = [];
  merged.forEach(function (c) {
    const p = 열잉크(g, c[0], c[1]); let a = -1, b = -1;
    for (let y = TB[0]; y < TB[1]; y++) if (p[y] > (c[1] - c[0]) * GLYPH) { if (a < 0) a = y; b = y; }
    if (a >= 0 && b - a > pitch * 3) bounds.push([a, b + 1]);
  });
  if (bounds.length < 3) return { 열: cols, 범위: null, 짧은열: [] };
  const top = Math.max(TB[0], 자름(중앙값(bounds.map(function (b) { return b[0]; })) - pitch * 0.75));
  const bottom = Math.min(TB[1], Math.max.apply(null, bounds.map(function (b) { return b[1]; })));
  const ink = new Float64Array(g.너비);
  for (let y = top; y < bottom; y++) for (let x = 0; x < g.너비; x++) if (g.값[y * g.너비 + x] < INK) ink[x]++;
  const recovered = [];
  const out = cols.map(function (c) {
    if (merged.some(function (m) { return m[0] === c[0] && m[1] === c[1]; })) return c;
    const center = (c[0] + c[1]) / 2, lo = Math.max(0, 자름(center - pitch * 0.4)), hi = Math.min(g.너비, 자름(center + pitch * 0.4));
    let peak = 0;
    for (let x = lo; x < hi; x++) peak = Math.max(peak, ink[x]);
    if (peak < pitch * 0.15) return c;
    let runs = [];
    for (let x = lo; x < hi; x++) if (ink[x] > peak * 0.12) {
      const last = runs[runs.length - 1];
      if (last && x - last[1] <= pitch * 0.08) last[1] = x;
      else runs.push([x, x]);
    }
    runs = runs.filter(function (r) { return r[1] - r[0] >= pitch * 0.2; });
    if (!runs.length) return c;
    let r = runs[0];
    runs.forEach(function (v) { if (Math.abs((v[0] + v[1]) / 2 - center) < Math.abs((r[0] + r[1]) / 2 - center)) r = v; });
    const result = [r[0], r[1] + 1]; recovered.push(result);
    return result;
  });
  return { 열: out, 범위: [top, bottom], 짧은열: recovered };
}

/**
 * `scan._가장자리후보` — 읽을 때 양 끝에 후보 열 붙이기. 버릴지는 `가장자리다듬기` 가 확신도로.
 * 한쪽에 둘 — 둘째 열에서 자간 하나 바깥(제자리), 가장자리 열에서 한 칸 더 바깥
 * ⚠ 붙이는 차례와 안정 정렬을 파이썬과 똑같이
 */
function 가장자리후보(cols, pitch, W) {
  const w = 자름(중앙값(cols.map(function (c) { return c[1] - c[0]; })));
  const 가 = function (c) { return (c[0] + c[1]) / 2; };
  const 상자 = function (x) {
    const a = 자름(x - w / 2), b = 자름(x + w / 2);
    // ⚠ 이미 있는 열과 똑같은 후보는 안 붙임 — 점수가 거의 같아 남길 쪽이 파이썬과 뒤집힘
    const 있던 = cols.some(function (c) { return c[0] === a && c[1] === b; });
    return (a >= 0 && b <= W && !있던) ? [a, b] : null;
  };
  const 오른 = [상자(가(cols[0]) + pitch)];
  const 왼 = [상자(가(cols[cols.length - 1]) - pitch)];
  if (cols.length > 2) {
    오른.push(상자(가(cols[1]) + pitch));                // 제자리
    왼.unshift(상자(가(cols[cols.length - 2]) - pitch));
  }
  const 있음 = function (x) { return x !== null; };
  const out = 오른.filter(있음).concat(cols, 왼.filter(있음));
  out.sort(function (p, q) { return (q[0] + q[1]) - (p[0] + p[1]); });
  return out;
}

/** `scan._frame` — 이 열에서 광곽 가로줄의 위·아래. **자르기 경로**용. */
function 광곽한열(g, x0, x1, 한쪽) {
  const H = g.높이, p = 열잉크(g, x0, x1), need = (x1 - x0) * 0.90;
  let top = -1, bot = -1;
  for (let y = 0; y < H; y++) {
    if (p[y] < need) continue;
    if (y < H * 0.25 && top < 0) top = y;
    if (y > H * 0.75) bot = y;
  }
  if (한쪽) return [top < 0 ? null : top + 6, bot < 0 ? null : bot - 6];   // 위 · 아래 따로(`광곽` 의 한쪽 찾기)
  return (top < 0 || bot < 0) ? null : [top + 6, bot - 6];
}

/**
 * `scan._frame_read` — 광곽 안쪽 위·아래를 열들의 합의로 찾기 (여러 열을 가로지르는 것은 광곽뿐)
 * ⚠ 읽을 때만 — 자를 때 쓰면 학습이 망가짐
 */
let FRAME_READ_SPAN = null;   // scan.FRAME_READ_SPAN — 설정 `광곽무리폭`(없으면 끔)
function 광곽합의(g, cols, fill, agree) {
  if (fill === undefined) fill = 0.90;
  if (agree === undefined) agree = 0.30;
  const H = g.높이, 표 = new Float64Array(H);
  for (let i = 0; i < cols.length; i++) {
    const x0 = cols[i][0], x1 = cols[i][1];
    const p = 열잉크(g, x0, x1), need = (x1 - x0) * fill;
    for (let y = 0; y < H; y++) if (p[y] >= need) 표[y]++;
  }
  const 줄 = [];
  for (let y = 0; y < H; y++) {
    if (표[y] / cols.length < agree) continue;
    const last = 줄[줄.length - 1];
    if (last && y - last[1] <= 3) last[1] = y; else 줄.push([y, y]);
  }
  const 쓸 = 줄.filter(function (r) {          // 스캔 가장자리의 검은 띠 제외
    return r[0] > H * 0.01 && r[1] < H * 0.99;
  });
  let 위 = 쓸.filter(function (r) { return r[1] < H * 0.30; });
  let 아래 = 쓸.filter(function (r) { return r[0] > H * 0.70; });
  if (!위.length || !아래.length) return null;
  if (FRAME_READ_SPAN) {                       // 글자 무리 폭을 넘게 찬 줄만(글자 가로획 거름) — 없으면 옛 줄
    let a = Infinity, b = -Infinity;
    for (let i = 0; i < cols.length; i++) { a = Math.min(a, cols[i][0]); b = Math.max(b, cols[i][1]); }
    const p = 열잉크(g, a, b);
    const 찬 = function (r) {
      let m = 0;
      for (let y = r[0]; y <= r[1]; y++) m = Math.max(m, p[y] / (b - a));
      return m >= FRAME_READ_SPAN;
    };
    위 = 위.filter(찬).length ? 위.filter(찬) : 위;
    아래 = 아래.filter(찬).length ? 아래.filter(찬) : 아래;
  }
  const T = 위[위.length - 1][1] + 4;          // 가장 안쪽 줄의 안쪽
  const B = 아래[0][0] - 4;
  return (B - T > H * 0.4) ? [T, B] : null;
}

/** `scan._고랑찬몫` — 열 c 의 양옆 고랑에서 y0..y1 줄 중 가장 많이 찬 줄의 잉크 몫(둘 중 큰 쪽) */
function 고랑찬몫(g, 순, c, y0, y1) {
  let j = -1, 몫 = 0;
  for (let k = 0; k < 순.length; k++) if (순[k][0] === c[0] && 순[k][1] === c[1]) { j = k; break; }
  const v = g.값, W = g.너비, ya = Math.max(0, y0), yb = Math.min(g.높이, y1);
  for (const k of [j - 1, j + 1]) {
    if (k < 0 || k >= 순.length) continue;
    const x0 = k < j ? 순[k][1] : c[1], x1 = k < j ? c[0] : 순[k][0];
    if (x1 - x0 < 3 || y1 <= ya) continue;
    for (let y = ya; y < yb; y++) {
      let s = 0; const o = y * W;
      for (let x = x0; x < x1; x++) if (v[o + x] < INK) s++;
      if (s / (x1 - x0) > 몫) 몫 = s / (x1 - x0);
    }
  }
  return 몫;
}

/**
 * `scan.page_frame` — 광곽 안쪽 위·아래. ⚠ 읽기와 자르기가 일부러 다름
 *   읽기 → `광곽합의`(안쪽까지 바짝), 자르기 → 옛 방식(넉넉하게)
 */
function 광곽(g, cols, 읽기) {
  if (읽기) {
    const got = 광곽합의(g, cols);
    if (got) return got;
  }
  const H = g.높이;
  const got = [], frames = [];
  for (let i = 0; i < cols.length; i++) {
    const f = 광곽한열(g, cols[i][0], cols[i][1]);
    frames.push(f);
    if (f) got.push(f);
  }
  let T, B, T기본 = false, B기본 = false;
  if (got.length < Math.max(2, Math.floor(cols.length / 3))) {
    T = 자름(H * 0.06); B = 자름(H * 0.95);
    T기본 = B기본 = true;
  } else {
    T = 자름(중앙값(got.map(function (f) { return f[0]; })));
    B = 자름(중앙값(got.map(function (f) { return f[1]; })));
    const 문턱 = 읽기 ? FRAME_GUTTER : FRAME_GUTTER_CUT;
    if (문턱) {                             // 옆 고랑까지 찬 줄만 광곽 — 굵은 글자 획 거르기
      const 순 = cols.slice().sort(function (p, q) { return p[0] - q[0] || p[1] - q[1]; });
      const 위 = [], 아래 = [];
      for (let i = 0; i < cols.length; i++) {
        const f = frames[i];
        if (!f) continue;
        if (고랑찬몫(g, 순, cols[i], f[0] - 10, f[0] - 2) >= 문턱) 위.push(f[0]);
        if (고랑찬몫(g, 순, cols[i], f[1] + 2, f[1] + 10) >= 문턱) 아래.push(f[1]);
      }
      T = 위.length >= 2 ? 자름(중앙값(위)) : 자름(H * 0.06);
      B = 아래.length >= 2 ? 자름(중앙값(아래)) : 자름(H * 0.95);
      T기본 = 위.length < 2; B기본 = 아래.length < 2;
    }
  }
  if (읽기 && FRAME_ONESIDE && FRAME_GUTTER && T기본 && B기본) {   // 광곽 없는 근대 책 — 쪽 머리 가로줄 · 쪽 번호 줄표만
    const 순 = cols.slice().sort(function (p, q) { return p[0] - q[0] || p[1] - q[1]; });
    const 위 = [], 아래 = [];
    for (let i = 0; i < cols.length; i++) {
      const f = 광곽한열(g, cols[i][0], cols[i][1], true);
      if (f[0] !== null && 고랑찬몫(g, 순, cols[i], f[0] - 10, f[0] - 2) >= FRAME_GUTTER) 위.push(f[0]);
      if (f[1] !== null && 고랑찬몫(g, 순, cols[i], f[1] + 2, f[1] + 10) >= FRAME_GUTTER) 아래.push(f[1]);
    }
    if (위.length >= 2) T = 자름(중앙값(위));
    if (아래.length >= 2) B = 자름(중앙값(아래));
  }
  if (읽기 && FRAME_GUTTER_LINE) {        // 쌍줄 광곽의 가는 안쪽 줄 — 옆 고랑까지 건너는 줄
    const ga = 고랑줄(g, cols, FRAME_GUTTER_LINE);
    if (ga[0] !== null && T < ga[0] && ga[0] < T + H * 0.1) T = ga[0];
    if (ga[1] !== null && B - H * 0.1 < ga[1] && ga[1] < B) B = ga[1];
  }
  if (읽기 && B기본) { // 기본 아래끝을 여러 본문 열이 가로지르면 마지막 글자를 함께 읽는다.
    const W = g.너비;
    const w = Math.max(1, 자름(중앙값(cols.map(c => c[1] - c[0]))));
    let near = 0;
    for (const c of cols) {
      const p = new Float64Array(H);
      for (let y = Math.max(T, B - w); y < Math.min(H, B + w); y++) {
        for (let x = c[0]; x < c[1]; x++) if (g.값[y * W + x] < INK) p[y]++;
      }
      let above = 0, below = 0;
      const 줄몫 = BOTTOM_OPEN_LINE === null ? GLYPH : BOTTOM_OPEN_LINE;
      for (let y = Math.max(T, B - w); y < B; y++) if (p[y] > (c[1] - c[0]) * 줄몫) above++;
      for (let y = B; y < Math.min(H, B + w); y++) if (p[y] > (c[1] - c[0]) * 줄몫) below++;
      if (above >= w * 0.15 && below >= w * 0.15) near++;
    }
    if (near >= Math.max(3, cols.length * 0.3)) B = BOTTOM_STOP ? 아래멈춤(g, cols, B) : H;
  }
  if (읽기 && T기본 && TOP_OPEN_GAP && T === 자름(H * 0.06)) T = 위풀기(g, cols, T, B);
  if (B - T < H * 0.4) { T = 자름(H * 0.06); B = 자름(H * 0.95); }
  return [T, B];
}

let FRAME_GUTTER_LINE = 0.6;   // scan.FRAME_GUTTER_LINE — 0 = 끔
// scan.BOTTOM_OPEN_LINE · BOTTOM_STOP · BOTTOM_STOP_REACH — 설정 `아래끝풀기`. 없으면 옛 셈(GLYPH · 그림 끝까지)
let BOTTOM_OPEN_LINE = null, BOTTOM_STOP = 0, BOTTOM_STOP_REACH = 12;

/** `scan._아래멈춤` — B 밑에서 처음으로 열의 30% 넘게 고랑까지 가로지르는 줄(광곽) 바로 위, 없으면 그림 끝 */
function 아래멈춤(g, cols, B) {
  const H = g.높이, W = g.너비, 값 = g.값, n = H - B, r = BOTTOM_STOP_REACH;
  const 순 = cols.slice().sort(function (p, q) { return p[0] - q[0] || p[1] - q[1]; });
  const 찬 = function (y, a, b) {
    let m = 0; const o = (B + y) * W;
    for (let x = a; x < b; x++) if (값[o + x] < INK) m++;
    return m / (b - a) >= BOTTOM_STOP;
  };
  const 표 = new Float64Array(n);
  for (let k = 0; k < 순.length; k++) {
    const x0 = 순[k][0], x1 = 순[k][1];
    if (x1 - x0 < 3) continue;
    const 고랑 = [];
    for (const j of [k - 1, k + 1]) {
      if (j < 0 || j >= 순.length) continue;
      const a = j < k ? 순[j][1] : x1, b = j < k ? x0 : 순[j][0];
      if (b - a >= 3) 고랑.push([a, b]);
    }
    const 줄 = new Uint8Array(n);
    for (let y = 0; y < n; y++) {
      let 고 = false;
      for (const ab of 고랑) if (찬(y, ab[0], ab[1])) { 고 = true; break; }
      if (고 && 찬(y, x0, x1)) 줄[y] = 1;
    }
    const 누 = new Int32Array(n + 1);
    for (let y = 0; y < n; y++) 누[y + 1] = 누[y] + 줄[y];
    for (let y = 0; y < n; y++) {
      if (!r) { 표[y] += 줄[y]; continue; }
      if (누[Math.min(y + r + 1, n)] - 누[Math.max(y - r, 0)] > 0) 표[y] += 1;
    }
  }
  const need = Math.max(2, 순.length * 0.3);
  for (let y = 0; y < n; y++) if (표[y] >= need) return B + y - 2;
  return H;
}

let TOP_OPEN_GAP = 0;   // scan.TOP_OPEN_GAP — 설정 `위끝풀기`(없으면 끔)

/** `scan._위풀기` — 기본 위끝 T 를 가로지르는 열마다 빈 틈 앞 마지막 글자 줄까지 올라가, 열의 30% 넘으면 그 중앙값 − 2 */
function 위풀기(g, cols, T, B) {
  const W = g.너비, 값 = g.값;
  const w = Math.max(1, 자름(중앙값(cols.map(function (c) { return c[1] - c[0]; }))));
  const 틈 = Math.max(3, 자름(w * TOP_OPEN_GAP));
  const 꼭대기 = [];
  for (const c of cols) {
    const a = c[0], b = c[1];
    const 줄 = function (y) {
      let m = 0; const o = y * W;
      for (let x = a; x < b; x++) if (값[o + x] < INK) m++;
      return m > (b - a) * SPAN_LOW;
    };
    let 위 = 0, 아래 = 0;
    for (let y = Math.max(0, T - w); y < T; y++) if (줄(y)) 위++;
    for (let y = T; y < Math.min(B, T + w); y++) if (줄(y)) 아래++;
    if (위 < w * 0.15 || 아래 < w * 0.15) continue;
    let y = T - 1, 빈 = 0, top = T;
    while (y >= 0 && 빈 <= 틈) {
      if (줄(y)) { top = y; 빈 = 0; } else 빈++;
      y--;
    }
    if (y >= 0 || 빈 > 틈) 꼭대기.push(top);
  }
  if (꼭대기.length >= Math.max(3, cols.length * 0.3)) return Math.max(0, 자름(중앙값(꼭대기)) - 2);
  return T;
}

/** `scan._고랑줄` — 열 폭 · 옆 고랑을 함께 채운 가로줄이 열의 30% 넘게 같은 높이 — [위 안쪽, 아래 안쪽](없으면 null) */
function 고랑줄(g, cols, fill, agree) {
  if (agree === undefined) agree = 0.3;
  const H = g.높이, W = g.너비, 값 = g.값;
  const 순 = cols.slice().sort(function (p, q) { return p[0] - q[0] || p[1] - q[1]; });
  if (순.length < 3) return [null, null];
  const 표 = new Float64Array(H);
  const 찬 = function (y, a, b) {
    let n = 0; const o = y * W;
    for (let x = a; x < b; x++) if (값[o + x] < INK) n++;
    return n / (b - a) >= fill;
  };
  for (let k = 0; k < 순.length; k++) {
    const x0 = 순[k][0], x1 = 순[k][1];
    if (x1 - x0 < 3) continue;
    const 고랑 = [];
    for (const j of [k - 1, k + 1]) {
      if (j < 0 || j >= 순.length) continue;
      const a = j < k ? 순[j][1] : x1, b = j < k ? x0 : 순[j][0];
      if (b - a >= 3) 고랑.push([a, b]);
    }
    for (let y = 0; y < H; y++) {
      if (!찬(y, x0, x1)) continue;
      let 고 = false;
      for (const ab of 고랑) if (찬(y, ab[0], ab[1])) { 고 = true; break; }
      if (고) 표[y] += 1;
    }
  }
  const 줄 = [];
  for (let y = 0; y < H; y++) {
    if (표[y] / 순.length < agree) continue;
    const last = 줄[줄.length - 1];
    if (last && y - last[1] <= 3) last[1] = y; else 줄.push([y, y]);
  }
  const 쓸 = 줄.filter(function (r) { return r[0] > H * 0.01 && r[1] < H * 0.99; });
  const 위 = 쓸.filter(function (r) { return r[1] < H * 0.30; });
  const 아래 = 쓸.filter(function (r) { return r[0] > H * 0.70; });
  return [위.length ? 위[위.length - 1][1] + 4 : null, 아래.length ? 아래[0][0] - 4 : null];
}

/**
 * `scan._열광곽` — 열마다 광곽 안쪽 위·아래(쪽 값보다 안쪽으로만). 읽을 때 · `광곽합의` 가 찾았을 때만.
 * 열 + 쪽 가운데 쪽 고랑 띠가 찬 줄 = 광곽(글자 획은 고랑을 안 건넘). 못 찾은 열은 x 로 양옆을 곧게 이음
 */
function 열광곽(g, cols, T, B, xpitch, pitch) {
  const W = g.너비, H = g.높이;
  const R = Math.max(6, Math.trunc(FRAME_LOCAL_REACH * pitch));
  let 합 = 0;
  for (let i = 0; i < cols.length; i++) 합 += (cols[i][0] + cols[i][1]) / 2;
  const 쪽가운데 = 합 / cols.length;
  const 위 = [], 아래 = [], xs = [];
  for (let i = 0; i < cols.length; i++) {
    const x0 = cols[i][0], x1 = cols[i][1];
    const 고랑 = Math.max(0, Math.trunc(xpitch - (x1 - x0)));
    let a, b;
    if ((x0 + x1) / 2 < 쪽가운데) { a = x0; b = Math.min(W, x1 + 고랑); }
    else { a = Math.max(0, x0 - 고랑); b = x1; }
    const 띠 = 열잉크(g, a, b), 열 = 열잉크(g, x0, x1);
    const 찬 = function (y) { return 띠[y] >= (b - a) * FRAME_LOCAL_FILL; };
    const 획 = function (y) { return 열[y] > (x1 - x0) * GLYPH; };
    let y0 = Math.max(0, T - 4 - R), y = -1;
    for (let k = y0; k < Math.min(H, T - 4 + R); k++) if (찬(k)) y = k;       // 가장 안쪽(아래) 찬 줄
    if (y >= 0) {
      let e = y;
      while (e + 1 < H && e + 1 - y <= FRAME_LOCAL_EDGE && 획(e + 1)) e++;
      위.push(Math.max(y + 4, e + 2));
    } else 위.push(null);
    y0 = Math.max(0, B + 4 - R); y = -1;
    for (let k = y0; k < Math.min(H, B + 4 + R); k++) if (찬(k)) { y = k; break; }   // 가장 안쪽(위) 찬 줄
    if (y >= 0) {
      let e = y;
      while (e - 1 >= 0 && y - (e - 1) <= FRAME_LOCAL_EDGE && 획(e - 1)) e--;
      아래.push(Math.min(y - 4, e - 2));
    } else 아래.push(null);
    xs.push((x0 + x1) / 2);
  }
  function 잇기(v, 쪽값, 안쪽) {
    const 있 = [];
    for (let i = 0; i < v.length; i++) if (v[i] !== null) 있.push(i);
    if (!있.length) return v.map(function () { return 쪽값; });
    return v.map(function (t, i) {
      if (t === null) {
        let l = null, r = null;               // 파이썬 max/min(key) 처럼 같은 x 면 먼저 나온 것
        for (let k = 0; k < 있.length; k++) {
          const j = 있[k];
          if (xs[j] <= xs[i] && (l === null || xs[j] > xs[l])) l = j;
          if (xs[j] >= xs[i] && (r === null || xs[j] < xs[r])) r = j;
        }
        if (l === null || r === null || xs[r] === xs[l]) t = v[r === null ? l : r];
        else t = Math.floor(v[l] + (v[r] - v[l]) * (xs[i] - xs[l]) / (xs[r] - xs[l]));
      }
      return 안쪽(쪽값, t);
    });
  }
  return [잇기(위, T, Math.max), 잇기(아래, B, Math.min)];
}

/**
 * `scan._휜광곽` — 쪽 광곽(`광곽합의`)을 못 찾은 쪽에서 열마다 휜 위 광곽 가로줄 아래(쪽 T 보다 안쪽으로만). 읽을 때만.
 * 열 띠 + 양옆 고랑(있는 것 모두)을 옅은 잉크로 함께 덮는 줄을 아래부터 — 띠 높이 h 안이면 기울어도 찬 것으로. 못 찾으면 null
 */
function 휜광곽(g, cols, T, pitch) {
  const H = g.높이, W = g.너비, v값 = g.값;
  const h = Math.max(3, Math.trunc(FRAME_CURVE_BAND * pitch));
  const lo = Math.max(0, Math.trunc(T - FRAME_CURVE_REACH * pitch)), hi = Math.min(H - h, Math.trunc(T + FRAME_CURVE_REACH * pitch));
  if (hi <= lo || cols.length < 3) return null;
  const s0 = Math.max(0, lo - h), s1 = Math.min(H, hi + 2 * h);
  // 잉크 문턱 = min(FRAME_CURVE, 찾는 띠 lo..hi 밝기 중앙값 × FRAME_CURVE_BG) — numpy.median 처럼(짝수면 가운데 둘의 평균)
  const 칸 = new Float64Array(256);
  for (let i = lo * W; i < hi * W; i++) 칸[v값[i]]++;
  const n = (hi - lo) * W;
  function k번째(k) { let c = 0; for (let b = 0; b < 256; b++) { c += 칸[b]; if (c > k) return b; } return 255; }
  const 가운데 = n % 2 ? k번째((n - 1) / 2) : (k번째(n / 2 - 1) + k번째(n / 2)) / 2;
  const 문턱 = Math.min(FRAME_CURVE, 가운데 * FRAME_CURVE_BG);
  const n띠 = s1 - s0 - h + 1;                       // 띠[y - s0] = 줄 y..y+h-1 에 잉크가 있나 (y = s0 .. s1-h)
  const 띠 = new Uint8Array(Math.max(0, n띠) * W);
  for (let x = 0; x < W; x++) {
    let 잉크 = 0;
    for (let k = 0; k < h - 1; k++) if (v값[(s0 + k) * W + x] < 문턱) 잉크++;
    for (let r = 0; r < n띠; r++) {
      if (v값[(s0 + r + h - 1) * W + x] < 문턱) 잉크++;
      if (잉크 > 0) 띠[r * W + x] = 1;
      if (v값[(s0 + r) * W + x] < 문턱) 잉크--;
    }
  }
  const 덮개 = function (y, a, b) { let s = 0; const o = (y - s0) * W; for (let x = a; x < b; x++) s += 띠[o + x]; return s / (b - a); };
  const 순 = cols.slice().sort(function (p, q) { return p[0] - q[0] || p[1] - q[1]; });
  const f열 = FRAME_CURVE_FILL[0], f고랑 = FRAME_CURVE_FILL[1];
  const v = cols.map(function (c) {
    const x0 = c[0], x1 = c[1];
    const k = 순.findIndex(function (q) { return q[0] === x0 && q[1] === x1; });
    const 고랑 = [];
    [k - 1, k + 1].forEach(function (j) {
      if (j < 0 || j >= 순.length) return;
      const a = j < k ? 순[j][1] : x1, b = j < k ? x0 : 순[j][0];
      if (b - a >= 3) 고랑.push([a, b]);
    });
    for (let y = hi - 1; y >= lo; y--) {               // 아래부터 — 쌍줄이면 안쪽 줄
      if (덮개(y, x0, x1) < f열) continue;
      const y0 = Math.max(s0, y - h), y1 = Math.min(y + h, s1 - h);
      if (고랑.length && 고랑.every(function (ab) {
        let 최대 = -1;
        for (let yy = y0; yy <= y1; yy++) 최대 = Math.max(최대, 덮개(yy, ab[0], ab[1]));
        return 최대 >= f고랑;
      })) return y;
    }
    return null;
  });
  const xs = cols.map(function (c) { return (c[0] + c[1]) / 2; });
  const 차례 = cols.map(function (_, i) { return i; }).sort(function (p, q) { return xs[p] - xs[q] || p - q; });
  const J = FRAME_CURVE_JUMP * pitch;
  const 남김 = v.slice();
  차례.forEach(function (i, n) {
    if (v[i] === null) return;
    const 이웃 = [];
    for (let m = n - 1; m >= 0; m--) if (v[차례[m]] !== null) { 이웃.push(v[차례[m]]); break; }
    for (let m = n + 1; m < 차례.length; m++) if (v[차례[m]] !== null) { 이웃.push(v[차례[m]]); break; }
    if (이웃.length && 이웃.every(function (u) { return Math.abs(v[i] - u) > J; })) 남김[i] = null;
  });
  const 있 = 차례.filter(function (i) { return 남김[i] !== null; });
  if (있.length < Math.max(3, cols.length * 0.3)) return null;
  return cols.map(function (_, i) {
    let t = 남김[i];
    if (t === null) {
      const 왼 = 있.filter(function (j) { return xs[j] < xs[i]; }), 오 = 있.filter(function (j) { return xs[j] > xs[i]; });
      if (!왼.length || !오.length) return T;
      const l = 왼[왼.length - 1], r = 오[0];
      t = Math.floor(남김[l] + (남김[r] - 남김[l]) * (xs[i] - xs[l]) / (xs[r] - xs[l]));
    }
    return Math.max(T, t + h);
  });
}

/** `scan.ink_profile` — 뒤 계산이 모두 이것을 돌려쓴다. */
function 잉크무늬(g, cols) {
  return cols.map(function (c) { return 열잉크(g, c[0], c[1]); });
}

/**
 * `scan._이어잡기` — 구간 끝의 가는 글자(GLYPH 를 못 넘는 `이` 등)를 이어 붙임. 읽을 때만.
 * ⚠ `int(a - REACH·pitch)` 는 파이썬 절삭 — Math.trunc
 */
function 이어잡기(p, a, b, w, T, B, pitch, 틈, 거리) {
  const GAP = 틈 === undefined ? SPAN_GAP : 틈, REACH = 거리 === undefined ? SPAN_REACH : 거리;
  let lim = Math.max(T, Math.trunc(a - REACH * pitch)), 끝 = a;
  for (let y = a - 1; y >= lim; y--) {
    if (p[y] > w * SPAN_LOW) 끝 = y;
    else if (끝 - y > GAP * pitch) break;
  }
  const a2 = 끝;
  lim = Math.min(B, Math.trunc(b + REACH * pitch)); 끝 = b;
  for (let y = b; y < lim; y++) {
    if (p[y] > w * SPAN_LOW) 끝 = y + 1;
    else if (y - 끝 > GAP * pitch) break;
  }
  return [a2, 끝];
}

/**
 * `scan.spans_between` — T~B 안에서 열마다 글자가 시작하고 끝나는 y.
 * 뒷면 비침·계선 때문에 열 폭의 GLYPH 이상이 잉크인 줄만 글자 줄로 봄
 */
let TAIL_NUMBER = null;   // scan.TAIL_NUMBER [최대, 최소, 몫] — 설정 `꼬리번호`(없으면 끔)

/** `scan.spans_between` 의 쪽 번호 꼬리 — 높이 [최소, 최대) 자간이고 그 높이(y0..y1)에 잉크가 있는 다른 열이 몫 이하 */
function 꼬리번호인가(prof, cols, i, y0, y1, pitch) {
  const h = y1 - y0;
  if (!(h >= pitch * TAIL_NUMBER[1] && h < pitch * TAIL_NUMBER[0])) return false;
  let n = 0;
  for (let j = 0; j < cols.length; j++) {
    if (j === i) continue;
    const need = (cols[j][1] - cols[j][0]) * GLYPH, q = prof[j];
    for (let y = y0; y <= y1; y++) if (q[y] > need) { n++; break; }
  }
  return n <= Math.max(1, cols.length * TAIL_NUMBER[2]);
}

let TAIL_LINE = null;   // scan.TAIL_LINE [높이, 빈 줄 수] — 설정 `꼬리선토막`(없으면 끔)

/** `scan._넓은띠` — 열마다 [가운데 ± 0.45 가로 자간 띠의 줄마다 잉크 수, 띠 폭] */
function 넓은띠(g, cols, xpitch) {
  const h = xpitch * 0.45, W = g.너비;
  return cols.map(function (c) {
    const x0 = Math.max(0, 자름((c[0] + c[1]) / 2 - h)), x1 = Math.min(W, 자름((c[0] + c[1]) / 2 + h));
    return [x1 > x0 ? 열잉크(g, x0, x1) : new Float64Array(g.높이), x1 - x0];
  });
}

let HEAD_DROP = null;   // scan.HEAD_DROP [위, 틈, 띠, 몫] — 설정 `머리떼기`(없으면 끔)
/** `scan._머리떼기` — 다른 열보다 훨씬 위에서 시작하고 빈 틈 뒤에 본문이 오는 열의 머리를 뗌(out 을 고침). */
function 머리떼기(prof, cols, out, pitch) {
  const 위 = HEAD_DROP[0], 틈 = HEAD_DROP[1], 띠 = HEAD_DROP[2], 몫 = HEAD_DROP[3];
  const 시작 = out.filter(function (s) { return s; }).map(function (s) { return s[0]; }).sort(function (a, b) { return a - b; });
  if (시작.length < 4) return;
  const m = 시작.length >> 1, med = 시작.length % 2 ? 시작[m] : (시작[m - 1] + 시작[m]) / 2;
  let n = 0;
  for (let i = 0; i < 시작.length; i++) if (Math.abs(시작[i] - med) <= 띠 * pitch) n++;
  if (n < 시작.length * 몫) return;
  const lim = 자름(med + 띠 * pitch);
  for (let i = 0; i < out.length; i++) {
    const s = out[i];
    if (!s || s[0] >= med - 위 * pitch) continue;
    const p = prof[i], low = (cols[i][1] - cols[i][0]) * SPAN_LOW;
    let y = Math.min(lim, s[1]) - 1, run = 0, 끝 = -1;
    while (y > s[0]) {                           // 본문 머리께에서 위로 — 처음 만나는 긴 빈 줄 덩이
      if (p[y] <= low) { run++; if (run >= 틈 * pitch) { 끝 = y + run; break; } }
      else run = 0;
      y--;
    }
    if (끝 < 0) continue;
    while (끝 < s[1] && p[끝] <= low) 끝++;
    if (끝 < s[1]) out[i] = [끝, s[1]];
  }
}

function 글자구간(prof, cols, T, B, pitch, 이어, 첫글자, 꼬리선, 연한, 넓은) {
  const Ts = Array.isArray(T) ? T : cols.map(function () { return T; });   // 열마다 목록이어도 됨(`열광곽`)
  const Bs = Array.isArray(B) ? B : cols.map(function () { return B; });
  const spans = cols.map(function (c, i) {
    const p = prof[i], need = (c[1] - c[0]) * GLYPH, t = Ts[i], bb = Bs[i];
    let a = -1, b = -1;
    const hit = [];
    for (let y = t; y < bb; y++) if (p[y] > need) { if (a < 0) a = y; b = y; if (꼬리선) hit.push(y); }
    // 본문과 멀리 떨어진 아래쪽의 얇고 넓은 가로줄만 뺀다.
    if (꼬리선 && hit.length > 1) {
      let k = -1;
      for (let j = 1; j < hit.length; j++) if (hit[j] - hit[j - 1] > pitch * 3) k = j;
      if (k > 0 && hit[k] > p.length * 0.8) {
        const h = hit[hit.length - 1] - hit[k];
        let 뗌 = false;
        if (h < pitch * 0.15) {
          let sum = 0;
          for (let j = k; j < hit.length; j++) sum += p[hit[j]];
          뗌 = sum / (hit.length - k) > (c[1] - c[0]) * 0.8;
        }
        if (!뗌 && TAIL_NUMBER) 뗌 = 꼬리번호인가(prof, cols, i, hit[k], hit[hit.length - 1], pitch);
        if (!뗌 && TAIL_LINE && 넓은 && h < pitch * TAIL_LINE[0]) {   // 끊긴 · 물결진 아래 광곽 토막 — 넓은 띠에서도 빈 틈 뒤
          const q = 넓은[i][0], w2 = 넓은[i][1];
          let n = 0;
          if (w2 >= 3) for (let y = hit[k - 1] + 1; y < hit[k]; y++) if (q[y] > w2 * SPAN_LOW) n++;
          뗌 = n <= TAIL_LINE[1];
        }
        if (뗌) b = hit[k - 1];
      }
    }
    if (a < 0) return null;
    return (이어 && SPAN_EXTEND) ? 이어잡기(p, a, b + 1, c[1] - c[0], t, bb, pitch) : [a, b + 1];
  });
  const real = spans.filter(function (s) { return s; });
  if (!real.length) return null;
  let Emax = -Infinity;
  for (let i = 0; i < real.length; i++) if (real[i][1] > Emax) Emax = real[i][1];
  const out = spans.map(function (s, i) {
    if (!s) return null;
    let a = s[0], b = s[1];
    if (a - Ts[i] < pitch * 0.5) a = Ts[i];                 // 첫 글자가 흐려도 위에서 시작
    if (Emax - b < pitch * 0.6) b = Math.min(Emax, Bs[i]);  // 끝도 마찬가지 (열 광곽 너머로는 안 감)
    return [a, b];
  });
  if (첫글자 && 이어 && SPAN_EXTEND) 첫글자잇기(prof, cols, out, Ts, pitch);
  if (첫글자 && 연한) 연한머리잇기(연한, cols, out, Ts, pitch);
  if (꼬리선 && HEAD_DROP) 머리떼기(prof, cols, out, pitch);
  return out;
}

/** numpy `np.percentile`(선형) 과 같은 셈 차례 — 끝자리까지 맞춰 `자름` 이 갈리지 않게. */
function 백분위np(a, q) {
  const s = Float64Array.from(a).sort();
  const v = (q / 100) * (s.length - 1), lo = Math.floor(v), t = v - lo;
  const x = s[lo], y = s[Math.min(s.length - 1, lo + 1)], d = y - x;
  return t >= 0.5 ? y - d * (1 - t) : x + d * t;
}

/** `scan._끝맞추기` — 꽉 찬 열의 위 · 아래 끝이 열 끝들의 백분위보다 SPAN_ALIGN 범위만큼 짧으면 거기까지 늘린 구간. */
function 끝맞추기(spans, Ts, Bs, pitch) {
  const real = spans.filter(function (s) { return s; });
  if (real.length < 4) return spans;
  const lo = pitch * SPAN_ALIGN[0], hi = pitch * SPAN_ALIGN[1];
  const 위 = 자름(백분위np(real.map(function (s) { return s[0]; }), 100 - SPAN_ALIGN_Q));
  const 아래 = 자름(백분위np(real.map(function (s) { return s[1]; }), SPAN_ALIGN_Q));
  return spans.map(function (s, i) {
    if (!s || s[0] > 위 + hi || s[1] < 아래 - hi) return s;
    const a = (lo < s[0] - 위 && s[0] - 위 <= hi) ? Math.max(위, Ts[i]) : s[0];
    const b = (lo < 아래 - s[1] && 아래 - s[1] <= hi) ? Math.min(아래, Bs[i]) : s[1];
    return [Math.min(a, s[0]), Math.max(b, s[1])];
  });
}

/**
 * `scan.격자기하` — 판짜임 열 간격(표준)으로 묶인 열을 가르고 빠진 열(사이 · 광곽 안 바깥쪽)을 끼운 기하(한 단만). 바뀐 것이 없으면 null.
 * 잰 열 간격이 PITCH_OFF 넘게 틀렸으면 글자 간격 · 그림자 · 짐작 칸수도 표준대로.
 */
function 격자기하(geo, 표준) {
  if (!geo || !표준 || !GRID || geo.단 !== 1 || geo.cols.length < 2) return null;
  const 넓음 = GRID[0], 틈 = GRID[1], 잉크몫 = GRID[2];
  const g = 잉크판(geo), h = g.높이, w = g.너비, v = g.값;
  const 좁은 = geo.cols.map(function (c) { return c[1] - c[0]; }).filter(function (x) { return x <= 표준; });
  const 한폭 = 좁은.length ? 중앙값(좁은) : 표준 * 0.6;
  const r0 = 자름(h * 0.1), r1 = 자름(h * 0.9), 줄수 = r1 - r0;
  const 잉크 = new Float64Array(w);
  for (let y = r0; y < r1; y++) { const o = y * w; for (let x = 0; x < w; x++) if (v[o + x] < INK) 잉크[x]++; }
  const 잉크합 = function (x0, x1) { let s = 0; for (let x = Math.max(0, x0); x < Math.min(w, x1); x++) s += 잉크[x]; return s; };
  const 다듬기 = function (c) {                 // 짐작한 가운데를 그 근처 잉크 무게 중심으로
    const a = 자름(Math.max(0, c - 표준 * 0.35)), b = 자름(Math.min(w, c + 표준 * 0.35));
    let s = 0, m = 0;
    for (let x = a; x < b; x++) { s += 잉크[x]; m += 잉크[x] * (x - a); }
    return s > 0 ? a + m / s : c;
  };
  const 새 = [];                                // [x0, x1, 옛 번호 | null] — 오른쪽부터
  geo.cols.forEach(function (ab, i) {
    const a = ab[0], b = ab[1], k = 반올림((b - a - 한폭) / 표준) + 1;
    if (b - a <= 표준 * 넓음 || k < 2) { 새.push([a, b, i]); return; }
    for (let j = 0; j < k; j++) {               // 묶인 열 — 오른쪽 끝 열부터 간격대로
      const c = 다듬기(b - 한폭 / 2 - j * 표준);
      새.push([자름(c - 한폭 / 2), 자름(c + 한폭 / 2), null]);
    }
  });
  let 채운 = [];
  for (let n = 0; n + 1 < 새.length; n++) {
    const p = 새[n], q = 새[n + 1];
    채운.push(p);
    const 사이 = (p[0] + p[1]) / 2 - (q[0] + q[1]) / 2, m = 반올림(사이 / 표준) - 1;
    if (사이 <= 표준 * 틈 || m < 1) continue;
    for (let j = 1; j <= m; j++) {
      const c = 다듬기((p[0] + p[1]) / 2 - 사이 * j / (m + 1));
      const x0 = 자름(c - 한폭 / 2), x1 = 자름(c + 한폭 / 2);
      if (잉크합(x0, x1) > (x1 - x0) * 줄수 * 잉크몫) 채운.push([x0, x1, null]);
    }
  }
  채운.push(새[새.length - 1]);
  // 광곽 안이면 잡힌 열 바깥으로도 간격대로 — 끝 쪽 짧은 열을 열 찾기가 놓친 쪽
  const s0 = 자름(h * 0.2), s1 = 자름(h * 0.8), 덩 = [];
  let 덩시작 = -1;
  for (let x = 0; x <= w; x++) {
    let 선 = false;
    if (x < w) { let n = 0; for (let y = s0; y < s1; y++) if (v[y * w + x] < 160) n++; 선 = n / (s1 - s0) >= 0.4; }
    if (선 && 덩시작 < 0) 덩시작 = x;
    if (!선 && 덩시작 >= 0) { if (x - 덩시작 >= 3) 덩.push([덩시작, x - 1]); 덩시작 = -1; }
  }
  const 가 = 채운.map(function (c) { return (c[0] + c[1]) / 2; });
  const 가작 = Math.min.apply(null, 가), 가큰 = Math.max.apply(null, 가);
  const 왼 = 덩.filter(function (z) { return z[1] < 가작 - 표준 * 0.4; });
  const 오 = 덩.filter(function (z) { return z[0] > 가큰 + 표준 * 0.4; });
  [[채운.length - 1, -1, 왼.length ? 왼[왼.length - 1][1] : null], [0, 1, 오.length ? 오[0][0] : null]].forEach(function (t) {
    const 끝 = t[0], 쪽 = t[1], 벽 = t[2];
    if (벽 === null) return;
    let c = (채운[끝][0] + 채운[끝][1]) / 2 + 쪽 * 표준;
    const 덧 = [];
    while ((c - 벽) * -쪽 > 표준 * 0.4) {
      const c2 = 다듬기(c), x0 = 자름(c2 - 한폭 / 2), x1 = 자름(c2 + 한폭 / 2);
      if (잉크합(x0, x1) > (x1 - x0) * 줄수 * 잉크몫) 덧.push([x0, x1, null]);   // 빈 띠는 건너뛰고 광곽까지
      c += 쪽 * 표준;
    }
    채운 = 쪽 < 0 ? 채운.concat(덧) : 덧.reverse().concat(채운);
  });
  if (채운.every(function (c) { return c[2] !== null; })) return null;
  const cols = 채운.map(function (c) { return [Math.max(0, c[0]), Math.min(w, c[1])]; });
  const TB = 광곽(g, cols, true), T = TB[0], B = TB[1];
  if (!(0 <= T && T < B && B <= h)) return null;
  const 고칠간격 = Math.abs(geo.xpitch - 표준) > 표준 * PITCH_OFF;
  const pitch = 고칠간격 ? geo.pitch * 표준 / geo.xpitch : geo.pitch;
  const 열TB = 열광곽(g, cols, T, B, 표준, pitch), Ts = 열TB[0], Bs = 열TB[1];
  const out = Object.assign({}, geo);
  const 끝 = Array.isArray(geo.끝맞춤) ? geo.끝맞춤 : null;
  out.끝맞춤 = 끝 ? [] : null;
  ["cols", "crop_cols", "spans", "sm", "est"].forEach(function (k) { out[k] = []; });
  cols.forEach(function (x, n) {
    const i = 채운[n][2];
    if (i !== null) {
      ["cols", "crop_cols", "spans", "sm", "est"].forEach(function (k) { out[k].push(geo[k][i]); });
      if (끝) out.끝맞춤.push(끝[i]);
      return;
    }
    const x0 = x[0], x1 = x[1], p = 열잉크(g, x0, x1);
    let a = -1, b = -1;
    for (let y = Ts[n]; y < Bs[n]; y++) if (p[y] > (x1 - x0) * GLYPH) { if (a < 0) a = y; b = y; }
    if (a < 0) return;                         // 글자 줄이 없는 띠 — 버림
    const span = 이어잡기(p, a, b + 1, x1 - x0, Ts[n], Bs[n], pitch), c = (x0 + x1) / 2;
    out.cols.push([x0, x1]);
    out.crop_cols.push([Math.max(0, 자름(c - 표준 * 0.45)), Math.min(w, 자름(c + 표준 * 0.45))]);
    out.spans.push(span);
    out.sm.push(고르기(p, Math.max(2, pitch / 9)));
    out.est.push(Math.max(1, 반올림((span[1] - span[0]) / pitch)));
    if (끝) out.끝맞춤.push(null);
  });
  if (고칠간격) {                                // 잘못 잰 열 간격에서 나온 글자 간격 · 그림자 · 짐작 칸수도 판짜임대로
    out.xpitch = 표준; out.pitch = pitch;
    out.sm = 잉크무늬(g, out.cols).map(function (p) { return 고르기(p, Math.max(2.0, pitch / 9)); });
    out.est = out.spans.map(function (sp) { return sp === null ? 0 : Math.max(1, 반올림((sp[1] - sp[0]) / pitch)); });
    out.끝맞춤 = null;
  }
  delete out.격자;
  return out.cols.length > geo.cols.length ? out : null;
}

/** 읽는 기하(가장자리 후보가 붙은 한 단)에 격자 후보를 `geo.격자` 로 — `scan._격자붙이기` */
function 격자붙이기(geo, 표준자간) {
  if (GRID && 표준자간 && geo && geo.가장자리) {
    const k = 격자기하(geo, 표준자간);
    if (k) geo.격자 = k;
  }
  return geo;
}

/** `scan._연한머리잇기` — 이웃 열보다 늦게 시작한 열을 옅은 잉크 무늬로 위로 다시 잇는다(흐린 열 머리). */
function 연한머리잇기(faint, cols, spans, Ts, pitch) {
  const starts = spans.filter(function (s) { return s; }).map(function (s) { return s[0]; }).sort(function (a, b) { return a - b; });
  if (starts.length < 3) return;
  const anchor = starts[Math.floor((starts.length - 1) / 4)];   // 위에서 1/4 (파이썬과 같은 자리)
  spans.forEach(function (s, i) {
    if (!s || s[0] <= anchor + pitch * 0.6) return;
    const p = faint[i], w = cols[i][1] - cols[i][0]; let end = s[0];
    for (let y = s[0] - 1, lim = Math.max(Ts[i], Math.trunc(anchor - pitch * 0.5)); y >= lim; y--) {
      if (p[y] > w * SPAN_LOW) end = y;
      else if (end - y > pitch) break;
    }
    if (Math.abs(end - anchor) > pitch * 0.5) return;
    let n = 0;
    for (let y = end; y < s[0]; y++) if (p[y] > w * SPAN_LOW) n++;
    if (n < (s[0] - end) * 0.3) return;
    const a = Math.max(Ts[i], Math.min(end, anchor));   // 이웃 열 시작까지 올림(맨 첫 글자가 더 흐릴 수 있음)
    spans[i] = [a - Ts[i] < pitch * 0.5 ? Ts[i] : a, s[1]];
  });
}

/** 열 띠의 옅은 잉크 무늬(`SPAN_FAINT` 미만) — `scan.page_geometry` 읽는 경로의 `연한` */
function 연한무늬(g, cols) {
  const v = g.값, W = g.너비;
  return cols.map(function (c) {
    const p = new Float64Array(g.높이);
    for (let y = 0; y < g.높이; y++) {
      let s = 0; const o = y * W;
      for (let x = c[0]; x < c[1]; x++) if (v[o + x] < SPAN_FAINT) s++;
      p[y] = s;
    }
    return p;
  });
}

/** 이웃 열의 시작 높이와 맞는 가는 첫 글자를 빈 줄 너머에서 복구한다. */
function 첫글자잇기(prof, cols, spans, Ts, pitch) {
  const starts = spans.filter(function (s) { return s; }).map(function (s) { return s[0]; });
  if (starts.length < 3) return;
  const anchor = 중앙값(starts);
  spans.forEach(function (s, i) {
    if (!s || !(anchor + pitch * 0.6 < s[0] && s[0] <= anchor + pitch * 1.5)) return;
    const p = prof[i], w = cols[i][1] - cols[i][0]; let end = s[0];
    for (let y = s[0] - 1, lim = Math.max(Ts[i], 자름(s[0] - 1.5 * pitch)); y >= lim; y--) {
      if (p[y] > w * SPAN_LOW) end = y;
      else if (end - y > 0.8 * pitch) break;
    }
    let n = 0;
    for (let y = end; y < s[0]; y++) if (p[y] > w * SPAN_LOW) n++;
    if (Math.abs(end - anchor) <= pitch * 0.35 && n >= Math.max(3, pitch * 0.1)) spans[i] = [end, s[1]];
  });
}

/**
 * `scan.tier_peak` — 쪽 가운데 띠에서 열들이 가장 많이 합의하는 가로줄.
 * ⚠ 열 하나만 보면 획·계선도 잡힘 — 열들의 합의로
 */
function 단봉우리(g, cols, lo, hi) {
  if (lo === undefined) lo = 0.30;
  if (hi === undefined) hi = 0.70;
  const H = g.높이;
  if (cols.length < 3) return null;
  const frac = new Float64Array(H);
  for (let i = 0; i < cols.length; i++) {
    const x0 = cols[i][0], x1 = cols[i][1];
    const p = 열잉크(g, x0, x1), need = (x1 - x0) * 0.90;
    for (let y = 0; y < H; y++) if (p[y] >= need) frac[y]++;
  }
  for (let y = 0; y < H; y++) frac[y] /= cols.length;
  const y0 = 자름(H * lo), y1 = 자름(H * hi);
  if (y1 - y0 <= 0) return null;
  let k = y0;
  for (let y = y0; y < y1; y++) if (frac[y] > frac[k]) k = y;
  const peak = frac[k], th = Math.max(0.10, peak * 0.6);
  let a = k, b = k;
  while (a > y0 && frac[a - 1] >= th) a--;
  while (b + 1 < y1 && frac[b + 1] >= th) b++;
  return [peak, k / H, a, b + 1];
}

/** `scan.tier_divider` — 단을 가르는 가운데 가로줄. */
function 단가름(g, cols, agree) {
  const r = 단봉우리(g, cols);
  return (r === null || r[0] < agree) ? null : [r[2], r[3]];
}

/** `scan.tier_measure` — 이 쪽의 [가운데 가로줄 합의도, 쪽 높이에서의 자리]. 못 재면 null. */
function 단측정(g) {
  const 찾 = 열찾기(g);
  if (!찾.열.length) return null;
  const r = 단봉우리(g, 찾.열);
  return r === null ? null : [r[0], r[1]];
}

// ── 가름줄 판형 (가로줄로 단을 나눈 것) — scan.py 의 같은 절 ──
// 잣대는 열 사이 고랑 — 글자 획은 고랑에서 끊기고 가름줄은 고랑을 가로지름
// ⚠ 쪽 하나로는 못 가림 — `판형정하기` 가 문헌 단위로 높이를 정하고, 쪽에서는 그 근처만

/** `scan.고랑곡선` — 행마다, 열 사이 고랑 중 가로로 잉크가 꽉 찬 것의 비율. */
function 고랑곡선(g, cols, 띠, 채움) {
  if (띠 === undefined) 띠 = 4;
  if (채움 === undefined) 채움 = 0.8;
  const H = g.높이, W = g.너비, v = g.값;
  // ⚠ 파이썬 `sorted(cols)` — 앞 값, 같으면 뒤 값으로
  const c = cols.map(function (x) { return [x[0], x[1]]; })
                .sort(function (p, q) { return (p[0] - q[0]) || (p[1] - q[1]); });
  const 고랑 = [];
  for (let i = 0; i + 1 < c.length; i++) {
    if (c[i + 1][0] - c[i][1] >= 4) 고랑.push([c[i][1], c[i + 1][0]]);
  }
  const G = new Float64Array(H);
  if (!고랑.length) return G;
  const 누적 = new Int32Array(H + 1), 셈 = new Int32Array(H);
  for (let k = 0; k < 고랑.length; k++) {
    const a = 고랑[k][0], b = 고랑[k][1], need = (b - a) * 채움;
    셈.fill(0);
    for (let x = a; x < b; x++) {
      누적[0] = 0;                              // 이 x 줄의 세로 누적 잉크
      for (let y = 0; y < H; y++) 누적[y + 1] = 누적[y] + (v[y * W + x] < INK ? 1 : 0);
      for (let y = 0; y < H; y++) {           // 위아래 `띠` 안에 잉크가 있는가
        if (누적[Math.min(y + 띠 + 1, H)] - 누적[Math.max(y - 띠, 0)] > 0) 셈[y]++;
      }
    }
    for (let y = 0; y < H; y++) if (셈[y] >= need) G[y]++;
  }
  for (let y = 0; y < H; y++) G[y] /= 고랑.length;
  return G;
}

/** `scan._줄덩이` — 곡선이 문턱을 넘는 이어진 행들 → [[시작, 끝, 최대값], …] */
function 줄덩이(G, 문턱) {
  if (문턱 === undefined) 문턱 = 0.15;
  const out = [], H = G.length;
  let y = 0;
  while (y < H) {
    if (G[y] >= 문턱) {
      let e = y, m = G[y];
      while (e + 1 < H && G[e + 1] >= 문턱) { e++; if (G[e] > m) m = G[e]; }
      out.push([y, e + 1, m]);
      y = e + 1;
    } else y++;
  }
  return out;
}

/** `scan.가름줄측정` — [쪽 안쪽의 가장 센 봉우리, [[가운데 높이 비율, 세기], …]]. 못 재면 null. */
function 가름줄측정(g) {
  const H = g.높이;
  const 찾 = 열찾기(g);
  if (!찾.열.length) return null;
  const TB = 광곽(g, 찾.열, true);
  const a = 자름(TB[0] + 3 * 찾.자간), b = 자름(TB[1] - 3 * 찾.자간);
  if (b <= a) return null;
  const G = 고랑곡선(g, 찾.열, 4, 0.6);        // ⚠ 판정은 채움 0.6
  let mx = -Infinity;
  for (let y = a; y < b; y++) if (G[y] > mx) mx = G[y];
  const 덩 = 줄덩이(G).filter(function (d) {
    const m = (d[0] + d[1]) / 2;
    return a <= m && m < b;
  }).map(function (d) { return [(d[0] + d[1]) / 2 / H, d[2]]; });
  return [mx, 덩];
}

/** `scan.최소쪽` — 판정에 쓸 쪽 수. 보통 4, 쪽이 적은 파일은 있는 만큼(2 이상). */
function 최소쪽(n) { return Math.max(2, Math.min(4, n)); }

/**
 * `scan.가름줄정하기` — 쪽마다 잰 것(못 잰 쪽은 null) → 가름줄 높이 목록 또는 null.
 * ⚠ 파이썬 `round(x, 4)` 와 끝자리가 드물게 갈리지만 결과는 같음
 */
function 가름줄정하기(잰것들, 문턱, 센줄, 모음) {
  if (문턱 === undefined) 문턱 = 0.5;
  if (센줄 === undefined) 센줄 = 0.4;
  if (모음 === undefined) 모음 = 0.03;
  const got = 잰것들.filter(function (v) { return v; });
  if (got.length < 최소쪽(잰것들.length)
      || 중앙값(got.map(function (v) { return v[0]; })) < 문턱) return null;
  const 점 = [];
  got.forEach(function (v, k) {
    v[1].forEach(function (d) {
      if (d[1] >= 센줄 && 0.2 <= d[0] && d[0] <= 0.8) 점.push([d[0], k]);
    });
  });
  점.sort(function (p, q) { return (p[0] - q[0]) || (p[1] - q[1]); });
  const 줄 = [];                       // 이웃 점과 `모음` 안으로 붙은 것끼리 한 무리
  점.forEach(function (pk) {
    const 끝 = 줄[줄.length - 1];
    if (끝 && pk[0] - 끝[끝.length - 1][0] <= 모음) 끝.push(pk);
    else 줄.push([pk]);
  });
  const out = [];
  줄.forEach(function (z) {
    const 쪽들 = new Set(z.map(function (pk) { return pk[1]; }));
    if (쪽들.size * 2 > got.length) {
      out.push(Math.round(중앙값(z.map(function (pk) { return pk[0]; })) * 1e4) / 1e4);
    }
  });
  return out.length ? out : null;
}

/**
 * `page.doc_tiers` 의 판정 — 문헌(파일)의 판형: 1 · 2 · 가름줄 높이 목록. 가름줄을 먼저 봄
 * 가름잰것들 = 12쪽의 `가름줄측정`, 단잰것들 = 8쪽의 `단측정` (못 잰 쪽은 null)
 */
function 판형정하기(가름잰것들, 단잰것들) {
  const 가름 = 가름줄정하기(가름잰것들);
  if (가름) return 가름;
  const got = 단잰것들.filter(function (v) { return v; });
  if (got.length < 최소쪽(단잰것들.length)) return 1;
  const 합의 = 중앙값(got.map(function (v) { return v[0]; }));
  const 자리 = got.map(function (v) { return v[1]; });
  const 가운데 = 중앙값(자리);
  const 흔들림 = 중앙값(자리.map(function (p) { return Math.abs(p - 가운데); }));
  return (합의 >= 0.40 && 흔들림 <= 0.02) ? 2 : 1;
}

/** 그림의 [a, b) 행만 (값은 같은 버퍼) */
function 행자르기(g, a, b) {
  return { 너비: g.너비, 높이: b - a, 값: g.값.subarray(a * g.너비, b * g.너비) };
}

let GAREUM_MISS_CUT = false;   // scan.GAREUM_MISS_CUT — 문헌 가름줄 높이 근처에 줄이 없는 쪽도 그 높이에서 자르나
let GAREUM_FRAME = [0.6, 0.3, 0.3];   // scan.GAREUM_FRAME — 단 높이의 [0] 넘게 잉크인 세로줄 · 쪽 양쪽 [1] 안 · 안쪽으로 열 간격의 [2]. null = 끔
/** `scan._광곽밖뗌` — 가름줄 판형 단에서 광곽(양쪽 가장 바깥 긴 세로줄) 바깥에 가운데가 있는 열을 뺌(남는 열이 3 미만이면 그대로). */
function 광곽밖뗌(g, cols, xp) {
  const W = g.너비, H = g.높이, v = g.값, 채움 = GAREUM_FRAME[0], 몫 = GAREUM_FRAME[1], 안 = GAREUM_FRAME[2];
  let 덩 = [];
  for (let x = 0; x < W; x++) {
    let n = 0;
    for (let y = 0; y < H; y++) if (v[y * W + x] < INK) n++;
    if (n / H > 채움) {
      if (덩.length && x - 덩[덩.length - 1][1] <= 1) 덩[덩.length - 1][1] = x;
      else 덩.push([x, x]);
    }
  }
  덩 = 덩.filter(function (d) { return d[0] > W * 0.01 && d[1] < W * 0.99; });
  const 왼 = 덩.filter(function (d) { return d[1] < W * 몫; });
  const 오 = 덩.filter(function (d) { return d[0] > W * (1 - 몫); });
  const lo = 왼.length ? 왼[0][1] + 안 * xp : -1e9;
  const hi = 오.length ? 오[오.length - 1][0] - 안 * xp : 1e9;
  const 남 = cols.filter(function (c) { const m = (c[0] + c[1]) / 2; return lo < m && m < hi; });
  return 남.length >= 3 ? 남 : cols;
}
/** `scan._가름판_geometry` — 단을 가르고 **단마다 열을 따로** 찾는다. */
function 가름판기하(g, ratio, 가름) {
  const H = g.높이, W = g.너비;
  const 찾 = 열찾기(g);
  const xp0 = 찾.자간, cols0 = 찾.열;
  if (!cols0.length) return null;
  const 덩 = 줄덩이(고랑곡선(g, cols0));
  const 자름들 = [];
  가름.forEach(function (p) {                    // 문헌이 정한 높이 근처의 가장 센 줄
    const y = p * H;
    let 고른 = null;
    덩.forEach(function (d) {                   // 파이썬 max — 같으면 먼저 나온 것
      if (Math.abs((d[0] + d[1]) / 2 - y) <= 2 * xp0 && (고른 === null || d[2] > 고른[2])) 고른 = d;
    });
    if (고른) 자름들.push([고른[0], 고른[1]]);
    else if (GAREUM_MISS_CUT) 자름들.push([자름(y) - 4, 자름(y) + 4]);   // 줄 없는 쪽은 안 자름(짝 scan.GAREUM_MISS_CUT)
  });
  덩.forEach(function (d) { if (d[2] >= 0.9) 자름들.push([d[0], d[1]]); });   // 광곽·제호 상자
  자름들.sort(function (p, q) { return (p[0] - q[0]) || (p[1] - q[1]); });
  let 구간 = [], 끝 = 0;
  자름들.forEach(function (se) {
    if (se[0] > 끝) 구간.push([끝, se[0]]);
    끝 = Math.max(끝, se[1]);
  });
  구간.push([끝, H]);
  let 키 = 0;
  구간.forEach(function (r) { if (r[1] - r[0] > 키) 키 = r[1] - r[0]; });
  구간 = 구간.filter(function (r) { return r[1] - r[0] >= Math.max(6 * xp0, 0.4 * 키); });

  const 단들 = [];
  구간.forEach(function (r) {
    const 판 = 행자르기(g, r[0], r[1]);
    const f = 열찾기(판);
    if (f.열.length && f.자간) 단들.push([r[0], r[1], f.자간, GAREUM_FRAME ? 광곽밖뗌(판, f.열, f.자간) : f.열]);
  });
  if (!단들.length) return null;
  const xpitch = 중앙값(단들.map(function (d) { return d[2]; }));
  const pitch = xpitch * ratio, half = xpitch * 0.45;
  let cols = [], spans = [], sm = [];
  단들.forEach(function (d) {
    const prof = 잉크무늬(g, d[3]);
    const sp = 글자구간(prof, d[3], d[0] + 2, d[1] - 2, pitch);
    if (sp === null) return;
    cols = cols.concat(d[3]); spans = spans.concat(sp);
    sm = sm.concat(prof.map(function (p) { return 고르기(p, Math.max(2.0, pitch / 9)); }));
  });
  if (!cols.length) return null;
  const est = spans.map(function (s) {
    return s === null ? 0 : Math.max(1, 반올림((s[1] - s[0]) / pitch));
  });
  const crop_cols = cols.map(function (c) {
    const mid = (c[0] + c[1]) / 2;
    return [Math.max(0, 자름(mid - half)), Math.min(W, 자름(mid + half))];
  });
  return {
    그림: g, cols: cols, crop_cols: crop_cols, spans: spans, sm: sm,
    pitch: pitch, xpitch: xpitch, est: est, 단: 단들.length, 가장자리: false,
    본열수: cols0.length,
  };
}

/**
 * `scan.smooth` — 가우시안.
 * ⚠ 커널은 `np.arange(-3s, 3s+1)` 그대로 — s 가 실수라 정수 격자가 아니고 길이가 짝수일 수도.
 *   정수 대칭 커널로 바꾸면 자를 자리가 1px 밀림
 * ⚠ `np.convolve(…, 'same')` — 시작 자리는 `(n−1)//2`
 */
function 고르기(a, s) {
  const 시작 = -3 * s;
  const n = Math.ceil(3 * s + 1 - 시작);       // np.arange(-3s, 3s+1) 의 길이
  const k = new Float64Array(n);
  let sum = 0;
  for (let i = 0; i < n; i++) {
    const t = (시작 + i) / s;
    k[i] = Math.exp(-0.5 * t * t);
    sum += k[i];
  }
  for (let i = 0; i < n; i++) k[i] /= sum;
  const L = a.length, out = new Float64Array(L), off = Math.floor((n - 1) / 2);
  for (let i = 0; i < L; i++) {
    let v = 0;
    for (let j = 0; j < n; j++) {
      const t = i + off - j;
      if (t >= 0 && t < L) v += a[t] * k[j];
    }
    out[i] = v;
  }
  return out;
}

/** `scan.cut_points` — 글자 사이 골짜기를 자를 자리 후보로 삼는다. */
function 자를후보(sp, y0, y1, pitch) {
  const c = [], end = Math.min(y1 - 1, sp.length - 1);
  for (let y = y0 + 1; y < end; y++) {
    if (sp[y] <= sp[y - 1] && sp[y] < sp[y + 1]) c.push(y);
  }
  if (c.length >= 4) return c;
  const out = [], step = Math.max(4, 자름(pitch / 6));
  for (let y = y0 + 자름(pitch * 0.5); y < y1 - 자름(pitch * 0.5); y += step) out.push(y);
  return out;
}

const INF = 1e9;

/**
 * `scan.split_column` — 한 열을 정확히 n 칸으로 가른다.
 * 비용 = 자른 자리의 잉크량 + lam × (칸 높이가 고르지 못한 정도)
 * 반환: {자리, 비용}. 못 하면 {자리:null, 비용:INF}
 */
function 열가르기(sp, y0, y1, n, cands, lam) {
  if (lam === undefined) lam = 1.2;
  if (n <= 0) return { 자리: null, 비용: INF };
  const pitch = (y1 - y0) / n;
  if (n === 1) return { 자리: [y0, y1], 비용: 0.0 };
  const pts = [y0];
  for (let i = 0; i < cands.length; i++) {
    const c = cands[i];
    if (c > y0 && c < y1) pts.push(c);
  }
  pts.push(y1);
  const m = pts.length;
  if (m < n + 1) return { 자리: null, 비용: INF };
  let mx = 1.0;
  const lim = Math.min(y1, sp.length);
  for (let y = y0; y < lim; y++) if (sp[y] > mx) mx = sp[y];
  const lo = pitch * 0.45, hi = pitch * 2.0;
  const dp = [], prev = [];
  for (let c = 0; c <= n; c++) {
    dp.push(new Float64Array(m).fill(INF));
    prev.push(new Int32Array(m).fill(-1));
  }
  dp[0][0] = 0.0;
  for (let c = 1; c <= n; c++) {
    for (let j = 1; j < m; j++) {
      const yj = pts[j];
      let best = INF, bi = -1;
      for (let i = j - 1; i >= 0; i--) {
        const h = yj - pts[i];
        if (h < lo) continue;
        if (h > hi) break;
        if (dp[c - 1][i] >= INF) continue;
        let cost = dp[c - 1][i] + Math.pow((h - pitch) / pitch, 2) * lam;
        if (c < n) cost += sp[Math.min(yj, sp.length - 1)] / mx;
        if (cost < best) { best = cost; bi = i; }
      }
      dp[c][j] = best; prev[c][j] = bi;
    }
  }
  if (dp[n][m - 1] >= INF) return { 자리: null, 비용: INF };
  const out = [];
  let c = n, j = m - 1;
  while (c > 0) { out.push(pts[j]); j = prev[c][j]; c--; }
  out.push(pts[0]);
  out.sort(function (a, b) { return a - b; });
  return { 자리: out, 비용: dp[n][m - 1] };
}

let CROP_FIT = 0.62, CROP_FIT_RATIO = 0.70, CROP_FIT_TO = 0.78;   // scan.py 와 같은 값 — 설정 `상자맞춤`(0 = 끔)

/** `scan._글자폭몫` — 열마다 상자 폭에서 글자가 차지하는 몫의 중앙값. 못 재면 null */
function 글자폭몫(g, crop_cols, spans) {
  const v = [], 값 = g.값, W = g.너비;
  for (let i = 0; i < crop_cols.length; i++) {
    const x0 = crop_cols[i][0], x1 = crop_cols[i][1], sp = spans[i];
    if (!sp || x1 - x0 < 4 || sp[1] - sp[0] < 4) continue;
    const col = new Float64Array(x1 - x0);
    const ya = Math.max(0, sp[0]), yb = Math.min(g.높이, sp[1]);
    for (let y = ya; y < yb; y++) {
      const o = y * W;
      for (let x = x0; x < x1; x++) if (값[o + x] < INK) col[x - x0]++;
    }
    let mx = 0;
    for (let k = 0; k < col.length; k++) if (col[k] > mx) mx = col[k];
    if (mx <= 0) continue;
    let a = -1, z = -1;
    for (let k = 0; k < col.length; k++) if (col[k] >= 0.1 * mx) { if (a < 0) a = k; z = k; }
    v.push((z - a + 1) / (x1 - x0));
  }
  return v.length >= 3 ? 중앙값(v) : null;
}

/**
 * `scan.page_geometry` — 쪽 그림 → 열·글자 구간·세로 자간. 못 읽으면 null.
 * 무거운 계산은 여기 한 번뿐이고 뒤 단계는 이 결과를 돌려쓴다.
 */
function 빈띠(g, x0, x1, lo, hi, 최소) {
  const out = []; let start = null;
  for (let y = lo; y <= hi; y++) {
    let ink = 0;
    if (y < hi) for (let x = x0; x < x1; x++) if (g.값[y*g.너비+x] < INK) ink++;
    if (y < hi && ink/(x1-x0) < 0.003) { if (start === null) start = y; }
    else if (start !== null) { if (y-start >= 최소) out.push([start,y]); start = null; }
  }
  return out;
}

/** scan.빈단경계 — 넓고 긴 본문 두 벌 사이의 큰 빈 띠만 단 경계로 인정한다. */
function 빈단경계(g) {
  const H = g.높이, W = g.너비, found = [], f = 열찾기(g, true, null);
  if (!f.자간 || f.열.length < 12) return null;
  const x0 = Math.min(...f.열.map(c=>c[0])), x1 = Math.max(...f.열.map(c=>c[1]));
  const gaps = 빈띠(g,x0,x1,자름(H*0.25),자름(H*0.75),f.자간*0.7);
  if (!gaps.length) return null;
  const gutters = 고랑곡선(g,f.열,4,0.6);
  for (let y = 자름(H*0.25); y < 자름(H*0.75); y++) if (gutters[y] >= 0.4) return null;
  for (const [a,b] of gaps) {
    const panels = [];
    for (const [lo,hi] of [[0,a],[b,H]]) {
      const part = {너비:W,높이:hi-lo,값:g.값.subarray(lo*W,hi*W)}, v = 열찾기(part,true,null);
      if (!v.자간 || v.열.length < 12) break;
      let long = 0;
      for (const [l,r] of v.열) {
        let first = -1, last = -1;
        for (let y = lo; y < hi; y++) {
          let n = 0; for (let x = l; x < r; x++) if (g.값[y*W+x] < INK) n++;
          if (n > Math.max(2,(r-l)*0.1)) { if (first < 0) first = y; last = y; }
        }
        if (first >= 0 && last-first >= v.자간*8) long++;
      }
      const width = Math.max(...v.열.map(c=>c[1]))-Math.min(...v.열.map(c=>c[0]));
      if (long < v.열.length*0.65 || width < W*0.65) break;
      panels.push([lo,hi,v.자간,v.열]);
    }
    if (panels.length === 2) found.push({gap:[a,b],panels:panels});
  }
  return found.length === 1 ? found[0] : null;
}

let 빈단제목 = true;   // scan.빈단제목 — 제목 열이 두 단을 가로지르는 선 없는 두 단(`제목단경계` · `열마다단경계`)

/** 열마다 행 점유(열 폭 10% 넘는 잉크) — scan 의 occ */
function 열점유(g, cols) {
  const W = g.너비, H = g.높이;
  return cols.map(function ([l, r]) {
    const o = new Uint8Array(H), need = Math.max(2, (r - l) * 0.1);
    for (let y = 0; y < H; y++) { let n = 0; for (let x = l; x < r; x++) if (g.값[y*W+x] < INK) n++; if (n > need) o[y] = 1; }
    return o;
  });
}

function 그림복사(g) { return {너비: g.너비, 높이: g.높이, 값: Uint8Array.from(g.값)}; }

function 지우기(g, x0, x1, y0, y1) {
  const W = g.너비; x0 = Math.max(0, x0); x1 = Math.min(W, x1); y0 = Math.max(0, y0); y1 = Math.min(g.높이, y1);
  for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) g.값[y*W+x] = 255;
}

/** scan.제목단경계 — 선 없는 두 단 + 오른쪽 제목 열 · 왼쪽 광곽 줄이 두 단을 가로지르는 판 */
function 제목단경계(g) {
  const h = g.높이, w = g.너비, f = 열찾기(g, true, null);
  const xp = f.자간;
  if (!xp || f.열.length < 6) return null;
  const cols = f.열.slice().sort((p, q) => p[0] - q[0] || p[1] - q[1]), n = cols.length;
  const occ = 열점유(g, cols), cw = 중앙값(cols.map(c => c[1] - c[0]));
  const lo = 자름(h * 0.25), hi = 자름(h * 0.75);
  const 짝 = [];
  for (let i = 0; i < 3; i++) for (let j = 0; j < 4; j++) 짝.push([i, j]);
  짝.sort((p, q) => (p[0] + p[1]) - (q[0] + q[1]));
  const 후보 = [];
  for (const [왼, k] of 짝) {
    if (n - 왼 - k < 4) continue;
    const runs = []; let s = null;
    for (let y = lo; y <= hi; y++) {
      let quiet = y < hi;
      if (quiet) for (let i = 왼; i < n - k; i++) if (occ[i][y]) { quiet = false; break; }
      if (quiet) { if (s === null) s = y; }
      else if (s !== null) {
        if (runs.length && s - runs[runs.length-1][1] <= Math.max(4, cw * 0.15)) runs[runs.length-1] = [runs[runs.length-1][0], y];
        else runs.push([s, y]);
        s = null;
      }
    }
    for (const [a, b] of runs) {
      if (b - a < cw * 1.2) continue;
      let 건넘 = true;
      for (const i of [...Array(왼).keys(), ...Array.from({length: k}, (_, t) => n - k + t)]) {
        let any = false; for (let y = a; y < b; y++) if (occ[i][y]) { any = true; break; }
        if (!any) { 건넘 = false; break; }
      }
      if (건넘) 후보.push([a, b, 왼, k]);
    }
    if (후보.length) break;
  }
  후보.sort((p, q) => (p[0] - p[1]) - (q[0] - q[1]));
  for (const [a, b, 왼, k] of 후보) {
    const xr = k ? cols[n - k][0] - 자름(xp * 0.2) : w, xl = 왼 ? cols[왼 - 1][1] + 자름(xp * 0.2) : 0;
    const g2 = 그림복사(g);
    지우기(g2, Math.max(0, xr), w, 0, h); 지우기(g2, 0, xl, 0, h);
    const bx0 = cols[왼][0], bx1 = cols[n - k - 1][1], panels = [];
    for (const [plo, phi] of [[0, a], [b, h]]) {
      const part = {너비: w, 높이: phi - plo, 값: g2.값.subarray(plo * w, phi * w)}, v = 열찾기(part, true, null);
      const cs = v.열.filter(c => c[1] > bx0 - xp && c[0] < bx1 + xp);
      if (!v.자간 || cs.length < 3) break;
      let long = 0;
      for (const [l, r] of cs) {
        let first = -1, last = -1;
        for (let y = plo; y < phi; y++) {
          let m = 0; for (let x = l; x < r; x++) if (g2.값[y*w+x] < INK) m++;
          if (m > Math.max(2, (r - l) * 0.1)) { if (first < 0) first = y; last = y; }
        }
        if (first >= 0 && last - first >= v.자간 * 2.5) long++;
      }
      if (long < cs.length * 0.5 || Math.max(...cs.map(c => c[1])) - Math.min(...cs.map(c => c[0])) < (bx1 - bx0) * 0.5) break;
      panels.push([plo, phi, v.자간, cs.slice().sort((p, q) => q[0] - p[0] || q[1] - p[1])]);
    }
    if (panels.length === 2) return {gap: [a, b], panels: panels, 제목: k ? cols.slice(n - k) : [], 그림: g2};
  }
  return null;
}

/** scan.열마다단경계 — 단 경계가 절마다 엇갈리는 판(열마다 가운데의 가장 큰 빈틈으로 가름) */
function 열마다단경계(g) {
  const h = g.높이, w = g.너비, f = 열찾기(g, true, null);
  const xp = f.자간;
  if (!xp || f.열.length < 6) return null;
  const cols = f.열.slice().sort((p, q) => p[0] - q[0] || p[1] - q[1]), n = cols.length;
  const occ = 열점유(g, cols), cw = 중앙값(cols.map(c => c[1] - c[0]));
  const x0 = cols[0][0], x1 = cols[n - 1][1];
  for (let y = 0; y < h; y++) {                       // 광곽 가로줄은 빈 것으로
    let m = 0; for (let x = x0; x < x1; x++) if (g.값[y*w+x] < INK) m++;
    if (m / (x1 - x0) > 0.5) for (const o of occ) o[y] = 0;
  }
  const lo = 자름(h * 0.25), hi = 자름(h * 0.75), 틈 = [];
  for (const o of occ) {
    const ys = []; for (let y = 0; y < h; y++) if (o[y]) ys.push(y);
    let j = -1;
    for (let t = 0; t + 1 < ys.length; t++) {
      const d = ys[t + 1] - ys[t];
      if (d - 1 >= cw * 1.2 && lo <= (ys[t] + ys[t + 1]) / 2 && (ys[t] + ys[t + 1]) / 2 <= hi
          && ys[ys.length - 1] - ys[t + 1] >= cw * 1.5 && ys[t] - ys[0] >= cw * 1.5
          && (j < 0 || d > ys[j + 1] - ys[j])) j = t;
    }
    틈.push(j >= 0 ? [ys[j] + 1, ys[j + 1]] : null);
  }
  const 있 = 틈.filter(t => t);
  if (있.length < 4) return null;
  const 덮 = new Int32Array(h);                       // 행마다 그 행을 덮는 빈틈 수 — 가장 많이 겹친 띠가 단 경계
  for (const t of 있) for (let y = t[0]; y < t[1]; y++) 덮[y]++;
  const 문 = Math.max(4, Math.ceil(있.length * 0.6));
  let a = -1, b = -1;
  for (let y = 0; y < h; ) {
    if (덮[y] < 문) { y++; continue; }
    let e = y; while (e + 1 < h && 덮[e + 1] >= 문) e++;
    if (a < 0 || e + 1 - y > b - a) { a = y; b = e + 1; }
    y = e + 1;
  }
  if (a < 0) return null;                             // 빈틈이 한 띠에서 겹치지 않음
  for (let i = 0; i < n; i++) if (틈[i] && Math.min(틈[i][1], b) - Math.max(틈[i][0], a) < cw) 틈[i] = null;
  const m = 자름(Math.min(cw * 0.8, (b - a) / 3)), 안a = a + m, 안b = b - m;   // 띠 가장자리의 절 번호 · 티끌은 봐줌
  const 띠셈 = i => { let c = 0; for (let y = 안a; y < 안b; y++) if (occ[i][y]) c++; return c; };
  let 왼 = 0; while (왼 < 2 && 틈[왼] === null && 띠셈(왼) > 0) 왼++;
  let k = 0; while (k < 3 && 틈[n - 1 - k] === null && 띠셈(n - 1 - k) > 0) k++;
  const 가운데 = []; for (let i = 왼; i < n - k; i++) 가운데.push(i);
  if (가운데.length < 4 || 가운데.filter(i => 틈[i] !== null).length < 가운데.length * 0.6) return null;
  for (const i of 가운데) if (틈[i] === null && 띠셈(i) > cw * 0.8) return null;
  const xr = k ? cols[n - k][0] - 자름(xp * 0.2) : w, xl = 왼 ? cols[왼 - 1][1] + 자름(xp * 0.2) : 0;
  const 위 = 그림복사(g), 아래 = 그림복사(g);
  for (const 그 of [위, 아래]) { 지우기(그, Math.max(0, xr), w, 0, h); 지우기(그, 0, xl, 0, h); }
  for (const i of 가운데) {
    const l = i > 왼 ? Math.floor((cols[i - 1][1] + cols[i][0]) / 2) : xl;
    const r = i < n - k - 1 ? Math.floor((cols[i][1] + cols[i + 1][0]) / 2) : xr;
    const [ca, cb] = 틈[i] || [a, b];
    지우기(위, l, r, ca, h); 지우기(아래, l, r, 0, cb);
  }
  const panels = [];
  for (const 그 of [위, 아래]) {
    const cs = 가운데.filter(i => {
      let any = false; for (let y = 0; y < h && !any; y++) if (occ[i][y]) any = true;
      if (!any) return false;
      const [l, r] = cols[i];
      for (let y = 0; y < h; y++) for (let x = l; x < r; x++) if (그.값[y*w+x] < INK) return true;
      return false;
    }).map(i => cols[i]);
    if (cs.length < 3) return null;
    panels.push([0, h, xp, cs.sort((p, q) => q[0] - p[0] || q[1] - p[1]), 그]);
  }
  return {gap: [a, b], panels: panels, 제목: k ? cols.slice(n - k) : [], 그림: g};
}

function 빈단기하(g, ratio) {
  let split = 빈단경계(g), 제목 = [], g0 = g;
  if (!split && 빈단제목) {
    split = 제목단경계(g) || 열마다단경계(g);
    if (!split) return null;
    제목 = split.제목; g = split.그림;
  } else if (!split) return null;
  const cols = [], crop_cols = [], spans = [], sm = [], est = [], pitches = [], ratios = [], counts = [];
  const g단 = g; let xp = 0;
  for (const 판 of split.panels) {
    const [lo,hi,xp_,cs] = 판; xp = xp_;
    g = 판.length > 4 ? 판[4] : g단;
    const W = g.너비, x0 = Math.min(...cs.map(c=>c[0])), x1 = Math.max(...cs.map(c=>c[1]));
    const part = {너비:W,높이:hi-lo,값:g.값.subarray(lo*W,hi*W)};
    let top = lo;
    for (const [s,e] of 빈띠(part,x0,x1,자름((hi-lo)*0.1),자름((hi-lo)*0.3),xp*0.5)) {
      let max = 0;
      for (let y = Math.max(0,s-자름(xp)); y < s; y++) {
        let n = 0; for (let x = x0; x < x1; x++) if (part.값[y*W+x] < INK) n++;
        max = Math.max(max,n/(x1-x0));
      }
      if (max > 0.35) top = lo+e;
    }
    const prof = 잉크무늬(g,cs), rough = 글자구간(prof,cs,top,hi,xp*YX_RATIO);
    if (rough === null) return null;
    const crops = cs.map(([l,r])=>[Math.max(0,자름((l+r)/2-xp*0.45)),Math.min(W,자름((l+r)/2+xp*0.45))]);
    const q = 글자폭몫(g,crops,rough), gw = RATIO_FIT && q !== null ? 0.9*q : null, values = [];
    for (let i = 0; i < prof.length; i++) {
      const sp = rough[i]; if (!sp || sp[1]-sp[0] < xp*6) continue;
      const p = 고르기(prof[i],Math.max(2.0,xp/12)); let best = -1.0, bt = null;
      for (let k = 0; k < 120; k++) {
        const t = k === 119 ? 1.45 : k*((1.45-0.55)/119)+0.55;
        const score = 접어또렷함(p,sp[0],sp[1],xp*t);
        if (score > best) { best = score; bt = t; }
      }
      if (gw && bt && bt > gw*RATIO_FIT_OVER) {
        best = -1.0; bt = null;
        const a = gw*RATIO_FIT[0], b = gw*RATIO_FIT[1];
        for (let k = 0; k < 120; k++) {
          const t = k === 119 ? b : k*((b-a)/119)+a, score = 접어또렷함(p,sp[0],sp[1],xp*t);
          if (score > best) { best = score; bt = t; }
        }
      } else if (bt && RATIO_HALF && bt/2 >= 0.55 && 접어또렷함(p,sp[0],sp[1],xp*bt/2) >= RATIO_HALF*best) bt /= 2;
      if (bt) values.push(bt);
    }
    const r = values.length >= 3 ? 중앙값(values) : ratio, pitch = xp*r;
    const sp = 글자구간(prof,cs,top,hi,pitch,true,true);
    if (sp === null) return null;
    cols.push(...cs); crop_cols.push(...crops); spans.push(...sp);
    sm.push(...prof.map(p=>고르기(p,Math.max(2.0,pitch/9))));
    est.push(...sp.map(s=>s === null ? 0 : Math.max(1,반올림((s[1]-s[0])/pitch))));
    pitches.push(pitch); ratios.push(r); counts.push(cs.length);
  }
  if (제목.length) {                                  // 제목 열은 두 단보다 먼저(오른쪽) — 쪽 위아래를 통째로
    const tp = 중앙값(pitches), prof = 잉크무늬(g0, 제목), sp = 글자구간(prof, 제목, 0, g0.높이, tp, true, true);
    if (sp !== null) {
      const tc = 제목.slice().reverse(), ts = sp.slice().reverse(), tpf = prof.slice().reverse();
      cols.unshift(...tc); spans.unshift(...ts);
      crop_cols.unshift(...tc.map(([l,r])=>[Math.max(0,자름((l+r)/2-xp*0.45)),Math.min(g.너비,자름((l+r)/2+xp*0.45))]));
      sm.unshift(...tpf.map(p=>고르기(p,Math.max(2.0,tp/9))));
      est.unshift(...ts.map(s=>s === null ? 0 : Math.max(1,반올림((s[1]-s[0])/tp))));
    }
  }
  g = g0;
  return {그림:g,cols:cols,crop_cols:crop_cols,spans:spans,sm:sm,est:est,
    pitch:중앙값(pitches),xpitch:중앙값(split.panels.map(p=>p[2])),단:2,가장자리:false,
    본열수:자름(중앙값(counts)),빈단:split.gap,단별자간비:ratios,단별열수:counts};
}

/** `scan.연한잉크문턱` — 이 쪽의 잉크 문턱(흐린 쪽이면 `INK_FAINT` 로 올린 값, 종이가 어두우면 `INK_DARK` 로 내린 값, 아니면 INK) */
function 연한잉크문턱(g) {
  if (!INK_FAINT && !INK_DARK) return INK;
  const H = g.높이, W = g.너비, 셈 = new Float64Array(256);
  const y0 = 자름(H * 0.1), y1 = 자름(H * 0.9), x0 = 자름(W * 0.1), x1 = 자름(W * 0.9);
  for (let y = y0; y < y1; y++) { const o = y * W; for (let x = x0; x < x1; x++) 셈[g.값[o + x]]++; }
  const n = (y1 - y0) * (x1 - x0);
  if (!n) return INK;
  if (INK_DARK) {
    const 문 = 자름(백분위8(셈, n, 50) - INK_DARK[0]);
    if (문 <= INK - INK_DARK[1]) return 문;
  }
  if (!INK_FAINT) return INK;
  return 자름(Math.max(INK, Math.min(백분위8(셈, n, 1) + INK_FAINT[0], 백분위8(셈, n, 90) - INK_FAINT[1])));
}

let PAGE_PITCH_ALT = [-0.25, 2.0, 0.15];   // scan.PAGE_PITCH_ALT — 확신 로그 평균이 [0] 밑인 쪽은 자간 × [1] 로도 읽어 [2] 넘게 나으면 그것(`잉크골라`). null = 끔

/** `scan.page_geometry` — `잉크기하` 에 읽을 때는 `자간대안`(자간 × PAGE_PITCH_ALT[1] 기하를 만드는 함수)을 붙임 */
function 쪽기하(g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단, 잉크) {
  const out = 잉크기하(g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단, 잉크);
  if (out && 읽기 && PAGE_PITCH_ALT)
    out.자간대안 = function () { return 잉크기하(g, ratio * PAGE_PITCH_ALT[1], 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단, 잉크); };
  return out;
}

/**
 * `scan._잉크기하` — 쪽 기하에 잉크 문턱을 더한 것. 잉크: (읽을 때만) 문턱, 없으면 `연한잉크문턱`.
 * 문턱이 INK 보다 높으면 그만큼 어둡게 한 그림(`잉크그림`)으로 잉크를 세고(모델에는 `그림`) `잉크` · `잉크그림` · `기본기하` 를 붙임
 */
function 잉크기하(g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단, 잉크) {
  const 문턱 = 읽기 ? (잉크 === undefined || 잉크 === null ? 연한잉크문턱(g) : 자름(잉크)) : INK;
  if (문턱 === INK) return 격자붙이기(쪽기하속(g, g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단), 표준자간);
  const d = 문턱 - INK, 값 = new Uint8Array(g.값.length);   // 어두운 종이(문턱 < INK)면 d < 0 — 밝게
  for (let i = 0; i < 값.length; i++) { const v = g.값[i] - d; 값[i] = v > 0 ? (v < 255 ? v : 255) : 0; }
  const gi = { 너비: g.너비, 높이: g.높이, 값: 값 };
  const out = 쪽기하속(gi, g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단);
  if (!out) return 격자붙이기(쪽기하속(g, g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단), 표준자간);
  out.그림 = g; out.잉크 = 문턱; out.잉크그림 = gi;
  out.기본기하 = function () { return 잉크기하(g, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단, INK); };
  return 격자붙이기(out, 표준자간);
}

/** `scan._쪽기하` — g: 잉크를 셀 그림 · 원본: 쪽 그림(옅은 잉크 문턱 `SPAN_FAINT` · `FRAME_CURVE` 는 이것으로) */
function 쪽기하속(g, 원본, ratio, 단, 읽기, 표준자간, 가장자리, 끝띠, 판심, 빈단) {
  ratio = ratio || YX_RATIO;
  if (Array.isArray(단)) return 가름판기하(g, ratio, 단);   // 가름줄 판형
  단 = 단 || 1;
  if (읽기 && 단 === 1 && 빈단 !== false) { const split = 빈단기하(g,ratio); if (split) return split; }
  const 후보 = !!읽기 && 단 === 1 && 가장자리 !== false;   // 가장자리=false — 후보 열 없이(`전사대조.js` 가 씀)
  const 찾 = 열찾기(g, 판심 === undefined || 판심 === null ? !후보 : !!판심, 읽기 ? 표준자간 : null, 끝띠);   // 판심=false — 판심 걸러내기만 끔(전사대조 후보)
  const xpitch = 찾.자간;
  let cols0 = 찾.열;
  if (!cols0.length || !xpitch) return null;
  let 본열수 = null;
  if (후보) {
    본열수 = 판심떼기(cols0.slice().reverse()).length;
    cols0 = 가장자리후보(cols0, xpitch, g.너비);
  }
  const pitch = xpitch * ratio;
  let prof = 잉크무늬(g, cols0);
  const TB = 광곽(g, cols0, 읽기);
  let T = TB[0], B = TB[1];
  if (찾.본문범위) { T = Math.max(T, 찾.본문범위[0]); B = Math.min(B, 찾.본문범위[1]); }
  const 쪽광곽 = !!읽기 && FRAME_LOCAL && 광곽합의(g, cols0) !== null;   // 열마다 다듬을 수 있나(`열광곽`)
  if (후보 && EDGE_MOVE) {
    cols0 = 줄에서비키기(g, cols0, xpitch, T, B);
    prof = 잉크무늬(g, cols0);
  }

  // 두 단임은 문헌 단위로 알고 들어옴 — '있는가' 가 아니라 '어디인가' 만 물음(문턱 0.10)
  let div = (단 >= 2) ? 단가름(g, cols0, 0.10) : null;
  let 위 = null, 아래 = null;
  if (div) {
    위 = 글자구간(prof, cols0, T, Math.max(T + 1, div[0] - 6), pitch);
    아래 = 글자구간(prof, cols0, Math.min(B - 1, div[1] + 6), B, pitch);
    if (위 === null || 아래 === null) div = null;
  }
  const sm0 = prof.map(function (p) { return 고르기(p, Math.max(2.0, pitch / 9)); });
  let spans, cols, sm, 열T = null, 열B = null;
  if (div) {
    spans = 위.concat(아래);
    cols = cols0.concat(cols0);              // 같은 x 자리를 두 번 쓴다
    sm = sm0.concat(sm0);
  } else {
    let TT = T, BB = B;
    if (쪽광곽) { const 열TB = 열광곽(g, cols0, T, B, xpitch, pitch); TT = 열TB[0]; BB = 열TB[1]; }
    let 휜 = null;
    if (!쪽광곽 && 읽기 && FRAME_CURVE) { 휜 = 휜광곽(원본, cols0, T, pitch); if (휜) TT = 휜; }
    let 꼬리선 = !!읽기 && !쪽광곽;
    if (꼬리선) {   // 세로줄이 열 쌍의 TAIL_RULED 몫 넘게 있는 판에서만 끔(`scan.TAIL_RULED`)
      const 쌍 = cols0.slice(0, -1).map((a, i) => 세로줄있나(g, (a[0] + a[1]) / 2, (cols0[i + 1][0] + cols0[i + 1][1]) / 2, T, B));
      꼬리선 = !(쌍.length && 쌍.filter(Boolean).length > 쌍.length * TAIL_RULED);
    }
    spans = 글자구간(prof, cols0, TT, BB, pitch, !!읽기, !!읽기, 꼬리선, 읽기 && SPAN_FAINT ? 연한무늬(원본, cols0) : null,
                     꼬리선 && TAIL_LINE ? 넓은띠(g, cols0, xpitch) : null);
    if (휜 && spans) {
      // 쪽 T ~ 휜 줄 아래에 글자 줄이 있던 열은 줄 바로 아래에서 시작(`scan.page_geometry`)
      cols0.forEach(function (c, i) {
        const s = spans[i];
        if (!s || !(휜[i] > T) || !(s[0] > 휜[i])) return;
        for (let y = T; y < 휜[i]; y++) if (prof[i][y] > (c[1] - c[0]) * GLYPH) { spans[i] = [휜[i], s[1]]; return; }
      });
    }
    cols = cols0; sm = sm0; 열T = TT; 열B = BB;
  }
  if (spans && 찾.짧은열 && 찾.짧은열.length && !div) {
    cols.forEach(function (c, i) {
      if (!찾.짧은열.some(function (v) { return c[0] === v[0] && c[1] === v[1]; })) return;
      let a = -1, b = -1;
      for (let y = T; y < B; y++) if (prof[i][y] > (c[1] - c[0]) * SPAN_LOW) { if (a < 0) a = y; b = y; }
      if (a >= 0) spans[i] = [a, b + 1];
    });
  }
  if (spans === null) return null;
  const est = spans.map(function (s) {
    return s === null ? 0 : Math.max(1, 반올림((s[1] - s[0]) / pitch));
  });
  let 끝맞춤 = null;
  if (읽기 && SPAN_ALIGN && !div) {
    const Ts = Array.isArray(열T) ? 열T : cols.map(function () { return 열T; });
    const Bs = Array.isArray(열B) ? 열B : cols.map(function () { return 열B; });
    const 늘 = 끝맞추기(spans, Ts, Bs, pitch);
    끝맞춤 = 늘.map(function (e, i) { const s = spans[i]; return (e && s && (e[0] !== s[0] || e[1] !== s[1])) ? e : null; });
    if (!끝맞춤.some(function (e) { return e; })) 끝맞춤 = null;
  }

  // 글자 상자는 열보다 넓게(가로 자간 기준) — 오른쪽의 가는 모음 획이 잘리면 아래아와 구별이 안 됨
  let half = xpitch * 0.45;
  const W = g.너비;
  const 자를열 = function () {
    return cols.map(function (c) {
      const mid = (c[0] + c[1]) / 2;
      return [Math.max(0, 자름(mid - half)), Math.min(W, 자름(mid + half))];
    });
  };
  let crop_cols = 자를열(), 맞춤 = null, 글자폭 = null;
  if (CROP_FIT) {                          // 행간이 넓은 근대 책 — 글자 크기로 오리기(`scan.CROP_FIT`)
    글자폭 = 글자폭몫(g, crop_cols, spans);
    if (글자폭 !== null && 글자폭 < CROP_FIT && ratio < CROP_FIT_RATIO) {
      half = half * 글자폭 / CROP_FIT_TO;
      crop_cols = 자를열();
      맞춤 = 2 * half;
    }
  }
  const out = {
    그림: g, cols: cols, crop_cols: crop_cols, spans: spans, sm: sm,
    pitch: pitch, xpitch: xpitch, est: est, 단: div ? 2 : 1, 가장자리: 후보,
  };
  if (본열수 !== null) out.본열수 = 본열수;
  if (맞춤) out.맞춤 = 맞춤;
  if (글자폭 !== null) out.글자폭몫 = 글자폭;
  if (끝맞춤) out.끝맞춤 = 끝맞춤;   // 열마다 끝을 맞춘 구간(바뀐 열만) — `열마다읽기` 가 확신으로 고름
  return out;
}

// ── 처음 보는 파일의 자간·판짜임 ─────────────────────────

/** `scan._fold_contrast` — period 간격으로 접었을 때 글자 자리와 사이가 갈리는 또렷함 */
function 접어또렷함(prof, y0, y1, period) {
  const P = 반올림(period);
  if (P < 8) return -1.0;
  const k = Math.floor((y1 - y0) / P);
  if (k < 4) return -1.0;
  const m = new Float64Array(P);
  for (let i = 0; i < k * P; i++) m[i % P] += prof[y0 + i];
  let 합 = 0;
  for (let j = 0; j < P; j++) { m[j] /= k; 합 += m[j]; }
  const 평 = 합 / P;
  let v = 0;
  for (let j = 0; j < P; j++) v += (m[j] - 평) * (m[j] - 평);
  return Math.sqrt(v / P) / Math.max(1e-6, 평);
}

let RATIO_FIT = [1.0, 1.7], RATIO_FIT_OVER = 2.0;   // scan.RATIO_FIT · RATIO_FIT_OVER — 행간 넓은 책의 두세 글자 주기 착각 막기(null = 끔)
let RATIO_RECHECK = [1.15, 1.1];   // scan.RATIO_RECHECK — 문헌 중앙값이 앞 값을 넘으면 그 문헌의 쪽을 뒤 값을 위쪽 끝으로 다시 잼(null = 끔)
let RATIO_HALF = 0.9;   // scan.RATIO_HALF — 고른 t 의 절반으로 접어도 최고 점수의 이 몫 넘게 또렷하면 t/2. null = 끔

/** `scan.page_ratio` — 이 쪽의 세로 자간 ÷ 가로 자간(그림만 보고). 못 재면 null */
function 쪽자간비(g, 단, 상한) {
  const 찾 = 열찾기(g, true, null);
  const xpitch = 찾.자간;
  if (!찾.열.length || !xpitch) return null;
  const geo = 쪽기하(g, YX_RATIO, 단 || 1, false, null);   // ⚠ 자르는 경로의 기하 — 파이썬과 같게
  if (geo === null) return null;
  const prof = 잉크무늬(g, geo.cols);
  const lo = 0.55, hi = 상한 === undefined ? 1.45 : 상한, steps = 120, step = (hi - lo) / (steps - 1);
  const gw = (RATIO_FIT && geo.글자폭몫 !== undefined) ? 0.9 * geo.글자폭몫 * geo.xpitch / xpitch : null;   // 글자 폭 ÷ 열 간격
  const out = [];
  geo.spans.forEach(function (sp, i) {
    if (!sp) return;
    const y0 = sp[0], y1 = sp[1];
    if (y1 - y0 < xpitch * 6) return;           // 너무 짧은 열은 주기를 잴 수 없다
    const p = 고르기(prof[i], Math.max(2.0, xpitch / 12));
    let best = -1.0, bt = null;
    for (let s = 0; s < steps; s++) {
      const t = s === steps - 1 ? hi : s * step + lo;   // `np.linspace` 그대로(끝은 hi)
      const sc = 접어또렷함(p, y0, y1, xpitch * t);
      if (sc > best) { best = sc; bt = t; }
    }
    if (gw && bt && bt > gw * RATIO_FIT_OVER) {   // 글자 폭에 견줘 있을 수 없는 주기 — 글자 폭 범위 안에서 다시
      const a = gw * RATIO_FIT[0], b = gw * RATIO_FIT[1], st = (b - a) / (steps - 1);
      best = -1.0; bt = null;
      for (let s = 0; s < steps; s++) {
        const t = s === steps - 1 ? b : s * st + a;
        const sc = 접어또렷함(p, y0, y1, xpitch * t);
        if (sc > best) { best = sc; bt = t; }
      }
    } else if (bt && RATIO_HALF && bt / 2 >= lo
        && 접어또렷함(p, y0, y1, xpitch * bt / 2) >= RATIO_HALF * best) bt = bt / 2;   // 두 배 착각
    if (bt) out.push(bt);
  });
  return out.length >= 3 ? 중앙값(out) : null;
}

/** `scan.estimate_ratio` — 쪽마다 잰 것(못 잰 쪽은 null)의 중앙값. 못 재면 null.
 *  중앙값 > RATIO_RECHECK[0] 이면 `다시재기(RATIO_RECHECK[1])` 로 다시 잰 값의 중앙값 */
function 문헌자간비(값들, 다시재기) {
  const 중 = function (a) { const got = a.filter(function (v) { return v; }); return got.length ? 중앙값(got) : null; };
  let r = 중(값들);
  if (r !== null && RATIO_RECHECK && r > RATIO_RECHECK[0] && 다시재기) {
    const r2 = 중(다시재기(RATIO_RECHECK[1]));
    if (r2 !== null) r = r2;
  }
  return r;
}

/** `page.판짜임정하기` — 쪽마다 [열 자간, 열 수] 또는 null → {자간, 열수}. 8쪽 못 되면 null */
function 판짜임정하기(잰것들) {
  const got = 잰것들.filter(function (v) { return v; });
  if (got.length < 8) return null;
  return { 자간: 중앙값(got.map(function (v) { return v[0]; })),
           열수: 자름(중앙값(got.map(function (v) { return v[1]; }))) };
}

/**
 * 파일마다 처음 한 번 — 판형(1 · 2 · 가름줄 높이 목록) · 자간비 · 판짜임을 고르게 받은 쪽(12 · 8쪽)으로 정해 브라우저에 기억.
 * 손: {쪽수: async () → 전체 쪽 수, 받기: async 쪽 → Image, 알림: 글 → 화면}
 * → {단, 자간비, 판짜임} — `한쪽` 이 받는 문헌 설정 그대로(못 잰 것은 빠짐 = 기본값)
 * ⚠ 판정 규칙을 바꾸면 `판형판` 을 올릴 것 — 안 올리면 기억한 옛 판정을 씀
 */
const 판형판 = 5;
const 판형기억 = {};               // 파일 → 값 또는 살피는 중인 Promise(두 소도구가 함께 눌러도 한 번만)

function 고르게쪽(n, k) {          // 1…n 쪽에서 고르게 k 개
  const 쪽들 = [];
  for (let i = 1; i <= n; i++) 쪽들.push(i);
  if (k <= 0 || n <= k) return 쪽들;
  const step = Math.max(1, Math.floor(n / k)), out = [];
  for (let j = 0; j < n && out.length < k; j += step) out.push(쪽들[j]);
  return out;
}

function 판형살피기(파일, 손) {
  if (판형기억[파일] !== undefined) return Promise.resolve(판형기억[파일]);
  const 키 = "옛한글OCR:판형:" + 파일;
  try {
    const 적힌 = JSON.parse(localStorage.getItem(키));
    if (적힌 && 적힌.판 === 판형판) return Promise.resolve(판형기억[파일] = 적힌.값);
  } catch (e) { /* 저장소를 못 쓰면 매번 살핌 */ }
  const 알림 = 손.알림 || function () {};
  const 일 = (async function () {
    const n = (await 손.쪽수()) || 0;
    if (!n) return { 단: 1, 기억않음: true };      // 쪽 수를 모르면 한 단 · 기본 자간
    const 가름쪽 = 고르게쪽(n, 12), 단쪽 = 고르게쪽(n, 8);
    const 모두 = 가름쪽.concat(단쪽.filter(function (p) { return 가름쪽.indexOf(p) < 0; }));
    const 가름 = {}, 단 = {}, 그림 = {}, 짜임 = [];
    for (let i = 0; i < 모두.length; i++) {
      알림("이 파일의 판형·자간을 살피는 중… (" + (i + 1) + "/" + 모두.length
           + "쪽, 이 파일은 처음 한 번만)");
      const p = 모두[i];
      try {
        const g = 그림읽기(await 손.받기(p));
        if (가름쪽.indexOf(p) >= 0) 가름[p] = 가름줄측정(g);
        if (단쪽.indexOf(p) >= 0) { 단[p] = 단측정(g); 그림[p] = g; }   // 자간비는 판형을 정한 뒤에
        const 찾 = 열찾기(g);
        짜임.push(찾.열.length && 찾.자간 ? [찾.자간, 찾.열.length] : null);
      } catch (e) {
        console.warn("판형 살피기 — " + p + "쪽을 못 받았습니다", e);
        가름[p] = null; 단[p] = null;           // 못 잰 쪽
      }
    }
    const 판형 = 판형정하기(가름쪽.map(function (p) { return 가름[p] || null; }),
                          단쪽.map(function (p) { return 단[p] || null; }));
    알림("이 파일의 자간을 재는 중…");
    const 쪽재기 = function (상한) {
      return 단쪽.map(function (p) {
        try { return 그림[p] ? 쪽자간비(그림[p], 판형, 상한) : null; }
        catch (e) { console.warn("자간 재기 — " + p + "쪽", e); return null; }
      });
    };
    const 자간 = 문헌자간비(쪽재기(undefined), 쪽재기);
    const 값 = { 단: 판형 };
    if (자간) 값.자간비 = 자간;
    const 짜 = 판짜임정하기(짜임);
    if (짜) 값.판짜임 = 짜;
    try { localStorage.setItem(키, JSON.stringify({ 판: 판형판, 값: 값 })); } catch (e) { }
    return 값;
  })();
  판형기억[파일] = 일;
  return 일.then(function (값) {
    if (값.기억않음) { 값 = { 단: 1 }; }
    return (판형기억[파일] = 값);
  }, function (e) { delete 판형기억[파일]; throw e; });
}

// ════════════════════════════════════════════════════════════════════
//  page.py
// ════════════════════════════════════════════════════════════════════

let TEDURI = 1.6;   // 잉크가 다른 열 중앙값의 이 배를 넘으면 광곽 선으로 본다

/**
 * `page.쪽건강` — 이 쪽이 제대로 잘렸는가(전사문 없이). 반환 {등급: 좋음 · 의심 · 못씀, 까닭}
 * ⚠ '잘 잘렸는가' 만 — '얼마나 잘 읽었는가' 는 `확신표시` 몫
 * ⚠ 두 단 판형은 열이 두 배라 `단` 으로 나눠 셈
 */
function 쪽건강(geo, 표준) {
  const 까닭 = [];
  if (!geo || !geo.cols || !geo.cols.length) {
    return { 등급: "못씀", 까닭: ["열을 찾지 못했습니다"] };
  }
  if (표준) {
    const xp = geo.xpitch;
    let n = Math.floor(geo.cols.length / Math.max(geo.단 || 1, 1));
    // ⚠ 읽는 경로는 가장자리 후보가 붙어 있어 판심만 뗀 열 수로 셈
    if (geo.본열수 !== undefined) n = geo.본열수;
    if (xp && Math.abs(xp - 표준.자간) > 표준.자간 * 0.25) {
      // ⚠ 파이썬 `f"{x:.0f}"` 는 은행가 반올림 — `toFixed(0)` 과 다름
      까닭.push("열 간격이 이 문헌 표준과 다릅니다 ("
                + 반올림(xp) + " 대 " + 반올림(표준.자간) + ")");
      return { 등급: "못씀", 까닭: 까닭 };
    }
    if (표준.열수 && Math.abs(n - 표준.열수) > 표준.열수 * 0.25) {
      까닭.push("열이 " + n + "개입니다 (이 문헌은 보통 " + 표준.열수 + "개)");
    }
  }
  return { 등급: 까닭.length ? "의심" : "좋음", 까닭: 까닭 };
}

/**
 * `page.테두리열버리기` — 광곽 선이 열로 잡힌 것 버리기.
 * ⚠ 지금은 안 씀(파이썬도) — 대조용
 * ⚠ 첫 열·끝 열만 봄. 두 단 판형에서는 부르지 않음
 */
function 테두리열버리기(geo, 배수) {
  if (배수 === undefined) 배수 = TEDURI;
  const n = geo.cols.length;
  if (n < 4) return geo;
  const prof = 잉크무늬(잉크판(geo), geo.cols);
  const v = [];
  for (let i = 0; i < n; i++) {
    const sp = geo.spans[i];
    const w = Math.max(1, geo.cols[i][1] - geo.cols[i][0]);
    if (!sp) { v.push(0.0); continue; }
    let s = 0;
    for (let y = sp[0]; y < sp[1]; y++) s += prof[i][y];
    v.push(s / w);
  }
  const med = 중앙값(v);
  const 버릴 = {};
  [0, n - 1].forEach(function (i) { if (v[i] > med * 배수) 버릴[i] = true; });
  if (!Object.keys(버릴).length) return geo;
  const 남 = [];
  for (let i = 0; i < n; i++) if (!버릴[i]) 남.push(i);
  const 새 = {};
  for (const k in geo) 새[k] = geo[k];
  ["cols", "crop_cols", "spans", "sm", "est"].forEach(function (k) {
    새[k] = 남.map(function (i) { return geo[k][i]; });
  });
  return 새;
}

/**
 * `page.geometry` — 문헌의 자간 비율·판형을 반영한 쪽 기하.
 * ⚠ 읽을 때만 하는 것 둘 — 가장자리 후보 열 붙이기, 광곽 경계를 안쪽까지 바짝
 */
function 기하(g, 문헌설정, 읽기) {
  const s = 문헌설정 || {};
  const 단 = s.단 || 1;
  const r = (읽기 && s.읽기자간비) || s.자간비 || YX_RATIO;
  const 표준 = (읽기 && s.판짜임 && PITCH_USE) ? s.판짜임.자간 : null;   // `page.geometry` 와 같게
  return 쪽기하(g, r, 단, 읽기, 표준);
}

// ════════════════════════════════════════════════════════════════════
//  align.py
// ════════════════════════════════════════════════════════════════════

/**
 * `align.build_plans` — 열마다 여러 칸수로 잘라 본 후보들.
 *   계획[i] = [{칸수, 상자들, 시작, 개수, 비용}, …] · 상자 = 모든 후보 상자를 한 줄로
 * ⚠ 읽을 때는 `빈열허용=false` — 칸수 0 은 자를 때만
 */
function 자를계획(geo, centers, span, 빈열허용, 그림자) {
  const 계획 = [], 상자 = [];
  for (let i = 0; i < geo.crop_cols.length; i++) {
    const x0 = geo.crop_cols[i][0], x1 = geo.crop_cols[i][1];
    const opts = [];
    const sp = geo.spans[i];
    if (sp) {
      const y0 = sp[0], y1 = sp[1];
      const smi = 그림자 ? 그림자[i] : geo.sm[i];   // `그림자` = 검출기로 바꾼 것(`align.CUT_LEARN`)
      const cands = 자를후보(smi, y0, y1, geo.pitch);
      const reach = geo.빈단 && !빈열허용 ? Math.max(span,Math.min(8,반올림(centers[i]*0.2))) : span;
      for (let n = Math.max(1, centers[i] - reach); n <= centers[i] + reach; n++) {
        const r = 열가르기(smi, y0, y1, n, cands);
        if (!r.자리) continue;
        const bx = [];
        for (let k = 0; k + 1 < r.자리.length; k++) {
          bx.push([x0, r.자리[k], x1, r.자리[k + 1]]);
        }
        opts.push({ 칸수: n, 상자들: bx, 시작: 상자.length, 개수: bx.length, 비용: r.비용 });
        for (let k = 0; k < bx.length; k++) 상자.push(bx[k]);
      }
      if (!opts.length) {              // 한 열이 안 갈라져도 쪽은 버리지 않음
        const n = Math.max(1, centers[i]);
        const bx = [];
        for (let k = 0; k < n; k++) {
          bx.push([x0, 자름(y0 + (y1 - y0) * k / n), x1, 자름(y0 + (y1 - y0) * (k + 1) / n)]);
        }
        opts.push({ 칸수: n, 상자들: bx, 시작: 상자.length, 개수: bx.length, 비용: 3.0 * n });
        for (let k = 0; k < bx.length; k++) 상자.push(bx[k]);
      }
    }
    if (빈열허용 || !opts.length) {
      opts.push({ 칸수: 0, 상자들: [], 시작: 상자.length, 개수: 0, 비용: 0.0 });
    }
    계획.push(opts);
  }
  return { 계획: 계획, 상자: 상자 };
}

/**
 * `align.read_page` — 전사문 없이 쪽 읽기. 열마다 여러 칸수로 잘라 보고 모델이 가장 자신 있어 한 것을 고름
 * ⚠ 점수는 로그 기하평균, 모델 확신도만
 * `geo.가장자리` 면 양 끝 열을 `가장자리다듬기` 로 가림
 */
/** `align.잉크판` — 잉크를 셀 그림(흐린 쪽이면 `잉크그림`). 모델에는 늘 `geo.그림` */
function 잉크판(geo) { return geo.잉크그림 || geo.그림; }

/**
 * `align.잉크골라` — 흐린 쪽 기하(`기본기하` 가 있음)면 기본 문턱 기하로도 읽어 확신 ≥ FAINT_PICK 글자가 더 많은 쪽.
 * 격자 후보(`geo.격자`)가 있으면 그것으로도 읽어 (확신 ≥ FAINT_PICK 글자 − 나머지 글자)가 더 클 때만 씀.
 * 단 격자가 글자를 GRID_STARVED 배 넘게 읽고 확신 글자도 더 많으면 씀(원래 기하가 거의 못 읽은 쪽).
 * 쪽 자간 대안(`geo.자간대안` · PAGE_PITCH_ALT): 고른 결과의 확신 로그 평균이 문턱 밑이면 대안 기하로도 읽어 이득 넘게 나을 때 씀(자간대안 === false 면 안 봄).
 * 읽기(geo) → 결과(Promise), 확신들(결과) → 확신 목록(없으면 결과.확신). 반환 {geo, 결과}
 */
async function 잉크골라(geo, 읽기, 확신들, 자간대안) {
  const 확 = function (x) { return 확신들 ? 확신들(x) : x.확신; };
  const 셈 = function (x) { let n = 0; for (const c of 확(x)) if (c >= FAINT_PICK) n++; return n; };
  const 격자셈 = function (x) { return 2 * 셈(x) - 확(x).length; };   // 늘린 열이 헛읽기면 낮은 글자가 늘어 깎임
  const 격자골라 = async function (g) {
    const r = await 읽기(g);
    if (!g.격자) return { geo: g, 결과: r };
    const rk = await 읽기(g.격자);
    const 굶음 = 확(rk).length >= GRID_STARVED * 확(r).length && 셈(rk) > 셈(r);
    return 굶음 || 격자셈(rk) > 격자셈(r) ? { geo: g.격자, 결과: rk } : { geo: g, 결과: r };
  };
  const 잉크만 = async function (g) {
    const a = await 격자골라(g);
    if (!a.geo.기본기하) return a;
    const geo0 = a.geo.기본기하();
    if (!geo0) return a;
    const b = await 격자골라(geo0);
    return 셈(b.결과) > 셈(a.결과) ? b : a;
  };
  if (!geo) return { geo: geo, 결과: null };
  const 대안 = 자간대안 !== false && PAGE_PITCH_ALT ? geo.자간대안 : null;
  const a = await 잉크만(geo);
  if (!대안) return a;
  const la = 로그평균(확(a.결과));
  if (la >= PAGE_PITCH_ALT[0]) return a;
  const g2 = 대안();
  if (!g2) return a;
  const b = await 잉크만(g2);
  return 로그평균(확(b.결과)) - la > PAGE_PITCH_ALT[2] ? b : a;
}

/** `align.로그평균` — 확신 로그 평균(쪽 자간 대안) · 읽은 글자가 없으면 −20 */
function 로그평균(확) {
  if (!확.length) return -20;
  let s = 0;
  for (const c of 확) s += Math.log(Math.max(c, 1e-6));
  return s / 확.length;
}

async function 쪽읽기(모델, geo, span) {
  const r = await 열마다읽기(모델, geo, span);
  const 열들 = r.열들;
  let 남 = [];
  if (geo.가장자리) 남 = 가장자리다듬기(geo, 열들);
  else for (let i = 0; i < 열들.length; i++) 남.push(i);
  const out = [], conf = [], 줄들 = [];
  남.forEach(function (i) {
    if (열들[i] === null) return;
    줄들.push(열들[i]);                 // 열 하나 = 원문 한 줄 (`align.read_page_lines`)
    for (let j = 0; j < 열들[i].글자.length; j++) {
      out.push(열들[i].글자[j]); conf.push(열들[i].확신[j]);
    }
  });
  let 띄움 = null;
  if (SPACE) {                        // `read_page_lines(…, 띄움=True)` — 줄.빈[k] = k 번째 글자 뒤를 띄우는가
    띄움 = 띄울자리(잉크판(geo), 줄들);
    줄들.forEach(function (z, k) { z.빈 = 띄움.빈[k]; });
  }
  // `align.부호빼기` — 문장부호는 결과 글에서만 지움(칸 · 열 · 띄어쓰기 계산은 끝난 뒤). 줄 글자 · 확신 · 빈 · 상자를 함께
  if (PUNCT_DROP.length) {
    out.length = 0; conf.length = 0;
    줄들.forEach(function (z) {
      const g = [], h = [], s = [], b = z.빈 ? [] : null;
      for (let k = 0; k < z.글자.length; k++) {
        if (PUNCT_DROP.indexOf(z.글자[k]) >= 0) {
          if (b && b.length && z.빈[k]) b[b.length - 1] = true;
          continue;
        }
        g.push(z.글자[k]); h.push(z.확신[k]); s.push(z.상자[k]);
        if (b) b.push(z.빈[k]);
      }
      if (b && b.length) b[b.length - 1] = false;
      if (g.length !== z.글자.length) { z.글자 = g; z.확신 = h; z.상자 = s; if (b) z.빈 = b; }
      for (let k = 0; k < z.글자.length; k++) { out.push(z.글자[k]); conf.push(z.확신[k]); }
    });
  }
  return { 글자: out, 확신: conf, 줄들: 줄들, 상자수: r.상자수, 남긴열: 남, 띄움: 띄움 };
}
let PUNCT_DROP = [",", ".", "(", ")", "「", "」", "【", "】", "｢", "｣"];   // align.PUNCT_DROP — 결과에서 뺄 문장부호(설정 `부호빼기`)

// ── 띄어쓰기 (`align.띄울자리`) ─────────────────────────
// 한 열 안 이웃 글자의 잉크 빈틈 ÷ 칸 높이 중앙값 − 모양 고침 > 쪽마다 오츠 문턱이면 띄움. 열 끝은 못 봄
// ⚠ 합은 앞에서부터 차례로 — 파이썬도 그렇게 짬(numpy 합은 차례가 달라 안 씀)
let SPACE = true, SPACE_ROW = 0.03, SPACE_ETA = 0.5, SPACE_LOW = 0.2;
let SPACE_FRAC = [0.08, 0.6], SPACE_CLIP = [-0.5, 1.5], SPACE_BEFORE = {}, SPACE_AFTER = {};   // 표는 설정.json 에서

/** `align._띄움모양` — 중성(없으면 글자 그대로) + 받침이 있으면 '받침' */
function 띄움모양(c) {
  return (c.length > 1 ? c[1] : c) + (c.length > 2 ? "받침" : "");
}

function 표값(표, k) {
  return Object.prototype.hasOwnProperty.call(표, k) ? 표[k] : 0.0;
}

/** `align._잉크위아래` — 상자 안 잉크 행의 첫 · 끝(쪽 좌표). 없으면 null */
function 잉크위아래(g, b) {
  const W = g.너비, H = g.높이, v = g.값;
  const x0 = b[0], y0 = b[1], x1 = b[2], y1 = b[3];
  const ya = Math.max(0, y0), yb = Math.min(H, Math.max(0, y1));
  const xa = Math.max(0, x0), xb = Math.min(W, Math.max(0, x1));
  if (yb <= ya || xb <= xa) return null;
  const 문 = Math.max(2, (x1 - x0) * SPACE_ROW);
  let 첫 = -1, 끝 = -1;
  for (let y = ya; y < yb; y++) {
    let n = 0;
    const o = y * W;
    for (let x = xa; x < xb; x++) if (v[o + x] < INK) n++;
    if (n > 문) { if (첫 < 0) 첫 = y; 끝 = y; }
  }
  return 첫 < 0 ? null : [첫, 끝];
}

/** `align.빈틈값` — 한 열의 이웃 글자 쌍마다 빈틈 값. 잴 수 없으면 null */
function 빈틈값(글, 상, 잉크) {
  if (!상.length) return [];
  const h = 중앙값(상.map(function (b) { return b[3] - b[1]; }));
  const out = [];
  for (let k = 0; k + 1 < 글.length; k++) {
    const a = 잉크[k], b = 잉크[k + 1];
    if (a === null || b === null || h <= 0) { out.push(null); continue; }
    let x = (b[0] - a[1]) / h;
    x -= 표값(SPACE_BEFORE, 띄움모양(글[k])) + 표값(SPACE_AFTER, 띄움모양(글[k + 1]));
    out.push(x);
  }
  return out;
}

/** `align.빈틈가르기` — 쪽의 빈틈을 둘로 가르는 문턱(오츠). 띄우지 말아야 하면 null */
function 빈틈가르기(값들) {
  const lo = SPACE_CLIP[0], hi = SPACE_CLIP[1];
  const v = Float64Array.from(값들, function (x) { return Math.min(Math.max(x, lo), hi); }).sort();
  const n = v.length;
  if (n < 10) return null;
  const 누적 = new Float64Array(n + 1);
  for (let i = 0; i < n; i++) 누적[i + 1] = 누적[i] + v[i];
  const m = 누적[n] / n;
  let 제곱 = 0.0;
  for (let i = 0; i < n; i++) 제곱 += (v[i] - m) * (v[i] - m);
  if (제곱 <= 0) return null;
  let 최고 = -1.0, 자리 = -1;
  for (let i = 1; i < n; i++) {
    if (v[i - 1] === v[i]) continue;
    const ma = 누적[i] / i, mb = (누적[n] - 누적[i]) / (n - i);
    const s = i * (n - i) * (ma - mb) * (ma - mb);
    if (s > 최고) { 최고 = s; 자리 = i; }
  }
  if (자리 < 0) return null;
  const η = 최고 / (n * 제곱), i = 자리;
  const 아래 = (i % 2) ? v[(i - 1) >> 1] : (v[i / 2 - 1] + v[i / 2]) / 2;
  const 위몫 = (n - i) / n;
  if (η < SPACE_ETA || 아래 >= SPACE_LOW || !(SPACE_FRAC[0] <= 위몫 && 위몫 <= SPACE_FRAC[1])) return null;
  return (v[i - 1] + v[i]) / 2;
}

/** `align.띄울자리` — 줄마다 [글자 뒤를 띄우는가]. 반환: {빈, 문턱, 값(대조용)} */
function 띄울자리(g, 줄들) {
  const 값 = 줄들.map(function (z) {
    return 빈틈값(z.글자, z.상자, z.상자.map(function (b) { return 잉크위아래(g, b); }));
  });
  const 모두 = [];
  값.forEach(function (열) { 열.forEach(function (x) { if (x !== null) 모두.push(x); }); });
  const t = 빈틈가르기(모두);
  const 빈 = 값.map(function (열, k) {
    const r = 열.map(function (x) { return t !== null && x !== null && x > t; });
    if (줄들[k].글자.length) r.push(false);
    return r;
  });
  return { 빈: 빈, 문턱: t, 값: 값 };
}

/**
 * `align.열마다읽기` — 열마다 가장 자신 있는 칸수로 읽는다(`쪽읽기` 의 앞 절반).
 * 열들[i] = {점수(로그 확신 평균), 글자, 확신} — 읽을 것이 없는 열은 null.
 */
/** `align._맞춤상자` — 행간이 넓은 쪽이면 모델에 넣을 상자를 칸 안 잉크 가운데의 글자 크기 정사각형으로(칸은 그대로) */
function 맞춤상자(g, boxes, geo) {
  const S = geo.맞춤;
  if (!S) return boxes;
  const 값 = g.값, W = g.너비, H = g.높이;
  return boxes.map(function (b) {
    const x0 = b[0], y0 = b[1], x1 = b[2], y1 = b[3];
    if (y1 - y0 <= S) return b;
    let a = -1, z = -1;
    const xa = Math.max(0, x0), xb = Math.min(W, x1);
    for (let y = Math.max(0, y0); y < Math.min(H, y1); y++) {
      const o = y * W;
      let 잉 = false;
      for (let x = xa; x < xb; x++) if (값[o + x] < INK) { 잉 = true; break; }
      if (잉) { if (a < 0) a = y; z = y + 1; }
    }
    if (a < 0 || z - a >= S) return b;
    const m = (a + z) / 2;
    const na = 반올림(Math.min(Math.max(m - S / 2, y0), y1 - S));
    return [x0, na, x1, 반올림(na + S)];
  });
}

// align._잉크몫 — 상자마다 잉크(INK 보다 어두운 화소)가 넓이에서 차지하는 몫이 BLANK_SKIP 이상인가
function 잉크몫칸(g, boxes) {
  const 값 = g.값, W = g.너비, H = g.높이;
  return boxes.map(function (b) {
    const x0 = Math.max(0, Math.trunc(b[0])), x1 = Math.min(W, Math.trunc(b[2]));
    const y0 = Math.max(0, Math.trunc(b[1])), y1 = Math.min(H, Math.trunc(b[3]));
    if (!(x1 > x0 && y1 > y0)) return 0 >= BLANK_SKIP;
    let n = 0;
    for (let y = y0; y < y1; y++) { const o = y * W; for (let x = x0; x < x1; x++) if (값[o + x] < INK) n++; }
    return n / ((x1 - x0) * (y1 - y0)) >= BLANK_SKIP;
  });
}

// align._고름점수 의 확신 부분 — 빈 칸을 뺀 평균 로그 확신(BLANK_INNER 면 글자 있는 첫 칸과 끝 칸 사이의 빈 칸만 뺌). 뺄 것이 없으면 m(그대로)
function 고름확신(logc, 잉크, o, m) {
  if (!잉크 || !o.개수) return m;
  const f = 잉크.slice(o.시작, o.시작 + o.개수);
  let a = -1, z = -1;
  for (let j = 0; j < f.length; j++) if (f[j]) { if (a < 0) a = j; z = j; }
  let s = 0, c = 0;
  for (let j = 0; j < f.length; j++) {
    const 센다 = f[j] || (BLANK_INNER && a >= 0 && (j < a || j > z));
    if (센다) { s += logc[o.시작 + j]; c++; }
  }
  return c ? s / c : m;
}

async function 열마다읽기(모델, geo, span) {
  if (span === undefined) span = 3;
  const 판 = 잉크판(geo);

  async function 읽어(g2) {
    const 그림자 = (CUT_LEARN && 모델.경계) ? await 경계프로파일(모델, g2) : null;
    const bp = 자를계획(g2, g2.est, span, false, 그림자);
    const 읽음 = await 모델.읽기(geo.그림, 맞춤상자(판, bp.상자, geo));
    const logc = new Float64Array(읽음.확신.length);
    for (let i = 0; i < logc.length; i++) logc[i] = Math.log(Math.max(읽음.확신[i], 1e-6));
    // align.BLANK_SKIP — 잉크 몫이 이 값 미만인 빈 칸(시의 띄어쓰기 칸)은 칸수를 고르는 평균 확신에서 뺀다(열 점수는 그대로)
    const 잉크칸 = (BLANK_SKIP !== null) ? 잉크몫칸(판, bp.상자) : null;
    return { bp: bp, 읽음: 읽음, logc: logc, 잉크칸: 잉크칸 };
  }

  // 한 열의 가장 자신 있는 칸수 → {고름: 고르는 점수, 열: 열 결과}. 칸수 후보가 없으면 null
  function 고르기(r, i) {
    const opts = r.bp.계획[i].filter(function (o) { return o.칸수 > 0; });
    if (!opts.length) return null;
    const pL = r.읽음.초, pV = r.읽음.중, pT = r.읽음.종, cf = r.읽음.확신, logc = r.logc;
    // ⚠ 파이썬 `max` 는 동점이면 먼저 나온 것 — 그래서 `>` (`>=` 아님)
    // 고르는 점수 = 평균 로그 확신 − CUT_COST_W × 비용 ÷ 칸수. ⚠ 열 점수(`가장자리다듬기` 가 씀)는 비용을 뺀 평균 로그 확신 그대로
    let best = null, bestv = -Infinity, bestm = NaN;
    for (let k = 0; k < opts.length; k++) {
      const o = opts[k];
      let s = 0;
      for (let j = 0; j < o.개수; j++) s += logc[o.시작 + j];
      const m = o.개수 ? s / o.개수 : NaN;
      const v = o.개수 ? 고름확신(logc, r.잉크칸, o, m) - CUT_COST_W * o.비용 / Math.max(1, o.개수) : NaN;
      if (v > bestv) { bestv = v; bestm = m; best = o; }
    }
    // 글자가 아닌 칸(작은 절 번호 · 광곽 가로줄)은 글자에서 뺀다 — 점수는 그대로
    const 글 = [], 확 = [], 상 = [];
    for (let j = 0; j < best.개수; j++) {
      const c = cf[best.시작 + j];
      const 자 = 모델.글자(pL[best.시작 + j], pV[best.시작 + j], pT[best.시작 + j]);
      const 빈 = BLANK_DROP.indexOf(자) >= 0 && r.잉크칸 && !r.잉크칸[best.시작 + j];
      if ((c < NOTCHAR_CONF || 빈) && NOTCHAR_KEEP.indexOf(자) < 0) {
        const m = 칸모양(판, best.상자들[j]);
        if (m[0] < NOTCHAR_WIDTH || m[1] >= NOTCHAR_ROW) continue;
      }
      글.push(자);
      확.push(c);
      상.push(best.상자들[j]);
    }
    return { 고름: bestv, 열: { 점수: bestm, 글자: 글, 확신: 확, 칸수: best.개수, 상자: 상 } };
  }

  const r = await 읽어(geo);
  const 고른 = r.bp.계획.map(function (_, i) { return 고르기(r, i); });
  let 상자수 = r.bp.상자.length;
  const 끝 = SPAN_ALIGN ? geo.끝맞춤 : null;
  const 바뀐 = new Set();                        // 끝맞춤 구간으로 바뀐 열(끝잇기가 건드리지 않음)
  if (끝) {
    // 끝을 맞춘 구간(`scan._끝맞추기`)으로도 읽어 고르는 점수가 더 높은 열만 바꾼다(`align.열마다읽기`)
    const g2 = Object.assign({}, geo, {
      spans: 끝,
      est: 끝.map(function (s) { return s === null ? 0 : Math.max(1, 반올림((s[1] - s[0]) / geo.pitch)); }),
    });
    const r2 = await 읽어(g2);
    상자수 += r2.bp.상자.length;
    끝.forEach(function (s, i) {
      if (s === null || 고른[i] === null) return;
      const 새 = 고르기(r2, i);
      if (새 !== null && 새.고름 > 고른[i].고름) { 고른[i] = 새; 바뀐.add(i); }
    });
  }
  if (TAIL_EXTEND) {
    // `align.끝잇기` — 일찍 끝난 열의 아래를 넓게 이어 다시 읽고, 원래 글 + 끝에 몇 자만 더 붙을 때 받음(열 점수 · 칸수는 그대로)
    const 빈줄 = TAIL_EXTEND[0], 거리 = TAIL_EXTEND[1], 최대 = TAIL_EXTEND[2], 확신 = TAIL_EXTEND[3], 백분위 = TAIL_EXTEND[4];
    // 여러 단이면 세로 범위가 겹치는 이웃 열끼리 한 단(가름줄을 넘지 않게 단마다 잼) — `align.끝잇기`
    let 무리 = [];
    if ((geo.단 || 1) >= 2) {
      let 앞 = null;
      geo.spans.forEach(function (s, i) {
        if (!s) return;
        if (무리.length && 앞[0] < s[1] && s[0] < 앞[1]) 무리[무리.length - 1].push(i);
        else 무리.push([i]);
        앞 = s;
      });
    } else {
      무리 = [geo.spans.map(function (s, i) { return s ? i : -1; }).filter(function (i) { return i >= 0; })];
    }
    const 새 = geo.spans.map(function () { return null; });
    무리.forEach(function (단열) {
      if (단열.length < 4) return;
      const 한계 = 자름(백분위np(단열.map(function (i) { return geo.spans[i][1]; }), 백분위));
      단열.forEach(function (i) {
        const s = geo.spans[i];
        if (고른[i] === null || 바뀐.has(i) || s[1] > 한계 - geo.pitch * 0.3) return;
        const x0 = geo.cols[i][0], x1 = geo.cols[i][1];
        const e = 이어잡기(열잉크(판, x0, x1), s[0], s[1], x1 - x0, s[0], 한계, geo.pitch, 빈줄, 거리);
        if (e[1] - s[1] >= geo.pitch * 0.3) 새[i] = [s[0], e[1]];
      });
    });
    {
      if (새.some(function (s) { return s; })) {
        const g3 = Object.assign({}, geo, {
          spans: 새,
          est: 새.map(function (s) { return s === null ? 0 : Math.max(1, 반올림((s[1] - s[0]) / geo.pitch)); }),
        });
        const r3 = await 읽어(g3);
        상자수 += r3.bp.상자.length;
        새.forEach(function (s, i) {
          if (!s) return;
          const x = 고르기(r3, i);
          if (x === null) return;
          const old = 고른[i].열, o = x.열, n = old.글자.length;
          const 더 = o.글자.slice(n), 더확 = o.확신.slice(n);
          if (o.글자.slice(0, n).join("|") === old.글자.join("|") && 더.length >= 1 && 더.length <= 최대 &&
              Math.min.apply(null, 더확) >= 확신 &&
              더.every(function (c) { return LONG_SPLIT_NO.indexOf(c) < 0 && PUNCT_DROP.indexOf(c) < 0; })) {
            고른[i] = { 고름: 고른[i].고름, 열: { 점수: old.점수, 글자: o.글자, 확신: o.확신, 칸수: old.칸수, 상자: o.상자 } };
          }
        });
      }
    }
  }
  const 열들 = 고른.map(function (x) { return x === null ? null : x.열; });
  if (HEADING) await 큰제목읽기(모델, geo, 열들, span);
  if (BUNJU) await 분주읽기(모델, geo, 열들);
  if (LONG_SPLIT) await 긴칸가르기(모델, geo, 열들);
  if (END_DROP) 끝칸떼기(열들);
  if (TAIL_LOW) 끝칸아래떼기(geo, 열들);
  return { 열들: 열들, 상자수: 상자수 };
}

let CUT_LEARN = true, CUT_MIX = 0.5, 경계폭 = 32, CUT_CLIP = 0.0, CUT_ROUND = 10000;   // align.CUT_LEARN · CUT_MIX · 경계검출.폭

/**
 * `경계검출.띠` — 열 [x0, x1) 를 쪽 높이째 잘라 가로 `경계폭` 으로 줄인 띠(BICUBIC, `오리기` 와 같은 두 패스).
 * 반환: {값: Float32Array(높이 × 경계폭), 높이, 배율}
 */
function 경계띠(g, x0, x1) {
  const W = g.너비, H = g.높이, v = g.값;
  x0 = Math.max(0, 자름(x0)); x1 = Math.min(W, 자름(x1));
  const cw = Math.max(1, x1 - x0), s = 경계폭 / cw;
  const h = Math.max(8, 반올림(H * s));
  const src = new Uint8Array(cw * H);
  for (let y = 0; y < H; y++) {
    const so = y * W + x0, to = y * cw;
    for (let x = 0; x < cw; x++) src[to + x] = v[so + x];
  }
  const px = 줄이기8(src, cw, H, 경계폭, h);           // Pillow BICUBIC 과 픽셀까지 같게
  const out = new Float32Array(h * 경계폭);
  for (let k = 0; k < out.length; k++) out[k] = (px[k] / 255 - 0.5) / 0.5;
  return { 값: out, 높이: h, 배율: s };
}

/**
 * `align.경계프로파일` — 열마다 자르기에 쓸 그림자 = (1 − 섞기) × 잉크 그림자 + 섞기 × (1 − 경계 확률) × 잉크 크기.
 * 경계 확률은 띠 줄마다 → 쪽 높이로 선형 보간(`np.interp` — 끝은 끝값).
 */
async function 경계프로파일(모델, geo) {
  const out = [];
  for (let i = 0; i < geo.crop_cols.length; i++) {
    const sm = geo.sm[i], sp = geo.spans[i];
    if (!sp) { out.push(sm); continue; }
    const p = await 모델.경계(geo.그림, geo.crop_cols[i][0], geo.crop_cols[i][1]);
    let 크기 = 1.0;
    if (sp[1] > sp[0]) {
      let mx = -Infinity;
      for (let y = sp[0]; y < Math.min(sp[1], sm.length); y++) if (sm[y] > mx) mx = sm[y];
      크기 = Math.max(1.0, mx);
    }
    const r = new Float64Array(sm.length);
    // ⚠ 경계 확률을 [CUT_CLIP, 1 − CUT_CLIP] 로 — 빈 곳 · 포화된 곳을 정확히 평평하게(계산 잡음이 자를 후보에 닿지 않게)
    const lo = CUT_CLIP, hi = 1 - CUT_CLIP;
    for (let y = 0; y < sm.length; y++) {
      const c = p[y] < lo ? lo : (p[y] > hi ? hi : p[y]);
      const q = 반올림(c * CUT_ROUND) / CUT_ROUND;        // np.round 와 같은 은행가 반올림
      r[y] = (1 - CUT_MIX) * sm[y] + CUT_MIX * (1 - q) * 크기;
    }
    out.push(r);
  }
  return out;
}

let HEADING = true, HEADING_LOW = 0.25, HEADING_GAIN = 0.10, HEADING_CONF = 0.5, HEADING_INK = 0.15;   // align.py 와 같은 값
let HEADING_K = [2, 3, 4, 5, 6], HEADING_H = [1.5, 1.7, 1.9, 2.1];

/** `align._잉크범위` — [y0, y1) 의 처음 잉크 덩어리. `틈`(px) 넘게 비면 끊음. 없으면 null */
function 잉크범위(prof, y0, y1, 틈) {
  const 끝자리 = Math.min(y1, prof.length);          // 파이썬 prof[y0:y1] 은 길이에서 멈춤
  if (끝자리 - y0 <= 0) return null;
  let mx = -Infinity;
  for (let y = y0; y < 끝자리; y++) if (prof[y] > mx) mx = prof[y];
  if (!(mx > 0)) return null;
  const 문 = mx * HEADING_INK;
  let 첫 = -1, 끝 = -1;
  for (let t = 0; t < 끝자리 - y0; t++) {
    if (!(prof[y0 + t] > 문)) continue;
    if (첫 < 0) { 첫 = t; 끝 = t; continue; }
    if (틈 !== undefined && t - 끝 > 틈) break;
    끝 = t;
  }
  return 첫 < 0 ? null : [y0 + 첫, y0 + 끝 + 1];
}

/** `align._구간읽기` — 열 i 의 [y0, y1) 만 따로 나눠 읽기. {합, n, 글, 확} · 못 읽으면 null */
async function 구간읽기(모델, geo, i, y0, y1, span) {
  const x0 = geo.crop_cols[i][0], x1 = geo.crop_cols[i][1], sm = geo.sm[i];
  const r = (y1 - y0 >= geo.pitch * 0.6) ? 잉크범위(sm, y0, y1, geo.pitch * 1.5) : null;
  if (r === null || r[1] - r[0] < geo.pitch * 0.6) return { 합: 0.0, n: 0, 글: [], 확: [], 상: [] };
  y0 = r[0]; y1 = r[1];
  const cands = 자를후보(sm, y0, y1, geo.pitch);
  const est = Math.max(1, 반올림((y1 - y0) / geo.pitch));
  let best = null;
  for (let n = Math.max(1, est - span); n <= est + span; n++) {
    let cuts = 열가르기(sm, y0, y1, n, cands).자리;
    if (!cuts) {                       // 골짜기가 모자라면 고르게 — 파이썬과 같게
      cuts = [];
      for (let k = 0; k <= n; k++) cuts.push(자름(y0 + (y1 - y0) * k / n));
    }
    const bx = [];
    for (let k = 0; k + 1 < cuts.length; k++) bx.push([x0, cuts[k], x1, cuts[k + 1]]);
    const 읽 = await 모델.읽기(geo.그림, bx);
    let s = 0;
    for (let j = 0; j < bx.length; j++) s += Math.log(Math.max(읽.확신[j], 1e-6));
    if (best === null || s / bx.length > best.합 / best.n) {
      const 글 = [];
      for (let j = 0; j < n; j++) 글.push(모델.글자(읽.초[j], 읽.중[j], 읽.종[j]));
      best = { 합: s, n: n, 글: 글, 확: Array.from(읽.확신), 상: bx };
    }
  }
  return best;
}

/**
 * `align.큰제목읽기` — 두 열에 걸친 큰 활자 편 제목을 넓은 칸으로 다시 읽기. 열들을 제자리에서 고침
 * ⚠ 차례: 큰 제목 → 오른쪽 열 나머지 → 왼쪽 열 나머지. 열 점수는 그대로(가장자리다듬기 판단을 안 바꾸려고)
 */
async function 큰제목읽기(모델, geo, 열들, span) {
  const 점 = [];
  열들.forEach(function (o) { if (o !== null) 점.push(o.점수); });
  if (점.length < 5) return;
  const 가운데 = 중앙값(점);
  const sp = geo.spans, cc = geo.crop_cols;
  let i = 0;
  while (i + 1 < 열들.length) {
    const a = 열들[i], b = 열들[i + 1];
    if (a === null || b === null || !sp[i] || !sp[i + 1] ||
        a.점수 > 가운데 - HEADING_LOW || b.점수 > 가운데 - HEADING_LOW) { i++; continue; }
    const X0 = Math.min(cc[i][0], cc[i + 1][0]), X1 = Math.max(cc[i][1], cc[i + 1][1]);
    const 바닥 = Math.max(sp[i][1], sp[i + 1][1]);
    const 합쳐 = new Float64Array(geo.sm[i].length);
    for (let y = 0; y < 합쳐.length; y++) 합쳐[y] = geo.sm[i][y] + geo.sm[i + 1][y];
    const r = 잉크범위(합쳐, Math.min(sp[i][0], sp[i + 1][0]), 바닥);
    if (r === null) { i++; continue; }
    const y0 = r[0];
    const 옛 = (a.점수 * a.칸수 + b.점수 * b.칸수) / Math.max(1, a.칸수 + b.칸수);
    let 최고 = null;
    for (let ki = 0; ki < HEADING_K.length; ki++) {
      const k = HEADING_K[ki];
      for (let hi = 0; hi < HEADING_H.length; hi++) {
        const h = geo.xpitch * HEADING_H[hi];
        const y1 = 자름(y0 + k * h);
        if (y1 >= 바닥) continue;
        const cuts = 열가르기(합쳐, y0, y1, k, 자를후보(합쳐, y0, y1, h)).자리;
        if (!cuts) continue;
        const bx = [];
        for (let j = 0; j + 1 < cuts.length; j++) bx.push([X0, cuts[j], X1, cuts[j + 1]]);
        const 읽 = await 모델.읽기(geo.그림, bx);
        const 제 = [];
        for (let j = 0; j < k; j++) 제.push(모델.글자(읽.초[j], 읽.중[j], 읽.종[j]));
        if (제.some(function (x) { return NOTCHAR_KEEP.indexOf(x) >= 0; })) continue;   // 광곽 세로줄
        let 합 = 0;
        for (let j = 0; j < k; j++) 합 += Math.log(Math.max(읽.확신[j], 1e-6));
        if (합 / k < Math.log(HEADING_CONF)) continue;              // 본문 글자 둘을 큰 글자 하나로
        const ra = await 구간읽기(모델, geo, i, y1, sp[i][1], span);
        const rb = await 구간읽기(모델, geo, i + 1, y1, sp[i + 1][1], span);
        if (ra === null || rb === null) continue;
        const v = (합 + ra.합 + rb.합) / (k + ra.n + rb.n);
        if (최고 === null || v > 최고.v) {
          최고 = { v: v, 글: 제.concat(ra.글), 확: Array.from(읽.확신).concat(ra.확), 글2: rb.글, 확2: rb.확,
                  상: bx.concat(ra.상), 상2: rb.상 };
        }
      }
    }
    if (최고 !== null && 최고.v > 옛 + HEADING_GAIN) {
      열들[i] = { 점수: a.점수, 글자: 최고.글, 확신: 최고.확, 칸수: a.칸수, 상자: 최고.상 };
      열들[i + 1] = { 점수: b.점수, 글자: 최고.글2, 확신: 최고.확2, 칸수: b.칸수, 상자: 최고.상2 };
      i += 2;
    } else {
      i++;
    }
  }
}

let BUNJU = true, BUNJU_GAIN = 0.15, BUNJU_CONF = 0.5, BUNJU_H = [0.45, 0.55, 0.7, 0.85, 1.0];   // align.BUNJU …
let BUNJU_MINC = 2, BUNJU_BAR = 0.25;                                                      // align.BUNJU_MINC · BUNJU_BAR
let BUNJU_BAND = 0.25, BUNJU_WIDE = 1.25, BUNJU_MID = 0.3, BUNJU_GAP = 3, BUNJU_SIDE = 0.3, BUNJU_MIN = 0.6;   // scan.BUNJU_*

/** `scan._가름자리` — occ 의 [m0, m1) 안 빈틈(BUNJU_GAP 넘는) 중 cx 에 가장 가까운 것의 가운데. 없으면 null */
function 가름자리(occ, m0, m1, cx) {
  let best = null, x = m0;
  while (x < m1) {
    if (occ[x]) { x++; continue; }
    let e = x;
    while (e < m1 && !occ[e]) e++;
    if (e - x >= BUNJU_GAP) {
      const c = (x + e) / 2;
      if (best === null || Math.abs(c - cx) < Math.abs(best - cx)) best = c;
    }
    x = e;
  }
  return best;
}

/** `scan.분주후보` — 열 i 의 글자 구간 sp 에서 분주처럼 보이는 [[y0, y1, 왼끝, 가름 x, 오른끝]] */
function 분주후보(g, cols, i, sp, pitch) {
  const c0 = cols[i][0], c1 = cols[i][1], w = c1 - c0;
  if (w < 8 || !sp) return [];
  const cx = (c0 + c1) / 2;
  let lo = cx - w * BUNJU_WIDE, hi = cx + w * BUNJU_WIDE;
  [i - 1, i + 1].forEach(function (j) {          // 이웃 열과의 가운데를 넘지 않게
    if (j < 0 || j >= cols.length) return;
    const n = (cols[j][0] + cols[j][1]) / 2;
    if (Math.abs(n - cx) < 1) return;
    if (n > cx) hi = Math.min(hi, (cx + n) / 2); else lo = Math.max(lo, (cx + n) / 2);
  });
  lo = 자름(Math.max(0, lo)); hi = 자름(Math.min(g.너비, hi));
  const y0 = sp[0], y1 = sp[1], 줄수 = y1 - y0, 폭 = hi - lo, W = g.너비, v = g.값;
  if (폭 <= 0 || 줄수 <= 0) return [];
  const c = cx - lo;
  const m0 = 자름(Math.max(1, c - w * BUNJU_MID)), m1 = 자름(Math.min(폭 - 1, c + w * BUNJU_MID));
  if (m1 - m0 < BUNJU_GAP) return [];
  const h = Math.max(2, 자름(pitch * BUNJU_BAND));
  const 상태 = [], 가름 = [];
  for (let y = 0; y < 줄수; y += h) {
    const occ = new Uint8Array(폭);
    let 있 = false;
    for (let yy = y; yy < Math.min(y + h, 줄수); yy++) {
      const o = (y0 + yy) * W + lo;
      for (let x = 0; x < 폭; x++) if (v[o + x] < INK) { occ[x] = 1; 있 = true; }
    }
    if (!있) { 상태.push(0); 가름.push(null); continue; }
    const x = 가름자리(occ, m0, m1, c);
    if (x === null) { 상태.push(-1); 가름.push(null); continue; }
    const xi = 자름(x);
    let 왼첫 = -1, 오끝 = -1;
    for (let q = 0; q < xi; q++) if (occ[q]) { 왼첫 = q; break; }
    for (let q = 폭 - 1; q > xi; q--) if (occ[q]) { 오끝 = q - (xi + 1); break; }
    const wl = 왼첫 >= 0 ? x - 왼첫 : 0, wr = 오끝 >= 0 ? 오끝 + 1 : 0;
    const ok = wl >= w * BUNJU_SIDE && wr >= w * BUNJU_SIDE;
    상태.push(ok ? 1 : 0); 가름.push(ok ? x : null);
  }
  const out = [];
  let k = 0;
  while (k < 상태.length) {
    if (상태[k] !== 1) { k++; continue; }
    let e = k, n1 = 0;
    while (e < 상태.length && 상태[e] !== -1) { if (상태[e] === 1) n1++; e++; }
    while (e > k && 상태[e - 1] === 0) e--;
    if (n1 >= 2 && (e - k) * h >= pitch * BUNJU_MIN) {
      const xs = 가름.slice(k, e).filter(function (t) { return t !== null; });
      out.push([y0 + k * h, y0 + Math.min(e * h, 줄수), lo, 반올림(lo + 중앙값(xs)), hi]);
    }
    k = Math.max(e, k + 1);
  }
  return out;
}

/** `align._줄읽기` — [x0, x1) × [y0, y1) 을 한 줄로 보고 칸 수를 모델 확신으로 골라 읽음. {합, 글, 확, 상} · 못 읽으면 null */
async function 줄읽기(모델, geo, x0, x1, y0, y1) {
  const g = 잉크판(geo), W = g.너비, v = g.값;
  const prof = new Float64Array(g.높이);
  for (let y = 0; y < g.높이; y++) {
    let s = 0;
    const o = y * W;
    for (let x = x0; x < x1; x++) if (v[o + x] < INK) s++;
    prof[y] = s;
  }
  const sm = 고르기(prof, Math.max(2.0, geo.pitch / 9));
  const r = 잉크범위(sm, y0, y1);
  if (r === null || r[1] - r[0] < geo.pitch * 0.3) return null;
  const a = r[0], b = r[1];
  let 최고 = null;
  const 후보 = [], 상자들 = [];
  for (let hi = 0; hi < BUNJU_H.length; hi++) {
    const h = geo.pitch * BUNJU_H[hi];
    const n = Math.max(1, 반올림((b - a) / h));
    let cuts = 열가르기(sm, a, b, n, 자를후보(sm, a, b, h)).자리;
    if (!cuts) {
      cuts = [];
      for (let k = 0; k <= n; k++) cuts.push(자름(a + (b - a) * k / n));
    }
    const bx = [];
    for (let k = 0; k + 1 < cuts.length; k++) bx.push([x0, cuts[k], x1, cuts[k + 1]]);
    후보.push({ n, bx, 시작: 상자들.length });
    상자들.push(...bx);
  }
  const 전체 = await 모델.읽기(geo.그림, 상자들);
  for (const { n, bx, 시작 } of 후보) {
    const 읽 = {};
    for (const 이름 of ['초', '중', '종', '확신']) 읽[이름] = 전체[이름].slice(시작, 시작 + bx.length);
    let s = 0;
    for (let j = 0; j < bx.length; j++) s += Math.log(Math.max(읽.확신[j], 1e-6));
    if (최고 === null || s / bx.length > 최고.합 / 최고.글.length) {
      const 글 = [];
      for (let j = 0; j < n; j++) 글.push(모델.글자(읽.초[j], 읽.중[j], 읽.종[j]));
      최고 = { 합: s, 글: 글, 확: Array.from(읽.확신), 상: bx };
    }
  }
  return 최고;
}

/**
 * `align.분주읽기` — 열 안의 두 줄(분주 · 협주)을 오른쪽 줄 → 왼쪽 줄로 갈라 읽어 보고 모델이 뚜렷이 자신 있을 때만 바꿈.
 * 열들을 제자리에서 고침 · 점수 · 칸수는 그대로
 */
let TAIL_EXTEND = null;   // align.TAIL_EXTEND [빈줄, 거리, 최대, 확신, 백분위] — 설정 `끝잇기`(없으면 끔)
let END_DROP = null;   // align.END_DROP [문턱, 글자들] — 설정 `끝칸뺌`(없으면 끔)
/** `align.끝칸떼기` — 열 첫 · 끝 칸이 확신 < 문턱이고 글자들 중 하나면 뺌(앞 · 뒤 두 번까지). 열들을 제자리에서 고침 */
function 끝칸떼기(열들) {
  const 문턱 = END_DROP[0], 글자들 = END_DROP[1];
  for (let i = 0; i < 열들.length; i++) {
    const o = 열들[i];
    if (o === null) continue;
    const 글 = o.글자.slice(), 확 = o.확신.slice(), 상 = o.상자.slice();
    for (let k = 0; k < 2; k++) {
      if (글.length > 1 && 확[확.length - 1] < 문턱 && 글자들.indexOf(글[글.length - 1]) >= 0) { 글.pop(); 확.pop(); 상.pop(); }
      if (글.length > 1 && 확[0] < 문턱 && 글자들.indexOf(글[0]) >= 0) { 글.shift(); 확.shift(); 상.shift(); }
    }
    열들[i] = { 점수: o.점수, 글자: 글, 확신: 확, 칸수: o.칸수, 상자: 상 };
  }
}
let TAIL_LOW = null;   // align.TAIL_LOW [자간, 문턱] — 설정 `끝칸아래뺌`(없으면 끔)
/** `align.끝칸아래떼기` — 열 끝 칸이 열 끝들의 75백분위(numpy 선형)보다 자간 넘게 아래이고 확신 < 문턱이면 뺌(본문 밑 쪽 번호) */
function 끝칸아래떼기(geo, 열들) {
  const 자간 = TAIL_LOW[0], 문턱 = TAIL_LOW[1];
  const 끝들 = [];
  for (const o of 열들) if (o !== null && o.상자.length) 끝들.push(o.상자[o.상자.length - 1][3]);
  if (끝들.length < 4) return;
  끝들.sort(function (a, b) { return a - b; });
  const 자리 = (끝들.length - 1) * 0.75, lo = Math.floor(자리), hi = Math.ceil(자리);
  const 기준 = 끝들[lo] + (끝들[hi] - 끝들[lo]) * (자리 - lo);
  for (let i = 0; i < 열들.length; i++) {
    const o = 열들[i];
    if (o === null || o.글자.length < 2) continue;
    if (o.상자[o.상자.length - 1][3] - 기준 > 자간 * geo.pitch && o.확신[o.확신.length - 1] < 문턱)
      열들[i] = { 점수: o.점수, 글자: o.글자.slice(0, -1), 확신: o.확신.slice(0, -1), 칸수: o.칸수, 상자: o.상자.slice(0, -1) };
  }
}
let LONG_SPLIT = null;   // align.LONG_SPLIT [높이, 확신, 자간몫, 시작, 끝, 끝높이, 끝확신, 끝자간몫, 끝늘림, 첫반] — 설정 `긴칸가르기`(없으면 끔)
const LONG_SPLIT_NO = ["ㅣ", "○", "ㅅ", "々", ",", "."];   // align.LONG_SPLIT_NO — 이 글자는 안 가름
/** `align.긴칸가르기` — 유난히 긴 칸을 가장 옅은 줄에서 갈라 읽어 두 쪽 다 자신 있으면 두 글자로. 열들을 제자리에서 고침 */
async function 긴칸가르기(모델, geo, 열들) {
  const 높이 = LONG_SPLIT[0], 확신 = LONG_SPLIT[1], 자간몫 = LONG_SPLIT[2], 시작 = LONG_SPLIT[3], 끝 = LONG_SPLIT[4];
  const 끝높이 = LONG_SPLIT.length > 5 ? LONG_SPLIT[5] : 높이, 끝확신 = LONG_SPLIT.length > 6 ? LONG_SPLIT[6] : 확신;
  const 끝자간몫 = LONG_SPLIT.length > 7 ? LONG_SPLIT[7] : 자간몫, 끝늘림 = LONG_SPLIT.length > 8 && !!LONG_SPLIT[8];
  const 첫반 = LONG_SPLIT.length > 9 ? LONG_SPLIT[9] : 0;
  const g = 잉크판(geo), H = g.높이;
  for (let i = 0; i < 열들.length; i++) {
    const o = 열들[i];
    if (o === null || o.상자.length < 3) continue;
    const hs = o.상자.map(function (b) { return b[3] - b[1]; });
    const mid = 중앙값(hs), sm = geo.sm[i];
    const 시험 = [], 읽을 = [], 자리 = [];
    for (let k = 0; k < hs.length; k++) {
      const 가 = k === 0 || k === hs.length - 1, hh = 가 ? 끝높이 : 높이, cc = 가 ? 끝확신 : 확신, pp = 가 ? 끝자간몫 : 자간몫;
      if (hs[k] < hh * mid || hs[k] < pp * geo.pitch || LONG_SPLIT_NO.indexOf(o.글자[k]) >= 0) continue;
      const b = o.상자[k], y0 = b[1], y1 = b[3];
      const a = 자름(y0 + 시작 * (y1 - y0)), e = 자름(y0 + 끝 * (y1 - y0));
      if (e - a < 2) continue;
      let y = a, 옅 = Infinity, 멀 = Infinity;
      for (let yy = a; yy < e; yy++) {            // 가장 옅은 줄 — 같으면 칸 가운데에 가까운 쪽
        const v = sm[yy], d = Math.abs(yy - (y0 + y1) / 2);
        if (v < 옅 || (v === 옅 && d < 멀)) { y = yy; 옅 = v; 멀 = d; }
      }
      if (k === 0 && Math.min(y - y0, y1 - y) < 첫반 * mid) continue;
      시험.push([b[0], y0, b[2], y], [b[0], y, b[2], y1]);
      if (가 && 끝늘림 && k === hs.length - 1) 읽을.push([b[0], y0, b[2], y], [b[0], y, b[2], Math.min(H, Math.trunc(Math.max(y1, y + mid)))]);   // 끝 칸 — 아래 반을 가운데 높이까지
      else if (가 && 끝늘림) 읽을.push([b[0], Math.max(0, Math.trunc(Math.min(y0, y - mid))), b[2], y], [b[0], y, b[2], y1]);   // 첫 칸 — 위 반
      else 읽을.push([b[0], y0, b[2], y], [b[0], y, b[2], y1]);
      자리.push([k, cc]);
    }
    if (!시험.length) continue;
    const 읽 = await 모델.읽기(geo.그림, 맞춤상자(g, 읽을, geo));
    const 글 = o.글자.slice(), 확 = o.확신.slice(), 상 = o.상자.slice();
    for (let q = 자리.length - 1; q >= 0; q--) {
      const k = 자리[q][0], cc = 자리[q][1], c1 = 읽.확신[2 * q], c2 = 읽.확신[2 * q + 1];
      const l1 = 모델.글자(읽.초[2 * q], 읽.중[2 * q], 읽.종[2 * q]), l2 = 모델.글자(읽.초[2 * q + 1], 읽.중[2 * q + 1], 읽.종[2 * q + 1]);
      if (Math.min(c1, c2) >= cc && LONG_SPLIT_NO.indexOf(l1) < 0 && LONG_SPLIT_NO.indexOf(l2) < 0) {
        글.splice(k, 1, l1, l2); 확.splice(k, 1, c1, c2); 상.splice(k, 1, 시험[2 * q], 시험[2 * q + 1]);
      }
    }
    열들[i] = { 점수: o.점수, 글자: 글, 확신: 확, 칸수: o.칸수, 상자: 상 };
  }
}

async function 분주읽기(모델, geo, 열들) {
  const g = 잉크판(geo);
  for (let i = 0; i < 열들.length; i++) {
    if (열들[i] === null || !geo.spans[i]) continue;
    const 후보 = 분주후보(g, geo.cols, i, geo.spans[i], geo.pitch);
    for (let t = 0; t < 후보.length; t++) {
      const y0 = 후보[t][0], y1 = 후보[t][1], lo = 후보[t][2], cx = 후보[t][3], hi = 후보[t][4];
      const o = 열들[i];
      const 안 = [];
      o.상자.forEach(function (b, j) { const m = (b[1] + b[3]) / 2; if (y0 <= m && m < y1) 안.push(j); });
      if (!안.length) continue;
      const Y0 = Math.min(y0, o.상자[안[0]][1]), Y1 = Math.max(y1, o.상자[안[안.length - 1]][3]);
      let 옛 = 0;
      안.forEach(function (j) { 옛 += Math.log(Math.max(o.확신[j], 1e-6)); });
      옛 /= 안.length;
      // 새 로그 확신 평균은 최대 0. 교체 불가능한 후보만 생략하며 경계는 남긴다(align.py).
      if (옛 + BUNJU_GAIN > 1e-12) continue;
      const 오 = await 줄읽기(모델, geo, cx, hi, Y0, Y1);
      const 왼 = await 줄읽기(모델, geo, lo, cx, Y0, Y1);
      if (오 === null || 왼 === null) continue;
      const 글 = 오.글.concat(왼.글), n = 글.length;
      if (안.length < BUNJU_MINC || Math.min(오.글.length, 왼.글.length) < BUNJU_MINC ||
          글.filter(function (c) { return c === "ㅣ"; }).length > n * BUNJU_BAR) continue;
      const 새 = (오.합 + 왼.합) / n;
      if (새 <= 옛 + BUNJU_GAIN || 새 < Math.log(BUNJU_CONF)) continue;
      const a = 안[0], b = 안[안.length - 1] + 1;
      열들[i] = { 점수: o.점수, 글자: o.글자.slice(0, a).concat(글, o.글자.slice(b)),
                 확신: o.확신.slice(0, a).concat(오.확, 왼.확, o.확신.slice(b)), 칸수: o.칸수,
                 상자: o.상자.slice(0, a).concat(오.상, 왼.상, o.상자.slice(b)) };
    }
  }
}

let EDGE_DROP = 0.3, EDGE_MAX = 3, EDGE_OVERLAP = 0.6, EDGE_DROP_IN = 0.7;   // align.py 와 같은 값
let EDGE_BAR_RUN = 5;  // align.EDGE_BAR_RUN — 끝 열에 `ㅣ` 가 이만큼 넘게 연달아면 뗌 (null = 끔)
let EDGE_BAR_LIKE = ["\u110b\u1175"];  // align.EDGE_BAR_LIKE — 그 셈에서 `ㅣ` 와 함께 셀 글자(첫가끝 꼴) · 설정 `가장자리막대줄섞음`
let EDGE_SHORT = 2;   // align.EDGE_SHORT — 짧은 끝 열(쪽 번호 조각)은 안쪽 열이 뗄 열이면 함께 뗌 · 설정 `끝열짧음` (null = 끔)
let EDGE_BAR = 0.5;   // align.EDGE_BAR — 끝 열이 이 몫 넘게 `ㅣ` 면 광곽 세로줄로 보고 뗌 (null = 끔)
let EDGE_GUIDE = 0.3;  // align.EDGE_GUIDE — 세로줄 너머 떼일 열들이 본문 같으면(확신 · 간격 자간 ±이 몫) 안 뗌 — 계선 판 (null = 끔)
let CUT_COST_W = 1.0;        // align.CUT_COST_W — 열의 칸수를 고르는 점수 = 평균 로그 확신 − 이 무게 × 자르기 비용 ÷ 칸수 (0 = 확신만)
let BLANK_DROP = [];   // align.BLANK_DROP — 빈 칸(잉크 몫 < BLANK_SKIP)을 이 글자로 읽으면 확신과 상관없이 '글자 아닌 칸' · 설정 `빈칸글자뺌`
let BLANK_SKIP = null, BLANK_INNER = false;   // align.BLANK_SKIP · BLANK_INNER — 칸수를 고를 때 빈 칸(잉크 몫 < BLANK_SKIP)을 평균 확신에서 뺌(null = 끔)
let EDGE_GUIDE_CHAIN = true;   // align.EDGE_GUIDE_CHAIN — 세로줄 너머로 뗄 열 가운데 안쪽에서부터 본문 같은 열이 이어지는 만큼은 안 뗌
let EDGE_GUIDE_ONE = 0.8;      // align.EDGE_GUIDE_ONE — 세로줄 너머 **한 열만** 떼일 때도 본문 같은 꽉 찬 열이면 안 뗌(글자 수 ≥ 안쪽 열 중앙값 × 이 몫) (null = 끔)
let EDGE_GUIDE_ONE_MIN = 12;  // align.EDGE_GUIDE_ONE_MIN — 안쪽 열 4개 이상 · 글자 수 중앙값이 이 이상인 본문 쪽에서만
let NOTCHAR_CONF = 0.5, NOTCHAR_WIDTH = 0.5, NOTCHAR_ROW = 0.9, NOTCHAR_KEEP = ["ㅣ"];   // align.py 와 같은 값

/**
 * `align.가장자리다듬기` — 쪽 양 끝 열을 모델 확신도로 가림. 남길 열 번호를 차례대로.
 * ① 겹친 이웃(가운데가 자간×겹침 안)은 점수 높은 쪽만 — 같으면 앞의 것
 * ② 끝 쪽 이웃 사이에 광곽 세로줄이 있으면 가장 안쪽 줄 너머를 떼고, 그쪽 문턱은 안δ
 * ③ 끝에서부터, 가운데 열 중앙값보다 로그 확신이 문턱 넘게 낮은 열을 한쪽에 `최대` 개까지.
 *   읽은 열(빈 열 빼고)이 `EDGE_FEW` 이하면 확신으로는 안 뗌
 */
let EDGE_MEDIAN = 0.6, EDGE_MEDIAN_LOW = 0.15, EDGE_MEDIAN_OPEN = 0.05;   // align.EDGE_MEDIAN · EDGE_MEDIAN_LOW · EDGE_MEDIAN_OPEN — 설정 `끝열보호` [몫, 낮은칸, 열린쪽낮은칸]
let EDGE_FEW = 4;   // align.EDGE_FEW — 설정 `끝열적음` (null = 빈 열까지 셈)

function 가장자리다듬기(geo, 열들, δ, 최대, 겹침, 안δ) {
  if (δ === undefined) δ = EDGE_DROP;
  if (최대 === undefined) 최대 = EDGE_MAX;
  if (겹침 === undefined) 겹침 = EDGE_OVERLAP;
  if (안δ === undefined) 안δ = EDGE_DROP_IN;
  const 점 = function (i) { return 열들[i] === null ? -9.0 : 열들[i].점수; };
  // EDGE_MEDIAN — 본문만큼 길고(글자 수 ≥ 열 중앙값 × 몫) 낮은 칸(확신 < 0.5)이 적은 열은 확신으로 떼지 않음:
  //   바로 바깥 이웃(j)이 'ㅣ' 막대 열이면 EDGE_MEDIAN_LOW, 없거나 빈 열이면 EDGE_MEDIAN_OPEN 까지(판심 글씨 열은 안 걸리게)
  let 보호 = function () { return false; };
  if (EDGE_MEDIAN) {
    const 길이 = 열들.filter(function (o) { return o !== null; }).map(function (o) { return o.글자.length; })
      .sort(function (a, b) { return a - b; });
    const 긴열 = (길이.length ? 길이[길이.length >> 1] : 0) * EDGE_MEDIAN;
    보호 = function (i, j) {
      const o = 열들[i];
      if (o === null || !o.확신.length || o.글자.length < 긴열) return false;
      let 낮 = 0;
      for (const c of o.확신) if (c < 0.5) 낮++;
      낮 /= o.확신.length;
      const 안 = j >= 0 && j < 열들.length;
      if (안 && 막대(j)) return 낮 <= EDGE_MEDIAN_LOW;
      if (EDGE_MEDIAN_OPEN !== null && !(안 && 열들[j] !== null)) return 낮 <= EDGE_MEDIAN_OPEN;
      return false;
    };
  }
  const 가 = function (i) { return (geo.cols[i][0] + geo.cols[i][1]) / 2; };
  const 남 = [];
  for (let i = 0; i < 열들.length; i++) 남.push(i);
  let k = 0;
  while (k < 남.length - 1) {
    const a = 남[k], b = 남[k + 1];
    if (Math.abs(가(a) - 가(b)) < geo.xpitch * 겹침) 남.splice(점(a) >= 점(b) ? k + 1 : k, 1);
    else k++;
  }
  const 안 = [];
  for (let t = 2; t < 남.length - 2; t++) if (열들[남[t]] !== null) 안.push(열들[남[t]].점수);
  const 기준 = 안.length ? 중앙값(안) : -1.0;

  // 광곽 세로줄 — 양쪽마다 가장 안쪽 줄을 찾아 그 너머를 뗀다
  const 속 = [];
  for (let t = 2; t < 남.length - 2; t++) if (geo.spans[남[t]]) 속.push(geo.spans[남[t]]);
  let d앞 = δ, d뒤 = δ;
  if (속.length && 남.length > 4) {
    let T = Infinity, B = -Infinity;
    속.forEach(function (s) { T = Math.min(T, s[0]); B = Math.max(B, s[1]); });
    const 줄 = function (i, j) { return 세로줄있나(잉크판(geo), 가(i), 가(j), T, B); };
    // 계선 판 — 떼일 열들이 본문 같으면(절반 이상 확신 ≥ 기준 − δ · 안쪽 열까지 자간 간격) 안 뗌
    const 본문같음 = function (떼일, 안쪽) {
      if (EDGE_GUIDE === null) return false;
      if (떼일.length < 2) {   // 한 열만이면 떼되(여백 장 제목), `EDGE_GUIDE_ONE` 이면 꽉 찬 본문 열은 살림
        if (EDGE_GUIDE_ONE === null || !떼일.length || 열들[떼일[0]] === null) return false;
        const o = 열들[떼일[0]];
        const 안길이 = [];
        for (let t = 2; t < 남.length - 2; t++) if (열들[남[t]] !== null) 안길이.push(열들[남[t]].글자.length);
        if (안길이.length < 4) return false;
        const 중 = 중앙값(안길이);
        if (중 < EDGE_GUIDE_ONE_MIN || o.글자.length < EDGE_GUIDE_ONE * 중 || o.점수 < 기준 - δ) return false;
        return Math.abs(Math.abs(가(떼일[0]) - 가(안쪽)) - geo.xpitch) <= geo.xpitch * EDGE_GUIDE;
      }
      let 좋음 = 0;
      for (const i of 떼일) if (열들[i] !== null && 열들[i].점수 >= 기준 - δ) 좋음++;
      const 잇 = 떼일.concat([안쪽]);
      for (let k = 0; k + 1 < 잇.length; k++) {
        if (Math.abs(Math.abs(가(잇[k]) - 가(잇[k + 1])) - geo.xpitch) > geo.xpitch * EDGE_GUIDE) return false;
      }
      return 좋음 * 2 >= 떼일.length;
    };
    // 떼일 열 하나가 본문 같은가 — `EDGE_GUIDE_ONE` 의 조건 (align.py 의 `본문류`)
    const 본문류 = function (i, 안쪽) {
      if (EDGE_GUIDE === null || EDGE_GUIDE_ONE === null || 열들[i] === null) return false;
      const o = 열들[i];
      const 안길이 = [];
      for (let t = 2; t < 남.length - 2; t++) if (열들[남[t]] !== null) 안길이.push(열들[남[t]].글자.length);
      if (안길이.length < 4) return false;
      const 중 = 중앙값(안길이);
      if (중 < EDGE_GUIDE_ONE_MIN || o.글자.length < EDGE_GUIDE_ONE * 중 || o.점수 < 기준 - δ) return false;
      return Math.abs(Math.abs(가(i) - 가(안쪽)) - geo.xpitch) <= geo.xpitch * EDGE_GUIDE;
    };
    for (let t = Math.min(최대, 남.length - 5); t > 0; t--) {          // 앞(오른쪽) 끝
      if (줄(남[t], 남[t - 1]) && !본문같음(남.slice(0, t), 남[t])) {
        let 살림 = 0;
        if (EDGE_GUIDE_CHAIN) {            // 안쪽에서부터 본문 같은 열이 이어지는 만큼 살림
          let 안쪽 = 남[t];
          for (let k = t - 1; k >= 0; k--) {
            if (!본문류(남[k], 안쪽)) break;
            살림++; 안쪽 = 남[k];
          }
        }
        남.splice(0, t - 살림); d앞 = 안δ; break;
      }
    }
    for (let t = Math.min(최대, 남.length - 5); t > 0; t--) {          // 뒤(왼쪽) 끝
      const n = 남.length;
      if (줄(남[n - 1 - t], 남[n - t]) && !본문같음(남.slice(n - t).reverse(), 남[n - 1 - t])) {
        let 살림 = 0;
        if (EDGE_GUIDE_CHAIN) {
          let 안쪽 = 남[n - 1 - t];
          for (let k = n - t; k < n; k++) {
            if (!본문류(남[k], 안쪽)) break;
            살림++; 안쪽 = 남[k];
          }
        }
        if (t - 살림 > 0) 남.splice(n - (t - 살림), t - 살림);
        d뒤 = 안δ; break;
      }
    }
  }

  // ⚠ 광곽 세로줄을 한 열 통째 `ㅣ` 로 자신 있게 읽으면 확신으로는 못 뗌 (align.py 의 `막대`)
  const 막대 = function (i) {
    if (EDGE_BAR === null || 열들[i] === null || 열들[i].글자.length === 0) return false;
    let n = 0;
    for (const 자 of 열들[i].글자) if (자 === "ㅣ") n++;
    return n > EDGE_BAR * 열들[i].글자.length;
  };
  const 막대줄 = function (i) {   // align.py 의 `막대줄`
    if (EDGE_BAR_RUN === null || 열들[i] === null) return false;
    let n = 0;
    for (const 자 of 열들[i].글자) { n = (자 === "ㅣ" || EDGE_BAR_LIKE.indexOf(자) >= 0) ? n + 1 : 0; if (n > EDGE_BAR_RUN) return true; }
    return false;
  };
  const 나쁨 = function (i, d, j) { return 열들[i] === null || (점(i) < 기준 - d && !보호(i, j)) || 막대(i) || 막대줄(i); };
  const 넉넉 = EDGE_FEW === null ? function () { return 남.length > 4; }
    : function (i) { return 열들[i] === null || 남.filter(function (q) { return 열들[q] !== null; }).length > EDGE_FEW; };
  const 짧음 = function (i) { return EDGE_SHORT !== null && 열들[i] !== null && 열들[i].글자.length <= EDGE_SHORT; };   // align.py 의 `짧음`
  for (let t = 0; t < 최대; t++) {
    if (남.length && 넉넉(남[0]) && 나쁨(남[0], d앞, 남[0] - 1)) 남.shift();
    else if (남.length > 1 && 짧음(남[0]) && 넉넉(남[1]) && 나쁨(남[1], d앞, 남[1] - 1)) 남.splice(0, 2);
    else break;
  }
  for (let t = 0; t < 최대; t++) {
    const k = 남.length - 1;
    if (남.length && 넉넉(남[k]) && 나쁨(남[k], d뒤, 남[k] + 1)) 남.pop();
    else if (남.length > 1 && 짧음(남[k]) && 넉넉(남[k - 1]) && 나쁨(남[k - 1], d뒤, 남[k - 1] + 1)) 남.splice(k - 1, 2);
    else break;
  }
  return 남;
}

// ════════════════════════════════════════════════════════════════════
//  ocr.py — 상자를 오려 64px 로
// ════════════════════════════════════════════════════════════════════

/**
 * Pillow `Resample.c` 그대로 — 8비트 가중치를 2^22 배 정수로(처음값 2^21 · 오른쪽 옮김 · 0~255 자름).
 * ⚠ 실수 계산으로 흉내 내면 픽셀이 가끔 1/255 달라 자를 후보가 바뀜.
 */
function 정수계수(n_in, n_out) {
  const scale = n_in / n_out;
  let filterscale = scale;
  if (filterscale < 1.0) filterscale = 1.0;
  const support = 2.0 * filterscale;                 // bicubic support 2
  const out = [];
  for (let xx = 0; xx < n_out; xx++) {
    const center = (xx + 0.5) * scale;
    let ww = 0.0;
    const ss = 1.0 / filterscale;
    let xmin = Math.trunc(center - support + 0.5);
    if (xmin < 0) xmin = 0;
    let xmax = Math.trunc(center + support + 0.5);
    if (xmax > n_in) xmax = n_in;
    xmax -= xmin;
    const k = new Float64Array(Math.max(0, xmax));
    for (let x = 0; x < xmax; x++) {
      let t = (x + xmin - center + 0.5) * ss;
      if (t < 0.0) t = -t;
      let w;
      if (t < 1.0) w = ((-0.5 + 2.0) * t - (-0.5 + 3.0)) * t * t + 1;
      else if (t < 2.0) w = (((t - 5) * t + 8) * t - 4) * -0.5;
      else w = 0.0;
      k[x] = w; ww += w;
    }
    const ki = new Float64Array(Math.max(0, xmax));
    for (let x = 0; x < xmax; x++) {
      const v = ww !== 0.0 ? k[x] / ww : k[x];
      ki[x] = v < 0 ? Math.trunc(-0.5 + v * 4194304) : Math.trunc(0.5 + v * 4194304);   // (int) 은 0 쪽으로 자름
    }
    out.push({ 처음: xmin, 무게: ki });
  }
  return out;
}

/** Pillow `clip8` — ss >> 22 를 0~255 로. */
function 자름8(ss) {
  if (ss >= 1073741824) return 255;                  // (1 << 22) << 8
  if (ss <= 0) return 0;
  return Math.floor(ss / 4194304);
}

const _정수계수보관 = new Map();
function 정수계수표(n_in, n_out) {
  const key = n_in + "x" + n_out;
  let v = _정수계수보관.get(key);
  if (!v) { v = 정수계수(n_in, n_out); _정수계수보관.set(key, v); }
  return v;
}

/** 8비트 회색 그림(src, w×h, 0~255 정수) → ow×oh — Pillow 와 픽셀까지 같게(가로 패스 뒤 세로 패스). 반환: 0~255 정수 배열 */
function 줄이기8(src, w, h, ow, oh) {
  const kx = 정수계수표(w, ow), ky = 정수계수표(h, oh);
  const 가로 = new Uint8Array(h * ow);
  for (let y = 0; y < h; y++) {
    const so = y * w, to = y * ow;
    for (let j = 0; j < ow; j++) {
      const k = kx[j], wt = k.무게;
      let ss = 2097152;                               // 1 << 21
      for (let t = 0; t < wt.length; t++) ss += src[so + k.처음 + t] * wt[t];
      가로[to + j] = 자름8(ss);
    }
  }
  const out = new Uint8Array(oh * ow);
  for (let i = 0; i < oh; i++) {
    const k = ky[i], wt = k.무게, to = i * ow;
    for (let j = 0; j < ow; j++) {
      let ss = 2097152;
      for (let t = 0; t < wt.length; t++) ss += 가로[(k.처음 + t) * ow + j] * wt[t];
      out[to + j] = 자름8(ss);
    }
  }
  return out;
}

/**
 * 상자 하나를 오려 `size × size` 회색조로 — `ocr.Model.crops` 와 짝.
 * ⚠ ① 그림 밖은 0(검정)으로 — PIL 과 같게 (흰색이면 결과가 달라짐)
 * ⚠ ② 가로 패스 결과를 uint8 로 담음(반올림 + 자름) — 빠뜨리면 1순위 글자가 갈림
 */
function 오리기(g, b, size) {
  const x0 = b[0] - 4, y0 = b[1] - 4, x1 = b[2] + 4, y1 = b[3] + 4;
  const cw = x1 - x0, ch = y1 - y0;
  const src = new Float64Array(cw * ch);            // ① 밖은 0 (검정)
  const W = g.너비, H = g.높이, v = g.값;
  for (let y = 0; y < ch; y++) {
    const sy = y0 + y;
    if (sy < 0 || sy >= H) continue;
    const so = sy * W, po = y * cw;
    for (let x = 0; x < cw; x++) {
      const sx = x0 + x;
      if (sx < 0 || sx >= W) continue;
      src[po + x] = v[so + sx];
    }
  }
  // ② Pillow 와 같은 정수 계산으로 줄임(가로 패스를 uint8 로 담는 것 포함) — `줄이기8`
  const px = 줄이기8(src, cw, ch, size, size);
  const out = new Float32Array(size * size);
  for (let i = 0; i < size; i++) {
    const to = i * size;
    for (let j = 0; j < size; j++) {
      const s = px[to + j];
      out[to + j] = (s / 255 - 0.5) / 0.5;           // ocr.py 와 같은 정규화
    }
  }
  return out;
}

/**
 * 학습된 CNN 한 벌. `만들기(설정, onnx세션, ort, 경계세션, 글자표)` 로 만들고 `읽기(그림, 상자들)` 로 씁니다.
 * `글자표`(근대 모델 `글자표.json`)를 주면 근대 모델 — 파이썬 `onnx모델.혼용모델` 과 짝. 안 주면 `설정.json` 의 세 머리 표.
 */
function 모델만들기(설정, 세션, ort, 경계세션, 글자표) {
  if (글자표) return 근대모델만들기(설정, 세션, ort, 모델만들기(설정, null, ort, 경계세션), 글자표);
  const size = 설정.그림크기;
  return {
    설정: 설정,
    /** `경계검출.검출기.경계확률` — 열 하나 → 쪽 높이 길이의 경계 확률(Float64Array). 경계 세션이 없으면 null. */
    경계: 경계세션 ? async function (g, x0, x1) {
      const b = 경계띠(g, x0, x1);
      const r = await 경계세션.run({ x: new ort.Tensor("float32", b.값, [1, 1, b.높이, 경계폭]) });
      const z = r.z.data, n = b.높이, H = g.높이;
      const p = new Float64Array(n);
      for (let k = 0; k < n; k++) p[k] = 1 / (1 + Math.exp(-z[k]));
      const out = new Float64Array(H);
      for (let y = 0; y < H; y++) {                    // np.interp(y × 배율, 0..n−1, p)
        const u = y * b.배율;
        if (u <= 0) { out[y] = p[0]; continue; }
        if (u >= n - 1) { out[y] = p[n - 1]; continue; }
        const lo = Math.floor(u), f = u - lo;
        out[y] = p[lo] * (1 - f) + p[lo + 1] * f;
      }
      return out;
    } : null,
    글자: function (l, v, t) {
      const s = 설정.초성[l] + 설정.중성[v] + 설정.종성[t];
      // 채움 문자로 실은 ㅣ · ○ · 々 · ㅅ(사이시옷) 을 제 글자로 (`wikitext.특수표시` 와 같게)
      if (s === "ᅟᅵ") return "ㅣ";
      if (s === "○ᅠ" || s === "々ᅠ" || s === "ᄉᅠ" || s === ",ᅠ" || s === ".ᅠ") return s === "ᄉᅠ" ? "ㅅ" : s[0];   // ○ · 々 · ㅅ · 쉼표 · 마침표
      return s;
    },
    /** 상자들 → {초, 중, 종, 확신}. 확신은 세 머리 최댓값의 **최솟값**. */
    읽기: async function (g, boxes, 뭉치, 알림) {
      뭉치 = Math.min(뭉치 || 설정.뭉치 || 64, 설정.뭉치 || 64);   // 설정 '뭉치' 를 넘지 않게 — 서버판 `onnx모델._머리들` 과 같음
      const n = boxes.length;
      const 초 = new Int32Array(n), 중 = new Int32Array(n);
      const 종 = new Int32Array(n), 확신 = new Float64Array(n);
      if (!n) return { 초: 초, 중: 중, 종: 종, 확신: 확신 };
      const nL = 설정.초성.length, nV = 설정.중성.length, nT = 설정.종성.length;
      // 같은 상자는 한 번만 읽음(칸수 후보마다 같은 상자가 되풀이됨)
      const 자리 = new Int32Array(n), 읽을 = [];
      if (this.중복빼기 === false) {
        for (let i = 0; i < n; i++) { 자리[i] = i; 읽을.push(boxes[i]); }
      } else {
        const 본 = new Map();
        for (let i = 0; i < n; i++) {
          const b = boxes[i], 열쇠 = b[0] + "," + b[1] + "," + b[2] + "," + b[3];
          let j = 본.get(열쇠);
          if (j === undefined) { j = 읽을.length; 본.set(열쇠, j); 읽을.push(b); }
          자리[i] = j;
        }
      }
      const u = 읽을.length;
      const 초u = new Int32Array(u), 중u = new Int32Array(u);
      const 종u = new Int32Array(u), 확신u = new Float64Array(u);
      for (let s = 0; s < u; s += 뭉치) {
        const m = Math.min(뭉치, u - s);
        const buf = new Float32Array(m * size * size);
        for (let k = 0; k < m; k++) buf.set(오리기(g, 읽을[s + k], size), k * size * size);
        const r = await 세션.run({ x: new ort.Tensor("float32", buf, [m, 1, size, size]) });
        const L = r.L.data, V = r.V.data, T = r.T.data;
        for (let k = 0; k < m; k++) {
          const a = 최대소프트맥스(L, k * nL, nL);
          const b = 최대소프트맥스(V, k * nV, nV);
          const c = 최대소프트맥스(T, k * nT, nT);
          초u[s + k] = a.자리; 중u[s + k] = b.자리; 종u[s + k] = c.자리;
          확신u[s + k] = Math.min(a.값, Math.min(b.값, c.값));
        }
        if (알림) 알림(Math.min(s + m, u), u);
      }
      for (let i = 0; i < n; i++) {
        const j = 자리[i];
        초[i] = 초u[j]; 중[i] = 중u[j]; 종[i] = 종u[j]; 확신[i] = 확신u[j];
      }
      return { 초: 초, 중: 중, 종: 종, 확신: 확신 };
    },
    /**
     * 상자들 → 세 머리의 소프트맥스 전부(`전사대조.js` 가 씀 — 전사 글자의 확률을 보려고).
     * 반환 {L, V, T}: 상자 i 의 초성 확률은 L[i·nL … (i+1)·nL). 같은 상자는 한 번만 읽음.
     */
    확률: async function (g, boxes, 뭉치) {
      뭉치 = Math.min(뭉치 || 설정.뭉치 || 64, 설정.뭉치 || 64);
      const n = boxes.length;
      const nL = 설정.초성.length, nV = 설정.중성.length, nT = 설정.종성.length;
      const L = new Float64Array(n * nL), V = new Float64Array(n * nV), T = new Float64Array(n * nT);
      const 자리 = new Int32Array(n), 읽을 = [], 본 = new Map();
      for (let i = 0; i < n; i++) {
        const b = boxes[i], 열쇠 = b[0] + "," + b[1] + "," + b[2] + "," + b[3];
        let j = 본.get(열쇠);
        if (j === undefined) { j = 읽을.length; 본.set(열쇠, j); 읽을.push(b); }
        자리[i] = j;
      }
      const u = 읽을.length;
      const Lu = new Float64Array(u * nL), Vu = new Float64Array(u * nV), Tu = new Float64Array(u * nT);
      function 펴기(a, off, m, out, o) {      // 소프트맥스 (최댓값을 빼고)
        let mx = -Infinity;
        for (let k = 0; k < m; k++) if (a[off + k] > mx) mx = a[off + k];
        let s = 0;
        for (let k = 0; k < m; k++) { const e = Math.exp(a[off + k] - mx); out[o + k] = e; s += e; }
        for (let k = 0; k < m; k++) out[o + k] /= s;
      }
      for (let s = 0; s < u; s += 뭉치) {
        const m = Math.min(뭉치, u - s);
        const buf = new Float32Array(m * size * size);
        for (let k = 0; k < m; k++) buf.set(오리기(g, 읽을[s + k], size), k * size * size);
        const r = await 세션.run({ x: new ort.Tensor("float32", buf, [m, 1, size, size]) });
        for (let k = 0; k < m; k++) {
          펴기(r.L.data, k * nL, nL, Lu, (s + k) * nL);
          펴기(r.V.data, k * nV, nV, Vu, (s + k) * nV);
          펴기(r.T.data, k * nT, nT, Tu, (s + k) * nT);
        }
      }
      for (let i = 0; i < n; i++) {
        const j = 자리[i];
        L.set(Lu.subarray(j * nL, (j + 1) * nL), i * nL);
        V.set(Vu.subarray(j * nV, (j + 1) * nV), i * nV);
        T.set(Tu.subarray(j * nT, (j + 1) * nT), i * nT);
      }
      return { L: L, V: V, T: T };
    },
  };
}

/** 소프트맥스의 최댓값과 그 자리. (넘침을 막으려고 최댓값을 뺍니다.) */
function 최대소프트맥스(a, off, n) {
  let mx = -Infinity, 자리 = 0;
  for (let i = 0; i < n; i++) if (a[off + i] > mx) { mx = a[off + i]; 자리 = i; }
  let s = 0;
  for (let i = 0; i < n; i++) s += Math.exp(a[off + i] - mx);
  return { 자리: 자리, 값: 1 / s };
}

/**
 * 근대 모델(머리 다섯: 갈래 K · 초 L · 중 V · 종 T · 한자 H) — 파이썬 `onnx모델.혼용모델` 의 `read` 와 짝(고치면 둘 다).
 * 한자는 초성 표 뒤 자리(`초성[nL + k]`) + 빈 중성 · 종성으로 냄 — `글자(l, v, t)` 가 곧 그 한자.
 * 한자 · 한글은 갈래 확률 × 그쪽 글자 확률이 큰 쪽. 확신 = 한글이면 min(갈래, 초, 중, 종), 한자면 min(갈래, 한자). 경계 셈은 `바탕`(세 머리 모델) 것을 씀.
 */
/** 한글 음절 뒤에 방점(1 〮 한 점 · 2 〯 두 점) — 파이썬 `글자검출.방점붙이기` 짝 */
function 방점붙여(s, b) {
  if (b !== 1 && b !== 2) return s;
  const d = s.normalize("NFD"), a = d.charCodeAt(0), v = d.charCodeAt(1);
  if (d.length < 2 || a < 0x1100 || a > 0x115E || v < 0x1161 || v > 0x11A7) return s;
  return s + (b === 1 ? "〮" : "〯");
}

function 근대모델만들기(설정, 세션, ort, 바탕, 표) {
  const size = 표.그림크기, nL = 표.초성.length, nH = 표.한자.length;
  const nV = 표.중성.length, nT = 표.종성.length;          // 모델 출력 폭
  const 초성 = 표.초성.concat(표.한자);
  const 중성 = 표.중성.indexOf("") < 0 ? 표.중성.concat([""]) : 표.중성.slice();
  const 종성 = 표.종성.indexOf("") < 0 ? 표.종성.concat([""]) : 표.종성.slice();
  const v빈 = 중성.indexOf(""), t빈 = 종성.indexOf("");
  return {
    설정: 설정,
    초성: 초성, 중성: 중성, 종성: 종성,
    작은글자뺌: 표.작은글자뺌 !== false,                    // 글자표가 끄면(중세) 검출기 길이 작은 글자를 남김
    경계: 바탕.경계,
    글자: function (l, v, t, b) {               // b = 방점(읽기의 `방점` — 중세 모델만)
      const s = 초성[l] + 중성[v] + 종성[t];
      if (s === "ᅟᅵ") return "ㅣ";
      if (s === "○ᅠ" || s === "々ᅠ" || s === "ᄉᅠ" || s === ",ᅠ" || s === ".ᅠ") return s === "ᄉᅠ" ? "ㅅ" : s[0];
      return 방점붙여(s, b);
    },
    /** 상자들 → {초, 중, 종, 확신, 방점(모델에 방점 머리 B 가 있으면)} — 같은 상자는 한 번만 읽음 */
    읽기: async function (g, boxes, 뭉치, 알림) {
      뭉치 = Math.min(뭉치 || 설정.뭉치 || 64, 설정.뭉치 || 64);
      const n = boxes.length;
      const 초 = new Int32Array(n), 중 = new Int32Array(n), 종 = new Int32Array(n), 확신 = new Float64Array(n);
      if (!n) return { 초: 초, 중: 중, 종: 종, 확신: 확신 };
      let 방점있음 = false;                               // 출력에 B(방점 머리 · 중세)가 있으면
      const 자리 = new Int32Array(n), 읽을 = [], 본 = new Map();
      for (let i = 0; i < n; i++) {
        const b = boxes[i], 열쇠 = b[0] + "," + b[1] + "," + b[2] + "," + b[3];
        let j = 본.get(열쇠);
        if (j === undefined) { j = 읽을.length; 본.set(열쇠, j); 읽을.push(b); }
        자리[i] = j;
      }
      const u = 읽을.length;
      const 초u = new Int32Array(u), 중u = new Int32Array(u), 종u = new Int32Array(u), 확신u = new Float64Array(u), 방점u = new Int32Array(u);
      for (let s = 0; s < u; s += 뭉치) {
        const m = Math.min(뭉치, u - s);
        const buf = new Float32Array(m * size * size);
        for (let k = 0; k < m; k++) buf.set(오리기(g, 읽을[s + k], size), k * size * size);
        const r = await 세션.run({ x: new ort.Tensor("float32", buf, [m, 1, size, size]) });
        const K = r.K.data, L = r.L.data, V = r.V.data, T = r.T.data, H = r.H.data, B = r.B ? r.B.data : null;
        if (B) 방점있음 = true;
        for (let k = 0; k < m; k++) {
          if (B) 방점u[s + k] = 최대소프트맥스(B, k * 3, 3).자리;
          const 갈 = 1 / (1 + Math.exp(K[k * 2] - K[k * 2 + 1]));   // 한자 갈래 확률(두 칸 소프트맥스)
          const a = 최대소프트맥스(L, k * nL, nL), b = 최대소프트맥스(V, k * nV, nV), c = 최대소프트맥스(T, k * nT, nT);
          const 한글몫 = (1 - 갈) * Math.min(a.값, b.값, c.값);
          const h = 갈 > 한글몫 ? 최대소프트맥스(H, k * nH, nH) : null;   // 한자가 될 수 있는 칸만 셈
          if (h && 갈 * h.값 > 한글몫) {
            초u[s + k] = nL + h.자리; 중u[s + k] = v빈; 종u[s + k] = t빈;
            확신u[s + k] = Math.min(갈, h.값);
          } else {
            초u[s + k] = a.자리; 중u[s + k] = b.자리; 종u[s + k] = c.자리;
            확신u[s + k] = Math.min(1 - 갈, a.값, b.값, c.값);
          }
        }
        if (알림) 알림(Math.min(s + m, u), u);
      }
      const 방점 = 방점있음 ? new Int32Array(n) : null;
      for (let i = 0; i < n; i++) {
        const j = 자리[i];
        초[i] = 초u[j]; 중[i] = 중u[j]; 종[i] = 종u[j]; 확신[i] = 확신u[j];
        if (방점) 방점[i] = 방점u[j];
      }
      return 방점 ? { 초: 초, 중: 중, 종: 종, 확신: 확신, 방점: 방점 } : { 초: 초, 중: 중, 종: 종, 확신: 확신 };
    },
  };
}

// ════════════════════════════════════════════════════════════════════
//  step4_read.py
// ════════════════════════════════════════════════════════════════════

const 안쪽 = "⟪", 바깥 = "⟫";     // ⟪ ⟫
let MARK = 0.93;                  // step4_read.표시문턱 — 설정.json 의 표시문턱으로 덮음

/** `step4_read.확신표시` — 확신 낮은 글자를 `⟪…⟫` 로 감쌈 (기본 문턱 MARK) · 틀 = {앞, 뒤}(`영역읽기.틀끼움` — ⟪⟫ 는 틀 글을 감싸지 않음) */
function 확신표시(글자, 확신, 문턱, 빈, 틀) {
  if (문턱 === undefined) 문턱 = MARK;
  const 조각 = [];
  let 셀 = 0, 켬 = false;
  for (let i = 0; i < 글자.length; i++) {
    const 낮 = 확신[i] < 문턱;
    if (틀 && 틀.앞[i]) {
      if (켬) { 조각.push(바깥); 켬 = false; }
      조각.push(틀.앞[i]);
    }
    if (낮 && !켬) { 조각.push(안쪽); 켬 = true; }
    else if (!낮 && 켬) { 조각.push(바깥); 켬 = false; }
    조각.push(글자[i]);
    if (낮) 셀++;
    if (틀 && 틀.뒤[i]) {
      if (켬) { 조각.push(바깥); 켬 = false; }
      조각.push(틀.뒤[i]);
    }
    if (빈 && 빈[i]) {                 // 띄어쓰기 — ⟪⟫ 는 빈칸을 감싸지 않음
      if (켬) { 조각.push(바깥); 켬 = false; }
      조각.push(" ");
    }
  }
  if (켬) 조각.push(바깥);
  return { 글월: 조각.join(""), 표시: 셀 };
}

/**
 * `step4_read.줄글월` — 열마다 한 줄로. 원문의 줄바꿈을 살린다.
 * 표시(⟪⟫)는 줄마다 따로 붙인다(줄을 넘어가면 지우기 번거로움).
 * ⚠ 위키문헌에서 줄바꿈 하나는 띄어쓰기로 보임 — 저장 전에 줄 잇기.
 */
function 줄글월(줄들, 문턱) {
  const 글 = [], 표 = [];
  let 셀 = 0;
  줄들.forEach(function (줄) {
    const t = 확신표시(줄.글자, 줄.확신, 문턱, 줄.빈);
    글.push(줄.글자.map(function (c, k) { return c + (줄.빈 && 줄.빈[k] ? " " : ""); }).join(""));
    표.push(t.글월); 셀 += t.표시;
  });
  return { 글월: 글.join("\n"), 교정용: 표.join("\n"), 표시: 셀 };
}

// ════════════════════════════════════════════════════════════════════
//  바깥에서 쓰는 것
// ════════════════════════════════════════════════════════════════════

const API = {
  // 파이썬과 대조할 때 쓰는 속살
  _속: {
    반올림: 반올림, 중앙값: 중앙값, 백분위: 백분위, 고르기: 고르기,
    열잉크: 열잉크, 잉크무늬: 잉크무늬, 광곽합의: 광곽합의,
    글자구간: 글자구간, 단봉우리: 단봉우리, 단가름: 단가름,
    고랑곡선: 고랑곡선, 줄덩이: 줄덩이, 가름판기하: 가름판기하,
    자를후보: 자를후보, 열가르기: 열가르기, 오리기: 오리기,
    끝칸떼기: 끝칸떼기,
    끝칸아래떼기: 끝칸아래떼기,
  },
  그림만들기: 그림만들기,
  그림읽기: 그림읽기,
  열찾기: 열찾기,
  광곽: 광곽,
  쪽기하: 쪽기하,
  연한잉크문턱: 연한잉크문턱,
  잉크골라: 잉크골라,
  잉크판: 잉크판,
  쪽건강: 쪽건강,
  // 문헌(파일) 판형 판정 — 소도구가 처음 보는 파일에 부름
  단측정: 단측정,
  가름줄측정: 가름줄측정,
  가름줄정하기: 가름줄정하기,
  판형정하기: 판형정하기,
  쪽자간비: 쪽자간비,
  문헌자간비: 문헌자간비,
  판짜임정하기: 판짜임정하기,
  판형살피기: 판형살피기,     // 소도구 · 전사대조가 함께 씀
  판형판: 판형판,
  맞춤상자: 맞춤상자,
  테두리열버리기: 테두리열버리기,
  가장자리후보: 가장자리후보,
  기하: 기하,
  자를계획: 자를계획,
  경계프로파일: 경계프로파일,
  줄이기8: 줄이기8,
  열마다읽기: 열마다읽기,
  가장자리다듬기: 가장자리다듬기,
  쪽읽기: 쪽읽기,
  모델만들기: 모델만들기,
  방점붙여: 방점붙여,
  확신표시: 확신표시,
  줄글월: 줄글월,
  빈틈값: 빈틈값,
  빈틈가르기: 빈틈가르기,
  띄울자리: 띄울자리,

  /** `설정.json` 넣기 — 상수들이 파이썬에서 그대로 옴 */
  설정넣기: function (s) {
    INK = s.잉크문턱; GLYPH = s.글자줄비율;
    YX_RATIO = s.기본자간비; TEDURI = s.테두리배수;
    if (s.가장자리문턱 !== undefined) {
      EDGE_DROP = s.가장자리문턱; EDGE_MAX = s.가장자리최대; EDGE_OVERLAP = s.가장자리겹침;
    }
    if (s.가장자리막대 !== undefined) EDGE_BAR = s.가장자리막대;
    if (s.가장자리막대줄 !== undefined) EDGE_BAR_RUN = s.가장자리막대줄;
    if (s.열다시찾기 !== undefined) PITCH_SCAN = s.열다시찾기;
    if (s.열가는덩이 !== undefined) PITCH_THIN = s.열가는덩이;
    if (s.빈자리표준 !== undefined) PITCH_FILL = s.빈자리표준 || 0;
    if (s.조각문턱 !== undefined) PITCH_NEAR = s.조각문턱 || 0;
    if (s.꼬리선판 !== undefined) TAIL_RULED = s.꼬리선판 || 0;
    if (s.분주 !== undefined) {
      BUNJU = s.분주[0]; BUNJU_GAIN = s.분주[1]; BUNJU_CONF = s.분주[2]; BUNJU_H = s.분주[3];
      BUNJU_MINC = s.분주[4]; BUNJU_BAR = s.분주[5];
    }
    if (s.분주후보 !== undefined) {
      BUNJU_BAND = s.분주후보[0]; BUNJU_WIDE = s.분주후보[1]; BUNJU_MID = s.분주후보[2];
      BUNJU_GAP = s.분주후보[3]; BUNJU_SIDE = s.분주후보[4]; BUNJU_MIN = s.분주후보[5];
    } else if (s.분주 === undefined) BUNJU = false;
    if (s.가장자리계선 !== undefined) EDGE_GUIDE = s.가장자리계선;
    if (s.비용섞기 !== undefined) CUT_COST_W = s.비용섞기;
    if (s.빈칸중립) { BLANK_SKIP = s.빈칸중립[0]; BLANK_INNER = !!s.빈칸중립[1]; } else { BLANK_SKIP = null; BLANK_INNER = false; }
    BLANK_DROP = s.빈칸글자뺌 || [];
    if (s.가장자리계선연쇄 !== undefined) EDGE_GUIDE_CHAIN = s.가장자리계선연쇄;
    if (s.가장자리계선한열 !== undefined) { EDGE_GUIDE_ONE = s.가장자리계선한열[0]; EDGE_GUIDE_ONE_MIN = s.가장자리계선한열[1]; }
    if (s.자간절반 !== undefined) RATIO_HALF = s.자간절반;
    RATIO_RECHECK = s.자간재검사 ? s.자간재검사.slice(0, 2) : null;
    if (s.광곽고랑 !== undefined) FRAME_GUTTER = s.광곽고랑;
    if (s.광곽고랑자르기 !== undefined) FRAME_GUTTER_CUT = s.광곽고랑자르기;
    if (s.광곽한쪽 !== undefined) FRAME_ONESIDE = s.광곽한쪽;
    if (s.광곽고랑줄 !== undefined) FRAME_GUTTER_LINE = s.광곽고랑줄;
    if (s.아래끝풀기) { BOTTOM_OPEN_LINE = s.아래끝풀기[0]; BOTTOM_STOP = s.아래끝풀기[1]; BOTTOM_STOP_REACH = s.아래끝풀기[2]; }
    else { BOTTOM_OPEN_LINE = null; BOTTOM_STOP = 0; }
    TOP_OPEN_GAP = s.위끝풀기 || 0;
    TAIL_NUMBER = s.꼬리번호 || null;
    TAIL_LINE = s.꼬리선토막 || null;
    HEAD_DROP = s.머리떼기 || null;
    LONG_SPLIT = s.긴칸가르기 || null;
    END_DROP = s.끝칸뺌 || null;
    TAIL_LOW = s.끝칸아래뺌 || null;
    FRAME_READ_SPAN = s.광곽무리폭 || null;
    TAIL_EXTEND = s.끝잇기 || null;
    if (s.끝열보호 !== undefined) {
      EDGE_MEDIAN = s.끝열보호 ? s.끝열보호[0] : null;
      if (s.끝열보호) { EDGE_MEDIAN_LOW = s.끝열보호[1]; EDGE_MEDIAN_OPEN = s.끝열보호[2] === undefined ? null : s.끝열보호[2]; }
    }
    if (s.끝열적음 !== undefined) EDGE_FEW = s.끝열적음;
    if (s.가장자리막대줄섞음 !== undefined) EDGE_BAR_LIKE = s.가장자리막대줄섞음 || [];
    if (s.끝열짧음 !== undefined) EDGE_SHORT = s.끝열짧음;
    if (s.상자맞춤 !== undefined) { CROP_FIT = s.상자맞춤[0]; CROP_FIT_RATIO = s.상자맞춤[1]; CROP_FIT_TO = s.상자맞춤[2]; }
    if (s.자간글자폭 !== undefined) { RATIO_FIT = s.자간글자폭 ? s.자간글자폭.slice(0, 2) : null; if (s.자간글자폭) RATIO_FIT_OVER = s.자간글자폭[2]; }
    if (s.잉크끝 !== undefined) { INK_EDGE = s.잉크끝; EDGE_ZONE = s.끝띠몫; STRIP_FILL = s.끝띠채움; }
    if (s.가장자리안문턱 !== undefined) {
      EDGE_DROP_IN = s.가장자리안문턱;
      FRAME_SEG = s.세로줄토막; FRAME_FILL = s.세로줄덮개; FRAME_AGREE = s.세로줄합의;
    }
    if (s.끝열옮김 !== undefined) {
      EDGE_MOVE = s.끝열옮김; EDGE_MOVE_GAP = s.끝열옮김거리;
      EDGE_MOVE_MIN = s.끝열옮김이웃; EDGE_MOVE_INK = s.끝열옮김잉크;
    }
    if (s.빈칸확신 !== undefined) {
      NOTCHAR_CONF = s.빈칸확신; NOTCHAR_WIDTH = s.빈칸폭; NOTCHAR_ROW = s.빈칸가로;
      if (s.빈칸살림 !== undefined) NOTCHAR_KEEP = s.빈칸살림;
      if (s.부호빼기 !== undefined) PUNCT_DROP = s.부호빼기;
    }
    if (s.표시문턱 !== undefined) MARK = s.표시문턱;
    if (s.경계 !== undefined) { CUT_LEARN = s.경계; CUT_MIX = s.경계섞기; 경계폭 = s.경계폭; CUT_CLIP = s.경계자름 !== undefined ? s.경계자름 : 0.0; CUT_ROUND = s.경계반올림 || 10000; }
    if (s.큰제목 !== undefined) {
      HEADING = s.큰제목; HEADING_LOW = s.큰제목낮음; HEADING_GAIN = s.큰제목이득; HEADING_CONF = s.큰제목확신;
      HEADING_INK = s.큰제목잉크; HEADING_K = s.큰제목글자수; HEADING_H = s.큰제목높이;
    }
    if (s.열광곽 !== undefined) {
      FRAME_LOCAL = s.열광곽; FRAME_LOCAL_FILL = s.열광곽잉크; FRAME_LOCAL_REACH = s.열광곽거리; FRAME_LOCAL_EDGE = s.열광곽가장자리;
    }
    if (s.구간이어 !== undefined) {
      SPAN_EXTEND = s.구간이어; SPAN_LOW = s.구간이어잉크; SPAN_REACH = s.구간이어거리; SPAN_GAP = s.구간이어빈줄;
    }
    if (s.연한머리 !== undefined) SPAN_FAINT = s.연한머리;
    if (s.끝맞춤) { SPAN_ALIGN = s.끝맞춤.slice(0, 2); SPAN_ALIGN_Q = s.끝맞춤[2]; } else SPAN_ALIGN = null;
    GRID = s.격자 ? s.격자.slice() : null;
    if (s.연한잉크 !== undefined) { INK_FAINT = s.연한잉크 ? s.연한잉크.slice(0, 2) : null; FAINT_PICK = s.연한잉크 ? s.연한잉크[2] : FAINT_PICK; } else INK_FAINT = null;
    if (s.어두운종이 !== undefined) INK_DARK = s.어두운종이 ? s.어두운종이.slice(0, 2) : null;   // 옛 설정.json 에는 없음 — 기본값 그대로
    if (s.휜광곽 !== undefined) {
      FRAME_CURVE = s.휜광곽; FRAME_CURVE_BAND = s.휜광곽띠; FRAME_CURVE_FILL = s.휜광곽채움; FRAME_CURVE_REACH = s.휜광곽거리; FRAME_CURVE_JUMP = s.휜광곽튐; FRAME_CURVE_BG = s.휜광곽바탕;
    }
    if (s.띄움 !== undefined) {
      SPACE = s.띄움; SPACE_ROW = s.띄움행; SPACE_ETA = s.띄움갈림; SPACE_LOW = s.띄움아래;
      SPACE_FRAC = s.띄움몫; SPACE_CLIP = s.띄움자름; SPACE_BEFORE = s.띄움앞; SPACE_AFTER = s.띄움뒤;
    } else {
      SPACE = false;                  // 표가 없는 옛 설정.json 이면 띄우지 않음
    }
    API.설정 = s;
    return s;
  },

  /**
   * 쪽 하나를 처음부터 끝까지. `읽기.py` 의 한 쪽 처리와 같은 차례입니다.
   *
   *   const r = await 옛한글읽기.한쪽(모델, 그림, "시편촬요_1898년");
   *   r.판정.등급 · r.글월(붙여넣을 것) · r.교정용(⟪⟫ 표시)
   */
  한쪽: async function (모델, g, 문헌, 옵션) {
    옵션 = 옵션 || {};
      // `옵션.문헌설정` — 처음 보는 파일에 소도구가 살펴 준 것
    const s = 옵션.문헌설정
      || (API.설정 && API.설정.문헌 && API.설정.문헌[문헌]) || {};
    let geo = 기하(g, s, true);
    if (!geo) return { 판정: 쪽건강(geo, s.판짜임), 글월: "", 교정용: "", 확신: [], 상자수: 0 };
    const 고른 = await 잉크골라(geo, function (x) { return 쪽읽기(모델, x, 옵션.폭 === undefined ? 3 : 옵션.폭); });
    geo = 고른.geo;
    const r = 고른.결과, 건강 = 쪽건강(geo, s.판짜임);
    const 표 = 줄글월(r.줄들, 옵션.표시문턱);
    return {
      판정: 건강, 기하: geo,
      글월: 표.글월, 교정용: 표.교정용,     // 둘 다 열마다 한 줄
      확신: r.확신, 표시: 표.표시, 상자수: r.상자수,
      표시비: r.글자.length ? 표.표시 / r.글자.length : 0,
    };
  },
};

전역.옛한글읽기 = API;
if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof self !== "undefined" ? self : this);
