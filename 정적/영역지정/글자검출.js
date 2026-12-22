/*
 * 옛한글 OCR — 글자 검출기 길(검출 상자 → 본문 거르기 · 단 · 열 차례 · 오릴 상자)
 * ⚠ 파이썬 짝: `부품/글자검출.py` 의 본문거르기 · 차례 · 오릴상자 · 상자읽기 — 고치면 둘 다(numpy 셈과 비트까지 같게).
 * 검출(망)은 서버(`/api/detect`) — 이 파일은 상자만 받음. 그림 g = {너비, 높이, 값(Uint8Array 회색)}.
 * 상자 = [x0, y0, x1, y1, 점수].
 */
(function (전역) {
"use strict";

// ── numpy 와 같은 셈 ─────────────────────────────────────────────────
/** np.sum(float64) — 짝지어 더하기(pairwise)까지 같게 */
function 합(a, i0, n) {
  if (i0 === undefined) { i0 = 0; n = a.length; }
  if (n < 8) { let r = 0; for (let i = 0; i < n; i++) r += a[i0 + i]; return r; }
  if (n <= 128) {
    const r = [];
    for (let j = 0; j < 8; j++) r.push(a[i0 + j]);
    let i = 8;
    for (; i < n - (n % 8); i += 8) for (let j = 0; j < 8; j++) r[j] += a[i0 + i + j];
    let res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
    for (; i < n; i++) res += a[i0 + i];
    return res;
  }
  let n2 = Math.floor(n / 2); n2 -= n2 % 8;
  return 합(a, i0, n2) + 합(a, i0 + n2, n - n2);
}
function 평균(a) { return 합(a) / a.length; }
function 정렬(a) { return Float64Array.from(a).sort(); }
/** 정렬한 값의 np.percentile(linear) */
function 보간(s, q) {
  const n = s.length, v = (n - 1) * (q / 100);
  if (v >= n - 1) return s[n - 1];
  const lo = Math.floor(v), g = v - lo, a = s[lo], b = s[lo + 1], d = b - a;
  return g >= 0.5 ? b - d * (1 - g) : a + d * g;
}
function 백분위(a, q) { return 보간(정렬(a), q); }
function 중앙(a) {
  const s = 정렬(a), n = s.length;
  return n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2;
}
/** 0~255 정수 값들의 셈(값 → 개수)으로 np.percentile — 큰 그림 영역을 정렬하지 않으려고 */
function 셈백분위(셈, n, q) {
  const v = (n - 1) * (q / 100);
  const k = v >= n - 1 ? n - 1 : Math.floor(v);
  const 값 = i => { let c = 0; for (let x = 0; x < 256; x++) { c += 셈[x]; if (i < c) return x; } return 255; };
  if (v >= n - 1) return 값(n - 1);
  const g = v - k, a = 값(k), b = 값(k + 1), d = b - a;
  return g >= 0.5 ? b - d * (1 - g) : a + d * g;
}
const 정수 = Math.trunc;                     // 파이썬 int()
const 열쇠 = b => b.join(",");               // 파이썬 tuple 같음(값으로)
const 가운데y = b => (b[1] + b[3]) / 2;

// ── 열 · 단 차례 ─────────────────────────────────────────────────────
/** [[x0,y0,x1,y1,s]] → [[상자 번호 …] …] 열마다 읽는 차례(열은 오른쪽 → 왼쪽) */
/** `글자검출._협주차례` — 폭 `작` 배 밑 상자가 옆(x 겹침이 좁은 폭의 `겹` 안)에 위아래 0.3 넘게 겹친 짝이 있으면 협주 · 짝 없는 작은 글자도 이어지면 넣음 · 이어진 협주 상자를 x 가운데 가장 큰 틈에서 오른쪽 · 왼쪽 줄로 */
function 협주차례(A, v, 폭, 작 = 0.85, 겹 = 0.2) {
  const 너 = i => A[i][2] - A[i][0], 높 = i => A[i][3] - A[i][1], cx = i => (A[i][0] + A[i][2]) / 2;
  const 짝 = v.map(i => 너(i) < 작 * 폭 && v.some(j => j !== i && 너(j) < 작 * 폭
    && Math.min(A[i][2], A[j][2]) - Math.max(A[i][0], A[j][0]) <= 겹 * Math.min(너(i), 너(j))
    && Math.min(A[i][3], A[j][3]) - Math.max(A[i][1], A[j][1]) > 0.3 * Math.min(높(i), 높(j))
    && 0.6 * Math.max(높(i), 높(j)) <= Math.min(높(i), 높(j))));
  if (짝.some(Boolean)) {
    const c = v.filter((_, k) => 짝[k]).map(cx).sort((p, q) => p - q);
    let d = 0;
    for (let t = 1; t < c.length - 1; t++) if (c[t + 1] - c[t] > c[d + 1] - c[d]) d = t;
    const 선 = (중앙(c.slice(0, d + 1)) + 중앙(c.slice(d + 1))) / 2;
    v.forEach((i, k) => {
      if (!짝[k] && 너(i) < 작 * 폭 && (짝[k - 1] || 짝[k + 1]) && Math.min(A[i][2] - 선, 선 - A[i][0]) <= 겹 * 너(i)) 짝[k] = true;
    });
  }
  const y순 = s => s.map(i => [A[i][1], i]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
  const 차례 = [];
  let k = 0;
  while (k < v.length) {
    let e = k;
    while (e + 1 < v.length && 짝[e + 1] === 짝[k]) e++;
    if (!짝[k]) { 차례.push(...나란차례(A, v.slice(k, e + 1))); k = e + 1; continue; }
    const 덩 = v.slice(k, e + 1), xs = 덩.map(cx).sort((p, q) => p - q);
    if (덩.length < 2) { 차례.push(...덩); k = e + 1; continue; }
    let d = 0;
    for (let t = 1; t < xs.length - 1; t++) if (xs[t + 1] - xs[t] > xs[d + 1] - xs[d]) d = t;
    const 가 = (xs[d] + xs[d + 1]) / 2, 오 = y순(덩.filter(i => cx(i) > 가)), 왼 = y순(덩.filter(i => cx(i) <= 가));
    차례.push(...오, ...왼);
    k = e + 1;
  }
  return 차례;
}

/** `글자검출._나란차례` — 옛 협주 규칙(이웃끼리 위아래 0.3 넘게 겹치면 한 덩이 · 오른쪽 줄 다 → 왼쪽 줄) */
function 나란차례(A, v) {
  const 차례 = [], cx = i => (A[i][0] + A[i][2]) / 2;
  const y순 = s => s.map(i => [A[i][1], i]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
  let k = 0;
  while (k < v.length) {
    let e = k;
    while (e + 1 < v.length && Math.min(A[v[e]][3], A[v[e + 1]][3]) - Math.max(A[v[e]][1], A[v[e + 1]][1])
           > 0.3 * Math.min(A[v[e]][3] - A[v[e]][1], A[v[e + 1]][3] - A[v[e + 1]][1])) e++;
    if (e === k) { 차례.push(v[k]); k++; continue; }
    const 덩 = v.slice(k, e + 1), g = 중앙(덩.map(cx));
    차례.push(...y순(덩.filter(i => cx(i) >= g)), ...y순(덩.filter(i => cx(i) < g)));
    k = e + 1;
  }
  return 차례;
}

function 열묶기(상자) {
  const n = 상자.length;
  if (!n) return [];
  const A = 상자, 부 = [];
  for (let i = 0; i < n; i++) 부.push(i);
  const 뿌 = i => { while (부[i] !== i) { 부[i] = 부[부[i]]; i = 부[i]; } return i; };
  const w = A.map(b => b[2] - b[0]), h = A.map(b => b[3] - b[1]);
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
    const ov = Math.min(A[i][2], A[j][2]) - Math.max(A[i][0], A[j][0]);
    const 틈 = Math.max(A[i][1], A[j][1]) - Math.min(A[i][3], A[j][3]);
    if (ov >= 0.5 * Math.min(w[i], w[j]) && 틈 <= 1.2 * Math.max(h[i], h[j])) {
      const a = 뿌(i), b = 뿌(j);
      if (a !== b) 부[a] = b;
    }
  }
  const 무리 = new Map();
  for (let i = 0; i < n; i++) { const r = 뿌(i); if (!무리.has(r)) 무리.set(r, []); 무리.get(r).push(i); }
  const 최소y = v => Math.min.apply(null, v.map(i => A[i][1]));
  const 덩 = Array.from(무리.values()).map(v => [최소y(v), v]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
  const 가 = v => 중앙(v.map(i => (A[i][0] + A[i][2]) / 2));
  const 폭 = 중앙(w);
  const 합친 = [];
  for (const v of 덩) {
    let 넣음 = false;
    for (const u of 합친) {
      if (Math.abs(가(u) - 가(v)) < 0.5 * 폭 && 최소y(v) >= Math.max.apply(null, u.map(i => A[i][3])) - 0.2 * 폭) {
        u.push(...v); 넣음 = true; break;
      }
    }
    if (!넣음) 합친.push(v.slice());
  }
  const 열들 = 합친.map(v => [-가(v), v]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
  const out = [];
  for (let v of 열들) {
    v = v.map(i => [가운데y(A[i]), i]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
    if (설정.협주짝) { out.push(협주차례(A, v, 설정.협주폭 === 50 ? 폭 : 백분위(w, 설정.협주폭))); continue; }
    const 차례 = [];
    let k = 0;
    while (k < v.length) {
      // 옆으로 나란한 덩이(협주) — 오른쪽 줄 다 → 왼쪽 줄
      let e = k;
      while (e + 1 < v.length && Math.min(A[v[e]][3], A[v[e + 1]][3]) - Math.max(A[v[e]][1], A[v[e + 1]][1])
             > 0.3 * Math.min(A[v[e]][3] - A[v[e]][1], A[v[e + 1]][3] - A[v[e + 1]][1])) e++;
      if (e === k) { 차례.push(v[k]); k++; continue; }
      const 덩이 = v.slice(k, e + 1);
      const g = 중앙(덩이.map(i => (A[i][0] + A[i][2]) / 2));
      const cx = i => (A[i][0] + A[i][2]) / 2;
      const y순 = s => s.map(i => [A[i][1], i]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
      차례.push(...y순(덩이.filter(i => cx(i) >= g)), ...y순(덩이.filter(i => cx(i) < g)));
      k = e + 1;
    }
    out.push(차례);
  }
  return out;
}

const 설정 = { 띠몫: 0.25, 띠자간: 0.15, 띠겹몫: 0.04, 띠점: 0.4, 틀밖몫: 0.2, 거름한도: 0.3, 협주짝: true, 협주폭: 90 };   // 파이썬 같은 이름 값과 같게

/** 열 안 위아래 이웃 글자 사이 틈의 아래 25% 값(글자 높이 배) */
function 열안틈(A, h, 덩이) {
  덩이 = 덩이 || 128;
  if (h <= 0 || !A.length) return 0.0;
  A = A.map((b, i) => [(b[0] + b[2]) / 2, i]).sort((p, q) => p[0] - q[0]).map(p => A[p[1]]);
  const n = A.length, w = A.map(b => b[2] - b[0]), 틈 = [];
  for (let s = 0; s < n; s += 덩이) {
    const e = Math.min(n, s + 덩이);
    let bx0 = Infinity, bx2 = -Infinity;
    for (let i = s; i < e; i++) { bx0 = Math.min(bx0, A[i][0]); bx2 = Math.max(bx2, A[i][2]); }
    const k = [];
    for (let j = 0; j < n; j++) if (A[j][2] > bx0 && A[j][0] < bx2) k.push(j);
    for (let i = s; i < e; i++) {
      let m = Infinity;
      for (const j of k) {
        if (j === i) continue;
        const ov = Math.min(A[i][2], A[j][2]) - Math.max(A[i][0], A[j][0]);
        const dy = A[j][1] - A[i][3];
        if (ov >= 0.5 * Math.min(w[i], w[j]) && dy > -0.5 * h && dy < 1.5 * h && dy < m) m = dy;
      }
      if (isFinite(m)) 틈.push(Math.max(m, 0));
    }
  }
  return 틈.length ? 백분위(틈, 25) / h : 0.0;
}

/** 빈 띠로 단 나누기 → [[상자 번호 …] …] 위 → 아래. 줄: 가로 먹줄 y — 늘 가름 */
function 띠나누기(상자, 몫, 줄) {
  if (!상자.length) return [];
  몫 = 몫 === undefined || 몫 === null ? 설정.띠몫 : 몫;
  줄 = 줄 || [];
  const A = 상자, h = 중앙(A.map(b => b[3] - b[1]));
  const y0 = 정수(Math.min.apply(null, A.map(b => b[1]))), y1 = 정수(Math.ceil(Math.max.apply(null, A.map(b => b[3]))));
  const 덮 = new Int32Array(y1 - y0 + 1);
  for (const b of A) { if (설정.띠점 > 0 && b.length >= 5 && b[4] < 설정.띠점) continue; const a = 정수(b[1]) - y0, c = 정수(Math.ceil(b[3])) - y0; for (let y = Math.max(0, a); y < Math.min(덮.length, c); y++) 덮[y]++; }
  const 빈 = [];
  if (설정.띠겹몫 > 0) {
    const 문 = 정수(설정.띠겹몫 * 백분위(덮, 90));
    for (let y = 0; y < 덮.length; y++) if (덮[y] <= 문) 빈.push(y);
  } else for (let y = 0; y < 덮.length; y++) if (덮[y] === 0) 빈.push(y);
  let 자름 = [];
  for (let i = 0; i < 빈.length;) {
    let j = i;
    while (j + 1 < 빈.length && 빈[j + 1] - 빈[j] <= 1) j++;
    const 길이 = j - i + 1;
    if (길이 >= 몫 * h) 자름.push([y0 + (빈[i] + 빈[j]) / 2, 길이]);
    i = j + 1;
  }
  for (;;) {                                  // 4줄 규칙
    const 끝 = [y0 - 1].concat(자름.map(c => c[0]), [y1 + 1]);
    let 나쁜 = -1;
    for (let k = 0; k < 자름.length; k++) if (Math.min(끝[k + 1] - 끝[k], 끝[k + 2] - 끝[k + 1]) < 4 * h) { 나쁜 = k; break; }
    if (나쁜 < 0) break;
    자름.splice(나쁜, 1);
  }
  if (자름.length && 설정.띠자간 >= 0) {     // ⚠ 4줄 규칙 뒤에
    const 문 = (열안틈(A, h) + 설정.띠자간) * h;
    자름 = 자름.filter(c => c[1] >= 문);
  }
  const ys = Array.from(new Set(자름.map(c => c[0]).concat(줄.map(Number)))).sort((p, q) => p - q);
  const 띠 = A.map(b => { const cy = 가운데y(b); let k = 0; while (k < ys.length && ys[k] < cy) k++; return k; });
  const out = [];
  for (let k = 0; k <= ys.length; k++) {
    const v = [];
    띠.forEach((t, i) => { if (t === k) v.push(i); });
    if (v.length) out.push(v);
  }
  return out;
}

/** 단(띠) 위 → 아래, 단마다 열 오른쪽 → 왼쪽 — [[상자 번호 …] 열마다] */
function 차례(상자, 줄) {
  const out = [];
  for (const 띠 of 띠나누기(상자, null, 줄)) {
    const sub = 띠.map(i => 상자[i]);
    열묶기(sub).forEach(열 => out.push(열.map(j => 띠[j])));
  }
  return out;
}

/** 열 하나의 상자 번호들 → 분류기에 줄 상자(채움 가로 0.63 · 세로 0.78 · 사방 4px 은 미리 뺌) */
function 오릴상자(상자, 열) {
  const A = 열.map(i => 상자[i]);
  const w = A.map(b => b[2] - b[0]), h = A.map(b => b[3] - b[1]);
  const mh = 중앙(h), 큰 = h.map(v => v >= 0.7 * mh);
  return A.map((b, k) => {
    const 같 = i => 큰[i] === 큰[k];
    let rw = 중앙(w.filter((_, i) => 같(i))), rh = 중앙(h.filter((_, i) => 같(i)));
    rw = Math.max(rw, w[k]); rh = Math.max(rh, h[k]);
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, hw = rw / 0.63 / 2, hh = rh / 0.78 / 2;
    return [정수(cx - hw) + 4, 정수(cy - hh) + 4, 정수(cx + hw) - 4, 정수(cy + hh) - 4];
  });
}

// ── 가로 먹줄 · 본문 틀 ──────────────────────────────────────────────
const k0 = v => Math.max(0, 정수(v));          // ⚠ 슬라이스 끝도 0 이상

/** {먹, 덮}(Uint8Array W×H) — 상자 자리를 지운 먹 · 상자 자리 */
function 먹판(g, 상자) {
  const W = g.너비, H = g.높이, v = g.값;
  const 셈영역 = (셈, x0, y0, x1, y1) => {
    x0 = Math.min(W, x0); x1 = Math.min(W, x1); y0 = Math.min(H, y0); y1 = Math.min(H, y1);
    let n = 0;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { 셈[v[y * W + x]]++; n++; }
    return n;
  };
  const 안셈 = new Float64Array(256), 획셈 = new Float64Array(256);
  const minx = Math.min.apply(null, 상자.map(b => b[0])), miny = Math.min.apply(null, 상자.map(b => b[1]));
  const maxx = Math.max.apply(null, 상자.map(b => b[2])), maxy = Math.max.apply(null, 상자.map(b => b[3]));
  const n안 = 셈영역(안셈, k0(minx), k0(miny), k0(maxx), k0(maxy));
  let n획 = 0;
  for (const b of 상자.slice(0, 200)) n획 += 셈영역(획셈, k0(b[0]), k0(b[1]), k0(b[2]), k0(b[3]));
  let 문;
  if (n안 && n획) 문 = (셈백분위(안셈, n안, 75) + 셈백분위(획셈, n획, 5)) / 2;
  else { const 모두 = new Float64Array(256); 셈영역(모두, 0, 0, W, H); 문 = 셈백분위(모두, W * H, 90) * 0.6; }
  const 덮 = new Uint8Array(W * H), 먹 = new Uint8Array(W * H);
  for (const b of 상자) {
    const x0 = k0(b[0]), x1 = Math.min(W, k0(Math.ceil(b[2]))), y0 = k0(b[1]), y1 = Math.min(H, k0(Math.ceil(b[3])));
    for (let y = y0; y < y1; y++) 덮.fill(1, y * W + x0, y * W + Math.max(x0, x1));
  }
  for (let i = 0; i < W * H; i++) 먹[i] = v[i] < 문 && !덮[i] ? 1 : 0;
  return { 먹, 덮, 너비: W, 높이: H };
}

/** 1 차원 불 배열을 r 칸씩 불림 */
function 옆불림(m, r) {
  const n = m.length, out = Uint8Array.from(m);
  for (let i = 0; i < n; i++) if (m[i]) for (let d = 1; d <= r; d++) { if (i + d < n) out[i + d] = 1; if (i - d >= 0) out[i - d] = 1; }
  return out;
}

/** x ± 창 안에서 y0 ~ y1 의 반 넘게 먹이 이어진 세로줄 가운데 가장 바깥 것의 x · 없으면 null */
function 세로줄찾기(판, x, y0, y1, 창, 바깥) {
  const W = 판.너비, H = 판.높이, 먹 = 판.먹;
  const a = Math.max(0, 정수(x - 창)), b = Math.min(W, 정수(x + 창) + 1);
  y0 = Math.max(0, 정수(y0)); y1 = Math.min(H, 정수(y1));
  if (b - a < 7 || y1 - y0 < 10) return null;
  const 셈 = new Int32Array(b - a);
  for (let y = y0; y < y1; y++) {
    const 줄 = 옆불림(먹.subarray(y * W + a, y * W + b), 3);
    for (let i = 0; i < b - a; i++) 셈[i] += 줄[i];
  }
  const 된 = [];
  for (let i = 0; i < b - a; i++) if (셈[i] / (y1 - y0) >= 0.5) 된.push(i);
  if (!된.length) return null;
  return a + (바깥 < 0 ? 된[0] : 된[된.length - 1]);
}

/** 가로 먹줄 [[y, x0, x1]] — 줄마다 이어진 가로 구간. 판: 미리 센 `먹판` 결과 */
function 가로줄들(g, 상자, 몫, 판) {
  몫 = 몫 || 0.4;
  if (!상자.length) return [];
  판 = 판 || 먹판(g, 상자);
  const W = g.너비, H = g.높이, 먹 = 판.먹, 덮 = 판.덮;
  const h = 중앙(상자.map(b => b[3] - b[1]));
  const xa = Math.max(0, 정수(Math.min.apply(null, 상자.map(b => b[0])))), xb = Math.min(W, 정수(Math.ceil(Math.max.apply(null, 상자.map(b => b[2])))));
  if (xb - xa < 4 * h) return [];
  const L = xb - xa, b = Math.max(2, 정수(h / 2));
  // 열마다 먹 · 덮 누적(행) — 띠 안 열의 먹 수 · 덮임을 바로
  const 먹누 = new Int32Array((H + 1) * L), 덮누 = new Int32Array((H + 1) * L);
  for (let y = 0; y < H; y++) for (let i = 0; i < L; i++) {
    먹누[(y + 1) * L + i] = 먹누[y * L + i] + 먹[y * W + xa + i];
    덮누[(y + 1) * L + i] = 덮누[y * L + i] + 덮[y * W + xa + i];
  }
  const out = [];
  const 걸음 = Math.max(1, 정수(b / 4));
  const m0 = new Uint8Array(L), 두께 = new Int32Array(L), 이음 = new Uint8Array(L), lab = new Int32Array(L);
  for (let y = 0; y + b <= H; y += 걸음) {
    let 있음 = false;
    for (let i = 0; i < L; i++) { 두께[i] = 먹누[(y + b) * L + i] - 먹누[y * L + i]; m0[i] = 두께[i] > 0 ? 1 : 0; if (m0[i]) 있음 = true; }
    if (!있음) continue;
    const m = 옆불림(m0, 3);
    let n = 0;
    for (let i = 0; i < L; i++) {
      이음[i] = m[i] || 덮누[(y + b) * L + i] - 덮누[y * L + i] > 0 ? 1 : 0;
      lab[i] = 이음[i] ? (i && 이음[i - 1] ? n : ++n) : 0;
    }
    const 길 = new Int32Array(n + 1), 먹수 = new Int32Array(n + 1);
    let 켠 = 0;
    for (let i = 0; i < L; i++) { 길[lab[i]]++; if (m[i]) { 먹수[lab[i]]++; 켠++; } }
    const 두꺼운 = [];
    for (let i = 0; i < L; i++) if (두께[i] > 0) 두꺼운.push(두께[i]);
    if (!두꺼운.length || 중앙(두꺼운) > 0.3 * b) continue;
    const 긴 = [], 토막 = new Uint8Array(n + 1);
    for (let t = 1; t <= n; t++) {
      if (길[t] >= 몫 * L && 먹수[t] >= 0.5 * 길[t]) 긴.push(t);
      if (길[t] >= 0.15 * L && 먹수[t] >= 0.5 * 길[t]) 토막[t] = 1;
    }
    if (긴.length) {
      let lo = -1, hi = -1;
      for (let i = 0; i < L; i++) if (토막[lab[i]] && lab[i]) { if (lo < 0) lo = i; hi = i; }
      out.push([y + b / 2, xa + lo, xa + hi + 1]);
    } else if (켠 / L >= 0.5) {
      let 얇 = 0;                               // 점선 줄은 세 줄 높이 안에 몰림
      if (b > 2) for (let r = 0; r + 2 < b; r++) {
        let c = 0;
        for (let i = 0; i < L; i++) {
          const o = xa + i;
          if (먹[(y + r) * W + o] || 먹[(y + r + 1) * W + o] || 먹[(y + r + 2) * W + o]) c++;
        }
        얇 = Math.max(얇, c / L);
      }
      if (얇 >= 0.3) {
        let lo = -1, hi = -1;
        for (let i = 0; i < L; i++) if (m[i]) { if (lo < 0) lo = i; hi = i; }
        out.push([y + b / 2, xa + lo, xa + hi + 1]);
      }
    }
  }
  const 묶음 = [];
  for (const v of out) {
    if (묶음.length && v[0] - 묶음[묶음.length - 1][묶음[묶음.length - 1].length - 1][0] <= b) 묶음[묶음.length - 1].push(v);
    else 묶음.push([v]);
  }
  return 묶음.map(v => [평균(v.map(t => t[0])), Math.min.apply(null, v.map(t => t[1])), Math.max.apply(null, v.map(t => t[2]))]);
}

function 가로줄(g, 상자, 몫) { return 가로줄들(g, 상자, 몫).map(l => l[0]); }

/** 가로 먹줄 가운데 광곽 윗 · 아랫줄 → 본문 틀 [x0, y0, x1, y1] · 못 찾으면 null */
function 본문틀(상자, 줄, 판) {
  if (!상자.length || !줄.length) return null;
  const A = 상자.map(b => [b[0], b[1], b[2], b[3], b.length > 4 ? b[4] : 1.0]);
  const 높은 = A.filter(b => b[4] >= 0.5);
  const 좋 = 높은.length >= 10 ? 높은 : A;
  const cy = 좋.map(b => (b[1] + b[3]) / 2), cx = 좋.map(b => (b[0] + b[2]) / 2);
  const sx = 정렬(cx), a = 보간(sx, 5), z = 보간(sx, 95);
  const 덮음 = l => (Math.min(z, l[2]) - Math.max(a, l[1])) / Math.max(1.0, z - a);
  const 몫 = f => cy.filter(f).length / cy.length;
  const 위0 = 줄.filter(l => 몫(y => y < l[0]) <= 설정.틀밖몫 && 몫(y => y > l[0]) >= 0.5);
  const 아래0 = 줄.filter(l => 몫(y => y > l[0]) <= 설정.틀밖몫 && 몫(y => y < l[0]) >= 0.5);
  const 짝 = (l, 들) => 들.some(k => Math.abs(l[1] - k[1]) <= 0.03 * Math.max(1.0, z - a) && Math.abs(l[2] - k[2]) <= 0.03 * Math.max(1.0, z - a));
  const 위 = 위0.filter(l => 덮음(l) >= 0.85 || (덮음(l) >= 0.6 && 짝(l, 아래0)));
  const 아래 = 아래0.filter(l => 덮음(l) >= 0.85 || (덮음(l) >= 0.6 && 짝(l, 위0)));
  let T = null, B = null;
  위.forEach(l => { if (!T || l[0] < T[0]) T = l; });
  아래.forEach(l => { if (!B || l[0] > B[0]) B = l; });
  const 사이 = (y0, y1) => 몫(y => y > y0 && y < y1);
  if (T && 줄.some(l => l[0] < T[0] && 사이(l[0], T[0]) > 0.03)) T = null;
  if (B && 줄.some(l => l[0] > B[0] && 사이(B[0], l[0]) > 0.03)) B = null;
  if (!T && !B) return null;
  let x0 = -Infinity, x1 = Infinity;
  if (T && B) {
    x0 = Math.min(T[1], B[1]); x1 = Math.max(T[2], B[2]);
    if (판) {
      const 창 = 2.5 * 중앙(좋.map(b => b[3] - b[1]));
      x0 = 세로줄찾기(판, x0, T[0], B[0], 창, -1); x1 = 세로줄찾기(판, x1, T[0], B[0], 창, +1);
      if (x0 === null) x0 = -Infinity;
      if (x1 === null) x1 = Infinity;
    }
  }
  return [x0, T ? T[0] : -Infinity, x1, B ? B[0] : Infinity];
}

/** 좌우 끝으로 빼게 될 열이 본문 열과 보통 열 간격으로 붙어 있으면 그쪽 끝은 안 씀 → [x0, x1] */
function 옆열지킴(상자, x0, x1, y0, y1, m) {
  const cx = 상자.map(b => (b[0] + b[2]) / 2), cy = 상자.map(가운데y), hs = 상자.map(b => b[3] - b[1]);
  const w = 중앙(상자.map(b => b[2] - b[0])), mh = 중앙(hs);
  const xs = 정렬(cx.filter((_, i) => cy[i] >= y0 - m && cy[i] <= y1 + m && hs[i] >= 0.7 * mh));
  if (xs.length < 2) return [x0, x1];
  const 열 = [[xs[0]]];
  for (let i = 1; i < xs.length; i++) {
    if (xs[i] - 열[열.length - 1][열[열.length - 1].length - 1] > 0.5 * w) 열.push([xs[i]]);
    else 열[열.length - 1].push(xs[i]);
  }
  const 가 = 열.map(중앙);
  const 안 = 가.filter(v => v >= x0 - m && v <= x1 + m);
  if (안.length < 2) return [x0, x1];
  const 간격 = 중앙(안.slice(1).map((v, i) => v - 안[i]));
  const 왼 = 가.filter(v => v < x0 - m), 오 = 가.filter(v => v > x1 + m);
  const 안최소 = Math.min.apply(null, 안), 안최대 = Math.max.apply(null, 안);
  if (왼.length && 안최소 - Math.max.apply(null, 왼) < 1.25 * 간격) x0 = -Infinity;
  if (오.length && Math.min.apply(null, 오) - 안최대 < 1.25 * 간격) x1 = Infinity;
  return [x0, x1];
}

/** 틀 밖으로 뺀 상자 가운데 지킬 것 — 윗줄 위의 외딴 가로 한 줄 · 본문만 하거나 큰 글자 */
function 가로머리줄(상자, 안, 틀, h) {
  const 남 = new Set(안.map(열쇠));
  const 밖 = 상자.filter(b => !남.has(열쇠(b))).map(b => [가운데y(b), b]).sort((p, q) => p[0] - q[0]).map(p => p[1]);
  const xs = 상자.map(b => b[0]).concat(상자.map(b => b[2]));
  const 너비 = Math.min(틀[2], Math.max.apply(null, xs)) - Math.max(틀[0], Math.min.apply(null, xs));
  let out = [], 줄 = [];
  for (const b of 밖.concat([null])) {
    if (b !== null && (!줄.length || 가운데y(b) - 가운데y(줄[0]) <= 0.6 * h)) { 줄.push(b); continue; }
    if (줄.length >= 8) {
      const 너 = Math.max.apply(null, 줄.map(c => c[2])) - Math.min.apply(null, 줄.map(c => c[0]));
      let 폭합 = 0;
      for (const c of 줄) 폭합 += c[2] - c[0];
      const 촘촘 = 폭합 / Math.max(1.0, 너);
      const c = 평균(줄.map(가운데y)), 줄s = new Set(줄.map(열쇠));
      const 이웃 = 밖.filter(d => !줄s.has(열쇠(d)) && Math.abs(가운데y(d) - c) < 1.5 * h).length;
      if (너 >= 0.5 * 너비 && 촘촘 >= 0.4 && 이웃 < 2 && c < 틀[1]) out = out.concat(줄);
    }
    줄 = b !== null ? [b] : [];
  }
  const 된 = new Set(out.map(열쇠));
  return out.concat(밖.filter(b => !된.has(열쇠(b)) && 가운데y(b) < 틀[1] && b[3] - b[1] >= 0.9 * h));
}

/** 검출 상자 → {상자: 남길 상자들, 까닭}. 광곽 틀 밖 상자를 뺌 — 못 하면 전부 그대로 */
function 본문거르기(g, 상자) {
  if (상자.length < 10) return { 상자, 까닭: "상자 적음 — 그대로" };
  const 판 = 먹판(g, 상자);
  const 틀0 = 본문틀(상자, 가로줄들(g, 상자, 0.4, 판), 판);
  if (!틀0) return { 상자, 까닭: "틀 없음 — 그대로" };
  let [x0, y0, x1, y1] = 틀0;
  const h = 중앙(상자.map(b => b[3] - b[1])), m = 0.3 * h;
  [x0, x1] = 옆열지킴(상자, x0, x1, y0, y1, m);
  const 틀 = [x0, y0, x1, y1];
  let 안 = 상자.filter(b => { const cx = (b[0] + b[2]) / 2, cy = 가운데y(b); return x0 - m <= cx && cx <= x1 + m && y0 - m <= cy && cy <= y1 + m; });
  안 = 안.concat(가로머리줄(상자, 안, 틀, h));
  const 뺌 = 상자.length - 안.length;
  if (뺌 > 설정.거름한도 * 상자.length || 안.length < 10) return { 상자, 까닭: "틀 밖 " + 뺌 + "/" + 상자.length + " 너무 많음 — 그대로" };
  return { 상자: 안, 까닭: "틀 밖 " + 뺌 + "/" + 상자.length + " 뺌" };
}

// ── 읽기 ─────────────────────────────────────────────────────────────
/** 오릴 상자 → 분류기에 보낼 상자(그림 안 · 폭 1 이상) — 서버 `/api/boxes` 는 그림 밖을 받지 않음 */
function 그림안(g, b) {
  const x0 = Math.min(g.너비 - 1, Math.max(0, b[0])), y0 = Math.min(g.높이 - 1, Math.max(0, b[1]));
  return [x0, y0, Math.max(x0 + 1, Math.min(g.너비, b[2])), Math.max(y0 + 1, Math.min(g.높이, b[3]))];
}

// `글자검출.줄거름` — 글자 열이 보통 자간으로 건너가는 가로줄(비친 줄 · 도장 테)은 단 가름에서 뺌. false = 끔
let 줄거름 = true;

/** `글자검출._글자줄뺌` — 줄 y 위아래 글자 사이 틈이 최소 쌍 넘고 아래 25% 가 글자 높이의 몫 밑이면 뺌.
 *  겹 = 줄 아래 1.5 자 안 글자마다 · 이웃 = 줄을 사이에 둔 바로 이웃끼리만(가로지르면 0 · 문턱에 `열안틈` 을 더함) — 어느 쪽이든 밑이면 뺌 */
function 글자줄뺌(상자, 줄, 최소 = 3, 몫 = 0.2) {
  const h = 중앙(상자.map(b => b[3] - b[1])), w = 상자.map(b => b[2] - b[0]), out = [];
  const 이어짐 = (틈, 문) => 틈.length >= 최소 && 백분위(틈, 25) < 문 * h, 이웃문 = 몫 + 열안틈(상자, h);
  for (const y of 줄) {
    const 겹 = [], 이웃 = [];
    상자.forEach((bj, j) => {
      if (!(bj[1] < y + 1.5 * h && bj[3] > y - 1.5 * h)) return;
      if (bj[1] < y - 0.3 * h) { if (bj[3] > y + 0.3 * h) 이웃.push(0); return; }
      let 위 = -Infinity, 바로 = -1;
      상자.forEach((bi, i) => {
        if (!(Math.min(bi[2], bj[2]) - Math.max(bi[0], bj[0]) >= 0.5 * Math.min(w[i], w[j]))) return;
        if (bi[3] <= y + 0.3 * h && bi[3] > y - 1.5 * h && bi[3] > 위) 위 = bi[3];
        if (bi[1] < bj[1] && (바로 < 0 || bi[3] > 상자[바로][3])) 바로 = i;      // 바로 위 글자
      });
      if (위 > -Infinity) 겹.push(bj[1] - 위);
      const k = 바로 < 0 ? null : 상자[바로];
      if (k && k[1] < y - 0.3 * h && k[3] <= y + 0.3 * h && k[3] > y - 1.5 * h) 이웃.push(bj[1] - k[3]);
    });
    if (!(이어짐(겹, 몫) || 이어짐(이웃, 이웃문))) out.push(y);
  }
  return out;
}

/** 찾은 상자 → 열마다 {글자, 확신, 상자(오릴 상자), 원(검출 상자), 열} · 상자가 없으면 null.
 *  모델: `읽기.js` 모델 꼴({읽기(g, boxes) → {초, 중, 종, 확신}, 글자(l, v, t)}) */
async function 상자읽기(모델, g, 상자) {
  if (!상자.length) return null;
  const 가로 = 가로줄(g, 상자);
  const 열들 = 차례(상자, 줄거름 && 가로.length ? 글자줄뺌(상자, 가로) : 가로);
  const 모두 = [], 자리 = [], 원 = [];
  열들.forEach((열, c) => { 오릴상자(상자, 열).forEach((b, j) => { 모두.push(b); 자리.push(c); 원.push(상자[열[j]]); }); });
  const r = await 모델.읽기(g, 모두.map(b => 그림안(g, b)));
  const 줄 = 열들.map((_, c) => ({ 글자: [], 확신: [], 상자: [], 원: [], 열: c }));
  모두.forEach((b, k) => {
    const z = 줄[자리[k]];
    z.글자.push(모델.글자(r.초[k], r.중[k], r.종[k], r.방점 ? r.방점[k] : 0)); z.확신.push(+r.확신[k]); z.상자.push(b); z.원.push(원[k]);
  });
  return 줄.filter(z => z.글자.length);
}

// `글자검출.작은글자` — 본문만 읽을 때 쪽 상자 높이 · 너비 중앙값의 이 몫 밑인 상자(절 번호 · 독음)를 읽은 뒤 뺌(작은남김은 남김). null = 끔
let 작은글자 = [0.6, 0.7];
const 작은남김 = ["々", "○"];
// `글자검출.좁은열` — 한두 글자뿐인 열의 상자가 모두 쪽 상자 너비 중앙값의 이 몫 밑이면 열을 뺌(열 사이 절 번호). 0 = 끔
let 좁은열 = 0.6;
// `글자검출.이음틈` — 작은 글자라도 열 안 위아래 보통 글자 사이에 이 몫(× 상자 높이 중앙값) 밑의 틈으로 이어지면 본문(작은 토) · 0 = 끔
let 이음틈 = 0.5;
const 이음확신 = 0.9;   // `글자검출.이음확신`

/** `글자검출._한글음절` — 초성 + 중성이 다 있는 한글 음절(채움 중성뿐인 조각 · 한자 · 부호는 아님) */
function 한글음절(c) {
  const d = String(c).normalize("NFD");
  return d.length >= 2 && d.charCodeAt(0) >= 0x1100 && d.charCodeAt(0) <= 0x115E && d.charCodeAt(1) >= 0x1161 && d.charCodeAt(1) <= 0x11A7;
}

/** `글자검출._이어진작은` — 한 열의 작은 글자 덩이 가운데 위(와 아래 — 열 끝이면 위만) 보통 글자에 바로 이어진 것의 번호 */
function 이어진작은(b, 작은표, hm, wm, 글, 확) {
  const n = b.length, 남 = new Set();
  let j = 0;
  while (j < n) {
    if (!작은표[j]) { j++; continue; }
    let e = j;
    while (e + 1 < n && 작은표[e + 1]) e++;
    if (j > 0) {
      const 이웃 = e < n - 1 ? [j - 1, e + 1] : [j - 1];
      const cx = 이웃.reduce((a, t) => a + (b[t][0] + b[t][2]) / 2, 0) / 이웃.length;
      let 됨 = true;
      for (let t = j - 1; t < Math.min(e + 1, n - 1); t++) if (!(b[t + 1][1] - b[t][3] < 이음틈 * hm)) 됨 = false;
      let 가 = 0;
      for (let t = j; t <= e; t++) 가 += (b[t][0] + b[t][2]) / 2;
      if (!(Math.abs(가 / (e + 1 - j) - cx) < 0.5 * wm)) 됨 = false;                 // 덩이 가운데(한 칸에 나란한 두 줄 토)
      if (됨) for (let t = j; t <= e; t++) if (!글 || (한글음절(글[t]) && 확[t] >= 이음확신)) 남.add(t);
    }
    j = e + 1;
  }
  return 남;
}

/** `글자검출.작은글자뺌` — 줄(열마다 {글자, 확신, 상자, 원, 열}) → 작은 글자를 뺀 줄(빈 열은 뺌) */
function 작은글자뺌(줄) {
  if (!작은글자) return 줄;
  const 원 = [];
  줄.forEach(z => z.원.forEach(b => 원.push(b)));
  if (원.length < 10) return 줄;
  const hm = 중앙(원.map(b => b[3] - b[1])), wm = 중앙(원.map(b => b[2] - b[0]));
  const out = [];
  for (const z of 줄) {
    const 작은표 = z.글자.map((c, j) => { const b = z.원[j]; return !작은남김.includes(c) && b[3] - b[1] < 작은글자[0] * hm && b[2] - b[0] < 작은글자[1] * wm; });
    const 이음 = 이음틈 ? 이어진작은(z.원, 작은표, hm, wm, z.글자, z.확신) : new Set();
    const k = [];
    z.글자.forEach((c, j) => { if (!작은표[j] || 이음.has(j)) k.push(j); });
    if (k.length && 좁은열 && k.length <= 2 && k.every(j => !작은남김.includes(z.글자[j]) && z.원[j][2] - z.원[j][0] < 좁은열 * wm)) continue;
    if (k.length) out.push({ 글자: k.map(j => z.글자[j]), 확신: k.map(j => z.확신[j]), 상자: k.map(j => z.상자[j]), 원: k.map(j => z.원[j]), 열: z.열 });
  }
  return out;
}

// ── 윗주(`윗주.py` 짝) — 영역 지정 '영역' 모드: 서버 `/api/detect` 의 윗주 표지로 갈라 읽은 윗주를 본문 글자에 붙임 ──
const 윗주본문먼저 = true;   // `윗주.본문먼저`

/** `윗주.붙이기` — 윗주 글자마다 그 왼쪽 본문 글자(위아래 겹침 최대 · 윗주 높이의 0.2 넘게)에 붙임 → 열마다 글자마다 [[가운데 y, 글자, 확신, 상자]] */
function 윗주붙이기(줄, 윗줄) {
  const 본 = [];
  줄.forEach((z, i) => z.원.forEach((m, j) => 본.push([i, j, m])));
  const 붙음 = 줄.map(z => z.글자.map(() => []));
  윗줄.forEach(z => z.글자.forEach((c, k) => {
    const b = z.원[k], f = +z.확신[k], cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    let best = null, bs = 0;
    for (const [i, j, m] of 본) {
      const mw = m[2] - m[0];
      if (!(m[0] - 0.3 * mw <= b[0] && b[0] <= m[2] + 1.2 * mw && cx > (m[0] + m[2]) / 2)) continue;   // 윗주는 본문 글자 오른쪽(세로쓰기)
      const 겹 = Math.min(b[3], m[3]) - Math.max(b[1], m[1]);
      if (겹 > bs) { best = [i, j]; bs = 겹; }
    }
    if (best && bs > 0.2 * (b[3] - b[1])) 붙음[best[0]][best[1]].push([cy, c, f, [0, 1, 2, 3].map(t => Math.trunc(b[t]))]);
  }));
  return 붙음;
}

/** `윗주.열상자` — 한 열(띄움 없음): 부호(뺄)를 빼고 윗주를 묶음 뒤에 끼움 → {글자, 확신, 상자, 윗주표} · 뺀 부호의 윗주는 앞(없으면 뒤) 글자로 */
function 윗주열(글, 확, 상자, 윗, 뺄) {
  뺄 = 뺄 || [];
  const 남 = [], w = [];
  let 밀린 = [];
  for (let k = 0; k < 글.length; k++) {
    if (뺄.indexOf(글[k]) >= 0) {
      if (w.length) w[w.length - 1] = w[w.length - 1].concat(윗[k]); else 밀린 = 밀린.concat(윗[k]);
      continue;
    }
    남.push(k); w.push(밀린.concat(윗[k])); 밀린 = [];
  }
  const g = 남.map(k => 글[k]), f = 남.map(k => 확[k]), b = 남.map(k => 상자[k]);
  const G = [], F = [], B = [], T = [];
  const n = g.length;
  let k = 0;
  while (k < n) {
    let j = k;
    while (w[k].length && j + 1 < n && w[j + 1].length) j++;
    const 본 = [], 덧 = [];
    for (let t = k; t <= j; t++) 본.push([g[t], f[t], b[t], false]);
    for (let t = k; t <= j; t++) w[t].slice().sort((p, q) => p[0] - q[0]).forEach(x => 덧.push([x[1], x[2], x[3], true]));
    (윗주본문먼저 ? 본.concat(덧) : 덧.concat(본)).forEach(x => { G.push(x[0]); F.push(x[1]); B.push(x[2]); T.push(x[3]); });
    k = j + 1;
  }
  return { 글자: G, 확신: F, 상자: B, 윗주표: T };
}

/** 검출 상자들 → {줄, 까닭} — 본문만이면 광곽 틀 밖 상자를 먼저 빼고, 읽은 뒤 작은 글자도 뺌 */
async function 읽기(모델, g, 상자, 본문만) {
  let 까닭 = 본문만 === false ? "끔" : "상자 없음";
  if (상자.length && 본문만 !== false) { const r = 본문거르기(g, 상자); 상자 = r.상자; 까닭 = r.까닭; }
  let 줄 = await 상자읽기(모델, g, 상자);
  if (줄 && 본문만 !== false && 모델.작은글자뺌 !== false) { 줄 = 작은글자뺌(줄); if (!줄.length) 줄 = null; }   // 모델이 끄면(중세) 남김
  return { 줄, 까닭 };
}

전역.옛한글검출 = {
  설정, 열묶기, 열안틈, 띠나누기, 차례, 오릴상자, 먹판, 가로줄들, 가로줄, 세로줄찾기, 본문틀, 옆열지킴, 가로머리줄, 본문거르기,
  상자읽기, 읽기, 그림안, 작은글자뺌, 글자줄뺌, 윗주붙이기, 윗주열,
  줄거름: (v) => { if (v !== undefined) 줄거름 = v; return 줄거름; },
  작은글자: (v) => { if (v !== undefined) 작은글자 = v; return 작은글자; },
  좁은열: (v) => { if (v !== undefined) 좁은열 = v; return 좁은열; },
  이음틈: (v) => { if (v !== undefined) 이음틈 = v; return 이음틈; },
  _속: { 합, 평균, 백분위, 중앙, 셈백분위 },
};
})(typeof self !== "undefined" ? self : this);
