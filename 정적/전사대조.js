/*
 * 전사대조 — '페이지:' 편집 창에서 전사된 글을 스캔과 맞대어 틀렸을 만한 자리를 편집 상자 안에 칠함.
 *
 * 편집 도구모음의 '전사대조' 단추. 셈은 서버, 이 파일은 화면(칠하기 · 후보 목록 · 바꾸기 · 되돌리기)만.
 * 단추 · 띠 · 로그는 `공용.js`(`window.옛한글OCR`).
 */
(function (전역) {
"use strict";
if (typeof document === "undefined") return;
var 공 = 전역.옛한글OCR;
if (!공 || !공.들임("교정", "전사대조", "지금 편집 상자의 전사문을 이 쪽 원문 이미지와 맞대어 틀렸을 만한 글자를 짚습니다", 시작, { 아이콘: true })) return;

var 편집상자 = 공.편집상자, 지금쪽 = 공.지금쪽, 보이나 = 공.보이나, 편집글 = 공.편집글;

var 판, 깔개 = null, 후보들 = [], 어긋남보기 = false, 끝난것보기 = false, 목록보임 = true, 띠쪽 = null;
var 고친차례 = [];                   // 바꾸기 · 넣기 한 차례(마지막 것부터 되돌림)
var 뺀열들 = [], 뺀열보기 = false, 고른뺀열 = null;   // 맞대기가 흔들려 뺀 열의 원문 구간 {시작, 끝, 차례, 끝차례, 단, 앞, 뒤, 글자수}
var 감시 = null;                     // 칠 판(깔개)이 없을 때(문법 강조) 고친 자리를 따라가는 시계
// 합의 = 글자 상자를 조금 움직여 읽어도 같은 것. 아닌 것은 대개 자르기 실수라 접어 둠
/** 두 글자 사이 자리에 넣는 후보(누락 · 빠진 띄어쓰기) — 원문 범위가 비어 있음 */
function 끼움(c) { return c.갈래 === "누락" || c.갈래 === "띄움" && c.스캔 !== ""; }
function 확실(c) { return c.합의 !== false && c.갈래 !== "빠짐" && c.갈래 !== "더들어감"; }
function 보일것(c) { return 어긋남보기 || 확실(c); }
function 바꿀수(c) { return c.갈래 === "글자수" || c.갈래 === "띄움" && !끼움(c) || (c.갈래 === "서식" || c.갈래 === "바뀜" || c.갈래 === "모르는자모" || c.갈래 === "방점") && c.스캔; }
function 넣을수(c) { return 끼움(c) && c.스캔; }
function 되돌릴수(c) { return (c.끝남 === "바꿈" || c.끝남 === "넣음") && !!c.고친; }

var 이름 = { "바뀜": "글자가 다름", "모르는자모": "모르는 자모", "깨진글자": "깨진 글자", "누락": "전사문에 글자 누락 의심", "글자수": "글자 수가 다름", "빠짐": "원문 이미지에 글자가 더 있음", "더들어감": "전사문에 글자가 더 있음", "방점": "방점이 다름", "띄움": "띄어쓰기가 다름", "서식": "서식이 다름" };
var 서식이름 = { "빠짐": "서식 빠짐", "덧붙음": "서식 잘못 붙음", "종류": "서식 종류가 다름", "범위": "서식 범위가 다름" };
var 짧은이름 = { "바뀜": "글자 다름", "모르는자모": "모르는 자모", "깨진글자": "깨진 글자", "누락": "누락 · 글자 수 어긋남", "방점": "방점 다름", "띄움": "띄어쓰기 다름", "서식": "서식 다름" };
var 색 = { "바뀜": "rgba(255,80,80,.40)", "모르는자모": "rgba(255,160,0,.40)", "깨진글자": "rgba(170,80,255,.38)", "누락": "rgba(80,140,255,.35)", "글자수": "rgba(80,140,255,.35)", "빠짐": "rgba(80,140,255,.35)", "더들어감": "rgba(80,140,255,.35)", "방점": "rgba(0,170,120,.38)", "띄움": "rgba(0,170,210,.42)", "서식": "rgba(200,90,200,.30)" };
var 빗금 = "repeating-linear-gradient(135deg,rgba(230,160,0,.38) 0 4px,transparent 4px 8px)";

var 서수 = ["첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째", "일곱째", "여덟째", "아홉째", "열째"];
function 째(n) { return n <= 10 ? 서수[n - 1] : n < 20 ? "열" + (n === 11 ? "한째" : n === 12 ? "두째" : 서수[n - 11]) : n + "번째"; }
/** 스캔에서 읽은 차례와 전사문 차례가 달라 전사문 차례로 맞댄 쪽 — 글 차례가 틀린 전사일 수도 있으니 자리를 알림 */
function 차례알림(조각) {
  return "원문 이미지에서 읽은 차례와 전사문의 차례가 달라 전사문 차례로 맞댔습니다. 글의 차례가 맞는지 보세요: "
         + 조각.slice(0, 3).map(function (t) { return "‘" + t + "…’"; }).join(" · ") + (조각.length > 3 ? " 외 " + (조각.length - 3) + "곳" : "");
}

/** '윗단 오른쪽 넷째~다섯째 열 「녀ᄅᆞᆷ의…ᄒᆞ니라」 19자' */
/** 상자를 못 받은 1 ~ 2자 덩이 — 목록에는 안 올리고 편집 상자 빗금으로만 */
function 짧은뺀열(g) { return g.상자없음 && g.글자수 < 3; }
function 뺀열이름(g) {
  return (g.단 ? g.단 + " " : "") + "오른쪽 " + 째(g.차례) + (g.끝차례 > g.차례 ? "~" + 째(g.끝차례) : "") + " 열 "
    + "「" + g.앞 + (g.뒤 ? "…" + g.뒤 : "") + "」 " + g.글자수 + "자";
}

/** 맞댄 결과 · 걸린 시간 */
function 로그본문(살핀, 답, 때, 처음) {
  var 줄 = [];
  if (살핀) 줄.push(["판형 살핀 값", 공.판형글(살핀.단)
                       + (살핀.자간비 ? " · 자간비 " + 살핀.자간비.toFixed(3) : " · 자간비 없음(기본값)")
                       + (살핀.판짜임 ? " · 판짜임 " + JSON.stringify(살핀.판짜임) : "")]);
  if (답 && !답.사유) {
    var 셈 = {};
    (답.후보 || []).forEach(function (c) {
      var k = (이름[c.갈래] || c.갈래) + (c.합의 === false ? "(접힘)" : "");
      셈[k] = (셈[k] || 0) + 1;
    });
    if (답.맞댐 !== undefined && 답.맞댐 !== null) 줄.push(["맞대 본 글자", (답.맞댐 * 100).toFixed(1) + "%" + (답.상자없는글자 ? " · 스캔 칸을 못 찾은 전사 글자 " + 답.상자없는글자 + "자(부호 빼고)" : "")]);
    if (답.방점수) 줄.push(["맞대 본 방점", typeof 답.방점본 === "number" ? 답.방점본 + " / " + 답.방점수 + "개(위 비율에 넣음)" : 답.방점수 + "개 — 이 모델은 방점을 보지 않음(위 비율에서 뺌)"]);
    줄.push(["띄어쓰기 검사", 답.띄움본 === undefined ? "끔" : 답.띄움까닭 ? "못 봄 — " + 답.띄움까닭 : "글자 사이 " + 답.띄움본 + "곳을 봄"]);
    줄.push(["서식 검사", 답.서식본 === undefined ? "끔" : 답.서식까닭 ? "못 봄 — " + 답.서식까닭 : "글자 " + 답.서식본 + "자를 봄"]);
    if (답.모델) 줄.push(["맞댄 모델", 공.모델글[답.모델] || 답.모델]);
    줄.push(["모델과 같은 글자(일치율)", (답.일치 * 100).toFixed(1) + "%" + (답.흔들림 ? " — 흔들림(맞대기가 잘 안 됨)" : "")]);
    줄.push(["맞대기", "고른 기하 " + (답.기하 || "?") + " · 편 제목 " + (답.제목 ? "본문에 찍힘" : "안 찍힘")
             + (답.큰빼기 ? " · 큰 활자 뺌" : "") + (답.부호빼기 ? " · 부호 뺌" : "") + (답.차례다름 && 답.차례다름.length ? " · 전사문 차례로 옮긴 조각 " + 답.차례다름.length + "개" : "") + (답.합의본 && 답.합의본.length ? " · 다시 확인 " + 답.합의본.join(",") : "")]);
    줄.push(["글자 · 열", (답.글자수 || "?") + "자 · 열 " + (답.열수 || "?") + "개 · 흔들린 열 " + (답.흔들린열 || 0)]);
    if (답.뺀열 && 답.뺀열.length) 줄.push(["뺀 열", 답.뺀열.map(function (g) { return 뺀열이름(g) + " (" + g.시작 + "~" + g.끝 + ")"; }).join(" · "), true]);
    줄.push(["후보", Object.keys(셈).length ? Object.keys(셈).map(function (k) { return k + " " + 셈[k]; }).join(" · ") : "없음"]);
    줄.push(["문헌 설정", 답.아는문헌 === false ? "없음 — 이 쪽 그림으로 자간을 잼" : "파일마다 잰 값"]);
    if (답.debug) {
      줄.push(["서버 진단", "그림 " + (답.debug.그림해시 || "?") + " · " +
        (답.debug.크기 ? 답.debug.크기.join("×") : "?") + " · 캐시 " + (답.debug.캐시 || "?")]);
      줄.push(["서버 판", (답.debug.주소 || "주소 없음") + " · " + JSON.stringify(답.debug.판 || {})]);
      줄.push(["서버 OCR", (답.debug.OCR글자수 == null ? "개수 없음" : 답.debug.OCR글자수 + "자") +
        " · 해시 " + (답.debug.OCR해시 || "?")]);
      if (답.debug.OCR전체 != null) 줄.push(["서버 OCR 전체", 답.debug.OCR전체, true]);
      if (답.debug.시도기록) 줄.push(["맞대기 시도 기록", JSON.stringify(답.debug.시도기록)]);
      var 상 = 답.debug.상세 || {};
      if (상.전사글자) 줄.push(["서버 전사 글자", 상.전사글자.join(""), true]);
      if (상.불일치구간) 줄.push(["불일치 구간", JSON.stringify(상.불일치구간), true]);
      if (상.열) 줄.push(["열별 진단", JSON.stringify(상.열)]);
      if (상.기하) 줄.push(["선택 기하 상세", JSON.stringify(상.기하)]);
      if (상.상자) 줄.push(["상자별 OCR 진단", JSON.stringify(상.상자), true]);
    } else {
      줄.push(["서버 진단", "없음 — 구형 서버 응답"]);
    }
  }
  var 시간 = Object.keys(때).map(function (k) { return k + " " + 공.초글(때[k]); });
  시간.push("전체 " + 공.초글(performance.now() - 처음));
  줄.push(["걸린 시간", 시간.join(" · ")]);
  return 줄;
}

// ── 편집 상자에 칠하기 — 상자 뒤에 같은 글꼴의 판을 깔고 바탕만 칠함 ──
var 베낄모양 = ["paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
  "fontFamily", "fontSize", "fontWeight", "fontStyle", "fontVariant", "fontStretch",
  "fontKerning", "fontFeatureSettings", "lineHeight", "letterSpacing", "wordSpacing",
  "textIndent", "textTransform", "tabSize", "whiteSpace", "overflowWrap", "wordBreak",
  "direction", "textAlign"];

function 모양베끼기(상자, 판) {
  var cs = getComputedStyle(상자), st = 판.style;
  베낄모양.forEach(function (k) { st[k] = cs[k]; });
  st.position = "absolute";
  st.top = (상자.offsetTop + 상자.clientTop) + "px";
  st.left = (상자.offsetLeft + 상자.clientLeft) + "px";
  st.width = 상자.clientWidth + "px";
  st.height = 상자.clientHeight + "px";
  st.boxSizing = "border-box";
  st.margin = "0"; st.border = "0"; st.overflow = "hidden";
  st.color = "transparent"; st.pointerEvents = "none";
}

function 깔기(상자) {
  걷기();
  if (!보이나(상자)) return false;
  var 바닥 = document.createElement("div");
  바닥.id = "전사대조-깔개";
  바닥.setAttribute("aria-hidden", "true");
  상자.parentNode.insertBefore(바닥, 상자);
  var 바탕 = getComputedStyle(상자).backgroundColor;
  var 옛모양 = { position: 상자.style.position, backgroundColor: 상자.style.backgroundColor };
  if (getComputedStyle(상자).position === "static") 상자.style.position = "relative";
  상자.style.backgroundColor = "transparent";
  깔개 = { 상자: 상자, 판: 바닥, 기준: 상자.value, 옛모양: 옛모양 };

  function 맞추기() {
    if (!보이나(상자)) { 바닥.style.display = "none"; return; }
    바닥.style.display = "block";
    모양베끼기(상자, 바닥);
    바닥.style.background = 바탕;
    바닥.scrollTop = 상자.scrollTop; 바닥.scrollLeft = 상자.scrollLeft;
  }
  깔개.맞추기 = 맞추기;
  깔개.그리기 = function () {
    var t = 깔개.기준, p = 0;
    바닥.textContent = "";
    function 글(a, b) {                             // [a, b) — 뺀 열 구간은 빗금(후보 칠은 그 위에)
      뺀열들.forEach(function (g) {
        var s = Math.max(a, g.시작), e = Math.min(b, g.끝);
        if (g.지워짐 || s >= e) return;
        if (s > a) 바닥.appendChild(document.createTextNode(t.slice(a, s)));
        var 빗 = document.createElement("span");
        빗.className = "전사대조-뺀열";
        빗.style.cssText = "background:" + 빗금 + (g === 고른뺀열 ? ";outline:2px solid #36c" : "");
        빗.textContent = t.slice(s, e);
        바닥.appendChild(빗);
        a = e;
      });
      if (b > a) 바닥.appendChild(document.createTextNode(t.slice(a, b)));
    }
    후보들.filter(function (c) { return !c.끝남 && 보일것(c); })
      .sort(function (a, b) { return a.시작 - b.시작; })
      .forEach(function (c) {
        if (c.시작 < p) return;                     // 겹치면 앞의 것만
        if (c.시작 > p) 글(p, c.시작);
        var m = document.createElement("mark");
        var 끝 = Math.max(c.끝, c.시작 + 1);
        m.style.cssText = "color:transparent;padding:0;margin:0;border-radius:2px;background:" + 색[c.갈래]
          + (c === 고른것 ? ";outline:2px solid #d33" : "");
        m.textContent = t.slice(c.시작, 끝);
        바닥.appendChild(m);
        p = 끝;
      });
    글(p, t.length);
    바닥.appendChild(document.createTextNode("\n​"));
    바닥.scrollTop = 상자.scrollTop; 바닥.scrollLeft = 상자.scrollLeft;
  };
  function 스크롤() { 바닥.scrollTop = 상자.scrollTop; 바닥.scrollLeft = 상자.scrollLeft; }
  상자.addEventListener("input", 따라가기);
  상자.addEventListener("scroll", 스크롤);
  var 시계 = setInterval(function () {
    if (!상자.isConnected) { 걷기(); return; }
    따라가기(); 맞추기();
  }, 500);
  window.addEventListener("resize", 맞추기);
  깔개.끝내기 = function () {
    상자.removeEventListener("input", 따라가기);
    상자.removeEventListener("scroll", 스크롤);
    clearInterval(시계);
    window.removeEventListener("resize", 맞추기);
  };
  맞추기();
  깔개.그리기();
  return true;
}

공.자리듣기(function () { if (깔개) 깔개.맞추기(); });   // 띠 · 목록이 생기거나 걷히면 상자가 밀림

function 걷기() {
  if (!깔개) return;
  깔개.끝내기();
  깔개.판.remove();
  깔개.상자.style.position = 깔개.옛모양.position;
  깔개.상자.style.backgroundColor = 깔개.옛모양.backgroundColor;
  깔개 = null;
}

/** 이전 검사 결과는 표시와 조작 상태를 함께 버림. 편집 글은 건드리지 않음. */
function 결과걷기() {
  후보들 = [];
  고친차례 = [];
  뺀열들 = []; 뺀열보기 = false; 고른뺀열 = null;
  기준글 = null;
  고른것 = null;
  끝난것보기 = false;
  목록보임 = true;
  띠쪽 = null;
  쪽표시(null);
  if (감시) { clearInterval(감시); 감시 = null; }
  걷기();
  if (판) {
    판.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
    판.remove();
    판 = null;
  }
}

// 사람이 고친 만큼 자리를 옮긴다 — 고친 구간에 걸린 후보는 '손댐', 뒤의 것은 민다
var 기준글 = null;
// 소도구가 직접 하는 고침 {시작, 끝, 글} — 넣은 글자가 앞뒤와 같으면 앞뒤 비교로는 자리를 잘못 짚으므로 따로 알림
var 아는고침 = null;
function 따라가기() {
  var 상자 = 편집상자();
  if (!상자 || 기준글 === null) return;
  var 새 = 편집글(상자), 옛 = 기준글;
  if (새 === 옛) return;
  var a, 옛끝, 차 = 새.length - 옛.length, k = 아는고침;
  var 앎 = !!k && 새 === 옛.slice(0, k.시작) + k.글 + 옛.slice(k.끝);
  if (앎) { a = k.시작; 옛끝 = k.끝; }
  else {
    var n = Math.min(옛.length, 새.length), b = 0;
    a = 0;
    while (a < n && 옛.charCodeAt(a) === 새.charCodeAt(a)) a++;
    while (b < n - a && 옛.charCodeAt(옛.length - 1 - b) === 새.charCodeAt(새.length - 1 - b)) b++;
    옛끝 = 옛.length - b;
  }
  후보들.forEach(function (c) {
    if (c.끝남) {
      // 바꾼 · 넣은 글자 자리도 따라감(되돌리기용) — 그 자리를 사람이 고치면 되돌리기를 접음
      var g = c.고친;
      if (!g || c.되돌리는중) return;
      if (옛끝 <= g.시작) g.시작 += 차;
      else if (a < g.시작 + g.길이) c.고친 = null;
      return;
    }
    // 누락의 앞뒤 원문은 소도구의 고침만 반영해 다시 적음(다른 고침이면 넣기를 막음)
    var 맞던 = 앎 && 끼움(c) && c.시작 >= c.앞원문.length
      && 옛.slice(c.시작 - c.앞원문.length, c.시작) === c.앞원문 && 옛.slice(c.시작, c.시작 + c.뒤원문.length) === c.뒤원문;
    if (끼움(c) && a <= c.시작 && c.시작 <= 옛끝) { c.끝남 = "손댐"; return; }
    if (c.끝 <= a) { /* 앞쪽 — 그대로 */ }
    else if (c.시작 >= 옛끝) { c.시작 += 차; c.끝 += 차; }
    else { c.끝남 = "손댐"; return; }
    if (맞던) {
      c.앞원문 = 새.slice(Math.max(0, c.시작 - 6), c.시작);
      c.뒤원문 = 새.slice(c.시작, c.시작 + 6);
    }
  });
  // 뺀 열은 사람이 읽으며 고칠 자리 — 안을 고치면 늘고 줄며, 통째로 지우면 걷음
  뺀열들.forEach(function (g) {
    if (g.지워짐) return;
    if (옛끝 <= g.시작) { g.시작 += 차; g.끝 += 차; }
    else if (a < g.끝) {
      if (a < g.시작) g.시작 = a;
      g.끝 = 옛끝 >= g.끝 ? 옛끝 + 차 : g.끝 + 차;
    }
    if (g.끝 <= g.시작) g.지워짐 = true;
  });
  기준글 = 새;
  if (깔개) { 깔개.기준 = 새; 깔개.그리기(); }
  목록그리기();
}

// ── 편집 상자에서 자리 보기 ──
function 위치재기(상자, i) {                      // 글자 i 의 세로 자리(px) — 같은 모양의 판을 하나 더 만들어 잰다
  var 잴 = document.createElement("div");
  모양베끼기(상자, 잴);
  잴.style.visibility = "hidden"; 잴.style.height = "auto"; 잴.style.overflow = "visible";
  잴.textContent = 상자.value.slice(0, i);
  var 표 = document.createElement("span"); 표.textContent = "​";
  잴.appendChild(표);
  상자.parentNode.appendChild(잴);
  var y = 표.offsetTop;
  잴.remove();
  return y;
}

var 고른것 = null;
function 자리보기(c) {
  고른것 = c; 고른뺀열 = null;
  따라가기();
  var 시작 = c.고친 ? c.고친.시작 : c.시작;
  var 끝 = c.고친 ? c.고친.시작 + c.고친.길이 : 끼움(c) ? c.시작 : Math.max(c.끝, c.시작 + 1);
  고르기(시작, 끝, c.시작);
  쪽표시(c);
  if (깔개) 깔개.그리기();
  목록그리기();
}

/** 뺀 열 구간을 편집 상자에서 고름 */
function 구간보기(g) {
  고른뺀열 = g; 고른것 = null;
  따라가기();
  if (!g.지워짐) 고르기(g.시작, g.끝, g.시작);
  if (깔개) 깔개.그리기();
  목록그리기();
}

/** [시작, 끝) 을 고르고 '어디' 가 상자 위 1/3 에 오게 넘김 */
function 고르기(시작, 끝, 어디) {
  var 상자 = 편집상자(), 강 = 공.강조편집기(상자);
  if (보이나(상자)) {
    var y = 위치재기(상자, 어디);
    상자.scrollTop = Math.max(0, y - 상자.clientHeight / 3);
    if (!공.손가락()) {                             // ⚠ 손가락 화면은 focus 하면 자판이 올라와 가림 — 칠의 빨간 테로만
      상자.focus({ preventScroll: true });
      상자.setSelectionRange(시작, 끝);
      상자.scrollTop = Math.max(0, y - 상자.clientHeight / 3);
    }
  } else if (강) {                                  // 문법 강조 — 보이는 편집기에서 고르고 그 자리로
    강.textSelection("setSelection", { start: 시작, end: 끝 });
    강.textSelection("scrollToCaretPosition");
  }
  // 상자가 화면 밖이면(목록이 길어 아래로 밀림) 쪽을 넘겨 보이게
  var 눈 = 보이나(상자) ? 상자 : (상자.parentNode && 상자.parentNode.querySelector(".cm-editor, .CodeMirror")) || 상자;
  var r = 눈.getBoundingClientRect();
  if (r.top > innerHeight - 80 || r.bottom < 80) 눈.scrollIntoView({ block: "center" });
}

function 바꾸기(c) {
  var 상자 = 편집상자();
  따라가기();                                       // 문법 강조 중 사람이 고친 것도 자리에 반영
  if (c.끝남 || 편집글(상자).slice(c.시작, c.끝) !== c.원문) {
    공.알림("그 자리 글이 그사이 바뀌어 바꾸지 않았습니다 — 직접 고쳐 주세요.", "warn");
    return;
  }
  // 원문 구간 안에서 전사 글자만 바꾼다(구간에 틀이 끼어 있으면 손대지 않음)
  var 자리 = c.원문.indexOf(c.전사);
  if (자리 < 0 || c.원문.length !== c.전사.length) {
    공.알림("이 자리는 틀과 섞여 있어 자동으로 바꾸지 않습니다 — 직접 고쳐 주세요.", "warn");
    return;
  }
  글넣기(상자, c.시작, c.끝, c.스캔);
  고침끝(c, "바꿈");
}

// 누락 의심 자리(다음 글자 앞)에 스캔 글자를 끼워 넣는다 — 앞뒤 원문이 맞댈 때와 같을 때만
function 넣기(c) {
  var 상자 = 편집상자();
  따라가기();
  var 글 = 편집글(상자);
  if (c.끝남 || 글.slice(c.시작 - c.앞원문.length, c.시작) !== c.앞원문
      || 글.slice(c.시작, c.시작 + c.뒤원문.length) !== c.뒤원문) {
    공.알림("그 자리 글이 그사이 바뀌어 넣지 않았습니다 — 직접 고쳐 주세요.", "warn");
    return;
  }
  글넣기(상자, c.시작, c.끝, c.스캔);
  고침끝(c, "넣음");
}

function 고침끝(c, 끝남) {
  c.끝남 = 끝남;
  c.고친 = { 시작: c.시작, 길이: c.스캔.length };
  고친차례.push(c);
  if (깔개) 깔개.그리기();
  목록그리기();
}

/** 바꾸기 · 넣기 되돌리기 — 넣은 글자가 그 자리에 그대로 있을 때만 원래 글로 */
function 되돌리기(c) {
  var 상자 = 편집상자();
  if (상자) 따라가기();
  var g = c.고친;
  if (!상자 || !g || 편집글(상자).slice(g.시작, g.시작 + g.길이) !== c.스캔) {
    c.고친 = null;
    공.알림("그 자리 글이 그사이 바뀌어 되돌리지 않았습니다 — 직접 고쳐 주세요.", "warn");
    목록그리기();
    return;
  }
  c.되돌리는중 = true;
  try { 글넣기(상자, g.시작, g.시작 + g.길이, c.원문); }
  finally { c.되돌리는중 = false; }
  c.시작 = g.시작;
  c.끝 = g.시작 + c.원문.length;
  c.끝남 = null;
  c.고친 = null;
  if (끼움(c)) {
    var 글 = 편집글(상자);
    c.앞원문 = 글.slice(Math.max(0, c.시작 - 6), c.시작);
    c.뒤원문 = 글.slice(c.시작, c.시작 + 6);
  }
  var i = 고친차례.indexOf(c);
  if (i >= 0) 고친차례.splice(i, 1);
  if (깔개) 깔개.그리기();
  목록그리기();
}

function 마지막되돌리기() {
  for (var i = 고친차례.length - 1; i >= 0; i--) {
    if (되돌릴수(고친차례[i])) { 되돌리기(고친차례[i]); return; }
  }
}

/** [시작, 끝) 을 글로 — execCommand 로 넣어야 Ctrl+Z 가 됨(안 되면 setRangeText) · 고친 자리는 `따라가기` 에 알려 둠.
 *  문법 강조(CodeMirror)면 textSelection 으로 보이는 편집기에(숨은 textarea 를 고치면 저장 때 덮임) */
function 글넣기(상자, 시작, 끝, 글) {
  var 강 = 공.강조편집기(상자);
  아는고침 = { 시작: 시작, 끝: 끝, 글: 글 };
  try {
    if (강) {
      강.textSelection("setSelection", { start: 시작, end: 끝 });
      강.textSelection("replaceSelection", 글);
    } else {
      var 됨 = false;
      if (!공.손가락()) {                           // 손가락 화면은 focus 하면 자판이 올라옴 — setRangeText 로만
        상자.focus({ preventScroll: true });
        상자.setSelectionRange(시작, 끝);
        try { 됨 = 글 ? document.execCommand("insertText", false, 글) : document.execCommand("delete", false); } catch (e) { 됨 = false; }
      }
      if (!됨) {
        상자.setRangeText(글, 시작, 끝, "end");
        상자.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    따라가기();
  } finally {
    아는고침 = null;
  }
}

// 접어 둔 후보를 펴는 단추 — 남은 것이 없으면 숨김
function 어긋남단추맞추기() {
  var 펼 = 판 && 판.querySelector('[data-ohocr="어긋남"]');
  if (!펼) return;
  var 남은 = 후보들.filter(function (c) { return !확실(c) && !c.끝남; }).length;
  펼.style.display = 남은 ? "" : "none";
  펼.textContent = 어긋남보기 ? "자르기에 따라 달라진 곳 " + 남은 + "곳 접기"
                              : "자르기에 따라 달라진 곳 " + 남은 + "곳도 보기 (자르기 실수가 많음)";
}

// ── 목록 ──
function 목록그리기() {
  띠맞추기();
  if (!판) return;
  어긋남단추맞추기();
  var 몸 = 판.querySelector(".전사대조-목록");
  if (!몸) return;
  몸.textContent = "";
  // 넘기거나 바꾼 곳은 목록에서 빼고 맨 아래 한 줄로 접는다
  var 남은것 = [], 끝난것 = [];
  후보들.forEach(function (c, k) {
    if (보일것(c)) (c.끝남 ? 끝난것 : 남은것).push([c, k]);
  });
  남은것.forEach(function (ck) { 줄그리기(몸, ck[0], ck[1]); });
  if (!남은것.length) {
    var 없음 = document.createElement("div");
    없음.style.cssText = "padding:6px 4px";
    없음.textContent = 끝난것.length ? "남은 볼 곳이 없습니다." : "볼 곳이 없습니다.";
    몸.appendChild(없음);
  }
  if (끝난것.length) {
    var 셈 = {};
    끝난것.forEach(function (ck) { 셈[ck[0].끝남] = (셈[ck[0].끝남] || 0) + 1; });
    var 말 = { "넘김": "넘긴 곳", "바꿈": "바꾼 곳", "넣음": "넣은 곳", "손댐": "손댄 곳" };
    var 접 = document.createElement("div");
    접.style.cssText = "padding:6px 4px;border-top:1px solid #eaecf0;font-size:13px;color:#36c;cursor:pointer";
    접.textContent = (끝난것보기 ? "▾ " : "▸ ")
      + Object.keys(셈).map(function (k) { return (말[k] || k) + " " + 셈[k] + "개"; }).join(" · ")
      + (끝난것보기 ? " — 접기" : " — 누르면 다시 보기");
    접.addEventListener("click", function () { 끝난것보기 = !끝난것보기; 목록그리기(); });
    몸.appendChild(접);
    if (끝난것보기) 끝난것.forEach(function (ck) { 줄그리기(몸, ck[0], ck[1]); });
  }
}

// ── 후보 자리 그림 — 서버가 준 자리(쪽 그림 0 ~ 1 비율 [x0, y0, x1, y1]) · 이웃자리(앞뒤로 맞댄 전사 글자) ──
var 쪽그림 = { 열쇠: null, 주소: null };
/** 이 쪽 스캔 그림 주소(위키미디어 공용 · 너비 1024) — 위키 API imageinfo */
function 쪽그림주소() {
  var 쪽 = 지금쪽();
  if (!쪽) return Promise.reject(new Error("쪽을 모름"));
  var 열쇠 = 쪽.파일 + "|" + 쪽.쪽;
  if (쪽그림.열쇠 === 열쇠 && 쪽그림.주소) return 쪽그림.주소;
  var 여러 = /\.(pdf|djvu|tiff?)$/i.test(쪽.파일);
  var q = new URLSearchParams({ action: "query", format: "json", formatversion: "2", titles: "File:" + 쪽.파일,
    prop: "imageinfo", iiprop: "url", iiurlwidth: "1024" });
  if (여러) q.set("iiurlparam", "page" + 쪽.쪽 + "-1024px");
  쪽그림.열쇠 = 열쇠;
  쪽그림.주소 = fetch((mw.util && mw.util.wikiScript ? mw.util.wikiScript("api") : "/w/api.php") + "?" + q)
    .then(function (r) { return r.json(); })
    .then(function (d) {
      var p = d.query && d.query.pages && d.query.pages[0], ii = p && p.imageinfo && p.imageinfo[0];
      if (!ii) throw new Error("원문 이미지를 찾지 못함");
      return ii.thumburl || ii.url;
    });
  쪽그림.주소.catch(function () { 쪽그림.열쇠 = null; });
  return 쪽그림.주소;
}

/** 후보 그림 칸 — 그림을 누르면 크게 · 작게. 아래 '주변 보기' 는 쪽 그림의 주변(옆 열까지)으로 바꿈(거기서도 누르면 크게) */
function 그림칸(c, 흐림) {
  var 칸 = document.createElement("div");
  칸.className = "전사대조-그림칸";
  칸.style.cssText = "flex:none;" + 흐림;
  var 주변 = false, 크게 = false;
  function 그리기() {
    칸.textContent = "";
    var 그림;
    if (!주변) {
      그림 = document.createElement("img");
      그림.src = c.그림;
      그림.style.cssText = "display:block;border:1px solid #c8ccd1;height:" + (크게 ? 280 : 132) + "px";
      칸.appendChild(그림);
    } else 그림 = 주변그리기(칸, c, 크게 ? 380 : 240, 크게 ? 400 : 260);
    그림.style.cursor = 크게 ? "zoom-out" : "zoom-in";
    그림.title = 크게 ? "누르면 작게" : "누르면 크게";
    그림.addEventListener("click", function () { 크게 = !크게; 그리기(); });
    if (!c.자리) return;
    var 바꿈 = document.createElement("a");
    바꿈.href = "#"; 바꿈.setAttribute("role", "button");
    바꿈.style.cssText = "display:block;font-size:12px;text-align:center;line-height:1.6";
    바꿈.textContent = 주변 ? "◂ 앞뒤 글자만" : "주변 보기 ▸";
    바꿈.title = 주변 ? "오린 그림(같은 열 앞뒤 글자)으로" : "원문 이미지에서 이 글자 주변(옆 열까지) — 빨강 = 후보 · 파랑 = 앞뒤로 맞댄 전사 글자";
    바꿈.addEventListener("click", function (e) { e.preventDefault(); 주변 = !주변; 그리기(); });
    칸.appendChild(바꿈);
  }
  그리기();
  return 칸;
}

/** 쪽 그림에서 후보 둘레(글자 높이 열넷 · 옆 열들)를 폭 × 높 틀에 보여 주고 후보(빨강) · 이웃(파랑) 테를 그림 → 틀 */
function 주변그리기(칸, c, 폭, 높) {
  var 틀 = document.createElement("div");
  틀.style.cssText = "position:relative;overflow:hidden;width:" + 폭 + "px;height:" + 높
    + "px;border:1px solid #c8ccd1;background:#f8f9fa;font-size:12px;color:#72777d";
  틀.textContent = "원문 이미지를 부르는 중…";
  칸.appendChild(틀);
  쪽그림주소().then(function (주소) {
    var im = new Image();
    im.onload = function () {
      var W = im.naturalWidth, H = im.naturalHeight, b = c.자리;
      var 구높 = Math.min(H, Math.max(0.01, b[3] - b[1]) * H * 14), 구폭 = Math.min(W, 구높 * 폭 / 높);
      var cx = (b[0] + b[2]) / 2 * W, cy = (b[1] + b[3]) / 2 * H;
      var x0 = Math.max(0, Math.min(W - 구폭, cx - 구폭 / 2)), y0 = Math.max(0, Math.min(H - 구높, cy - 구높 / 2));
      var 배 = 폭 / 구폭;
      틀.textContent = "";
      im.style.cssText = "position:absolute;max-width:none;width:" + W * 배 + "px;left:" + (-x0 * 배) + "px;top:" + (-y0 * 배) + "px";
      틀.appendChild(im);
      function 테(b, 모양) {
        var d = document.createElement("div");
        d.style.cssText = "position:absolute;box-sizing:border-box;pointer-events:none;border:" + 모양
          + ";left:" + (b[0] * W - x0) * 배 + "px;top:" + (b[1] * H - y0) * 배 + "px;width:" + (b[2] - b[0]) * W * 배
          + "px;height:" + (b[3] - b[1]) * H * 배 + "px";
        틀.appendChild(d);
      }
      var 다른 = 다른후보자리(c);
      이웃만(c, 다른).forEach(function (x) { 테(x, "1px solid rgba(51,102,204,.8)"); });
      다른.forEach(function (x) { 테(x, "2px dashed rgba(221,51,51,.7)"); });
      테(b, "3px solid #d33");
    };
    im.onerror = function () { 틀.textContent = "원문 이미지를 못 불러왔습니다"; };
    im.src = 주소;
  }, function () { 틀.textContent = "원문 이미지를 못 불러왔습니다"; });
  return 틀;
}

/** 이웃 자리 가운데 다른 후보 자리와 같은 것은 뺌(그 글자는 다른 후보 점선으로만) */
function 이웃만(c, 다른) {
  var 열쇠 = 다른.map(String);
  return (c.이웃자리 || []).filter(function (b) { return 열쇠.indexOf(String(b)) < 0; });
}

/** 이 후보 말고 아직 남은(넘기지 · 고치지 않은) 다른 후보들의 자리 — 점선으로 구별 */
function 다른후보자리(c) {
  return 후보들.filter(function (x) { return x !== c && x.자리 && !x.끝남 && 보일것(x); }).map(function (x) { return x.자리; });
}

/** 편집 쪽 오른쪽 스캔(OpenSeadragon 뷰어 · 없으면 그림)에 후보(빨강) · 이웃(파랑) 테를 그리고 그 자리로 옮김. c = null 이면 지움 */
var 쪽테들 = [], 쪽테뷰어 = null;
function 쪽표시(c) {
  쪽테들.forEach(function (d) { try { if (쪽테뷰어) 쪽테뷰어.removeOverlay(d); } catch (e) { /* 뷰어가 바뀜 */ } d.remove(); });
  쪽테들 = []; 쪽테뷰어 = null;
  if (!c || !c.자리) return;
  var v = 공.쪽뷰어 && 공.쪽뷰어();
  function 테(갈) {           // 갈: 0 이웃(파랑) · 1 이 후보(빨강) · 2 다른 후보(빨간 점선)
    var d = document.createElement("div");
    d.className = "옛한글OCR-쪽테";
    d.style.cssText = "box-sizing:border-box;pointer-events:none;border:" + ["2px solid rgba(51,102,204,.75)",
      "3px solid #d33;box-shadow:0 0 0 2px rgba(255,255,255,.85)", "2px dashed rgba(221,51,51,.75)"][갈];
    return d;
  }
  var 다른 = 다른후보자리(c);
  var 상자들 = 이웃만(c, 다른).map(function (b) { return [b, 0]; })
    .concat(다른.map(function (b) { return [b, 2]; }), [[c.자리, 1]]);
  if (v) {
    var 그림 = v.world.getItemAt(0), 크기 = 그림.getContentSize();
    상자들.forEach(function (p) {
      var b = p[0], d = 테(p[1]);
      v.addOverlay({ element: d, location: 그림.imageToViewportRectangle(b[0] * 크기.x, b[1] * 크기.y, (b[2] - b[0]) * 크기.x, (b[3] - b[1]) * 크기.y) });
      쪽테들.push(d);
    });
    쪽테뷰어 = v;
    var b = c.자리, bh = (b[3] - b[1]) * 크기.y;          // 글자 높이 열여섯 · 너비 열쯤 둘레로 옮겨 확대
    v.viewport.fitBoundsWithConstraints(그림.imageToViewportRectangle(
      (b[0] + b[2]) / 2 * 크기.x - bh * 5, (b[1] + b[3]) / 2 * 크기.y - bh * 8, bh * 10, bh * 16));
    return;
  }
  var 쪽 = document.querySelector(".prp-page-image img");      // 뷰어가 없는 화면 — 그림 위에 겹쳐 그림
  if (!쪽 || !쪽.offsetHeight) return;
  var 감 = 쪽.parentNode;
  if (getComputedStyle(감).position === "static") 감.style.position = "relative";
  상자들.forEach(function (p) {
    var b = p[0], d = 테(p[1]);
    d.style.position = "absolute";
    d.style.left = (쪽.offsetLeft + b[0] * 쪽.offsetWidth) + "px"; d.style.top = (쪽.offsetTop + b[1] * 쪽.offsetHeight) + "px";
    d.style.width = (b[2] - b[0]) * 쪽.offsetWidth + "px"; d.style.height = (b[3] - b[1]) * 쪽.offsetHeight + "px";
    감.appendChild(d); 쪽테들.push(d);
  });
  쪽테들[쪽테들.length - 1].scrollIntoView({ block: "center", behavior: "smooth" });
}

/** 후보가 오타일 확신 단계 — 3 확실 · 2 의심 · 1 참고 · 0 표시 안 함(깨진 글자 — 스캔과 상관없음).
 *  재기(위키에서 고친 곳) 119쪽: 확실 88% · 의심 55% · 참고 35% 가 진짜 오타 */
var 확신풀이 = ["", "참고 — 상자를 조금 움직이면 달리 읽히거나 · 다른 곳을 잡았거나 · 모델도 자신 없음(진짜 오타는 셋에 하나꼴)",
  "의심 — 글자 수가 다름(진짜 오타는 둘에 하나꼴)", "확실 — 여러 번 잘라도 원문 이미지가 다른 글자로 또렷이 읽힘(진짜 오타는 열에 아홉꼴)"];
function 확신단계(c) {
  if (c.갈래 === "깨진글자") return 0;
  if (c.갈래 === "띄움") return (c.확신 || 0) >= 0.85 ? 2 : 1;
  if (c.갈래 === "서식") return (c.확신 || 0) >= 0.95 ? 2 : 1;
  if (c.갈래 === "모르는자모" || c.갈래 === "누락") return 3;
  if (c.갈래 === "방점") return (c.확신 || 0) >= 0.9 ? 3 : (c.확신 || 0) >= 0.75 ? 2 : 1;   // 중세 방점 머리 확률(최대 0.97 남짓)
  if (c.합의 === false || c.어긋남 || c.갈래 === "빠짐" || c.갈래 === "더들어감"
      || (c.갈래 === "바뀜" && ((c.확신 || 0) < 0.9 || (c.전사확률 || 0) >= 0.01))) return 1;
  return c.갈래 === "글자수" ? 2 : 3;
}

function 줄그리기(몸, c, k) {
  {
    var 줄 = document.createElement("div");
    줄.className = "전사대조-줄";
    줄.style.cssText = "padding:6px 4px;border-top:1px solid #eaecf0;"
      + (c === 고른것 ? "background:#fef6e7;" : "");
    var 흐림 = c.끝남 ? "opacity:.45;" : "";
    if (c.그림) 줄.appendChild(그림칸(c, 흐림));
    var 글 = document.createElement("div");
    글.className = "글";
    글.style.cssText = 흐림;
    var 머리 = document.createElement("div");
    머리.style.cssText = "font-size:12px;color:#54595d";
    머리.textContent = (k + 1) + ". " + (c.갈래 === "서식" ? 서식이름[c.종류] || 이름[c.갈래] : 이름[c.갈래]);
    var 단 = 확신단계(c);
    if (단) {
      var 점 = document.createElement("span");
      점.style.cssText = "margin-left:6px;white-space:nowrap;color:" + ["", "#a2a9b1", "#e98d00", "#d33"][단];
      점.textContent = "●".repeat(단) + "○".repeat(3 - 단) + " " + ["", "참고", "의심", "확실"][단];
      점.title = c.갈래 === "띄움" ? "글자 사이 빈틈만 보고 짚은 것이라 '확실' 은 없습니다" : c.갈래 === "서식" ? "글자 옆 줄만 보고 짚은 것이라 '확실' 은 없습니다" : 확신풀이[단];
      머리.appendChild(점);
    }
    머리.appendChild(document.createTextNode(""
      + (c.갈래 === "깨진글자" ? " — " + c.까닭 + " (원문 이미지와 상관없이 전사문만 보고)" : "")
      + (c.합의 === false ? " · 상자를 조금 움직이면 달리 읽히거나 쪽이 어긋남(자르기 실수일 수 있음)" : "")
      + (c.어긋남 ? " · ⚠ 앞뒤 글자와 떨어진 자리: 원문 이미지의 다른 곳을 잡았을 수 있음" : "")
      + (c.끝남 ? " — " + c.끝남 : "")));
    var 본 = document.createElement("div");
    본.style.cssText = "font-size:20px;line-height:1.6";
    본.appendChild(document.createTextNode(c.앞));
    var b = document.createElement("b");
    b.style.cssText = "background:" + 색[c.갈래];
    b.textContent = c.갈래 === "누락" ? "〔" + c.스캔 + " 누락?〕" : c.갈래 === "띄움" ? (끼움(c) ? "|" : "␣") : c.전사;
    본.appendChild(b);
    본.appendChild(document.createTextNode(c.뒤));
    if (c.갈래 === "바뀜" || c.갈래 === "모르는자모" || c.갈래 === "방점" || c.갈래 === "서식" || c.갈래 === "띄움") {
      var 스 = document.createElement("span");
      스.style.cssText = "margin-left:14px;color:#54595d;font-size:15px";
      스.textContent = "인식 결과: ";
      var sb = document.createElement("b"); sb.style.fontSize = "20px"; sb.textContent = c.스캔;
      if (c.갈래 === "서식" && !(c.종류 === "범위" && c.스캔)) { sb.style.fontSize = "15px"; sb.textContent = c.감지서식 || "서식 없음"; }
      if (c.갈래 === "띄움") { sb.style.fontSize = "15px"; sb.textContent = 끼움(c) ? "띄어 씀" : "붙여 씀"; }
      스.appendChild(sb);
      if (c.갈래 === "서식" && !c.스캔) 스.appendChild(document.createTextNode(" (직접 고쳐 주세요)"));   // 다른 틀과 섞인 자리
      본.appendChild(스);
    } else if (c.갈래 !== "깨진글자") {
      var 설 = document.createElement("span");
      설.style.cssText = "margin-left:14px;color:#54595d;font-size:13px";
      설.textContent = c.갈래 === "빠짐" ? "이 근처에서 전사문에 글자가 " + c.칸 + "자 빠졌을 수 있습니다"
                                       : "이 근처에서 전사문에 글자가 " + c.칸 + "자 더 들어갔을 수 있습니다";
      if (c.갈래 === "글자수") 설.textContent = c.스캔 ? "인식 결과: " + c.스캔 + " — 원문 이미지와 글자 수가 다릅니다"
                                                        : "원문 이미지에는 이 글자가 없습니다 — 덧들어간 글자 의심";
      if (c.갈래 === "누락") 설.textContent = "이 사이에 " + c.칸 + "글자 누락 의심 · 인식 결과: " + c.스캔 + " · 다음 글자 앞을 표시했습니다";
      본.appendChild(설);
    }
    글.appendChild(머리); 글.appendChild(본);
    줄.appendChild(글);
    var 단 = document.createElement("div");
    단.className = "전사대조-단";
    function 단추하나(이름, 할일) {
      var x = document.createElement("button");
      x.type = "button"; x.className = "cdx-button"; x.textContent = 이름;
      x.addEventListener("click", function () {
        if (후보들.indexOf(c) < 0) return;   // 제거된 검사 결과의 단추/클로저도 실행하지 않음
        할일();
      });
      단.appendChild(x);
      return x;
    }
    단추하나("자리 보기", function () { 자리보기(c); });
    if (!c.끝남 && 바꿀수(c)) {
      단추하나(c.갈래 === "띄움" ? "붙이기" : c.갈래 === "서식" ? (c.종류 === "빠짐" ? c.감지서식 + " 넣기" : c.종류 === "덧붙음" ? "서식 빼기" : c.종류 === "종류" ? c.감지서식 + "로 바꾸기" : "범위 고치기") : c.스캔 ? "바꾸기 → " + c.스캔 : "지우기", function () { 바꾸기(c); });
    }
    if (!c.끝남 && 넣을수(c)) {
      단추하나(c.갈래 === "띄움" ? "띄우기" : "넣기 → " + c.스캔, function () { 넣기(c); });
    }
    if (되돌릴수(c)) 단추하나("되돌리기", function () { 되돌리기(c); });
    if (!c.끝남) 단추하나("넘기기", function () { c.끝남 = "넘김"; if (깔개) 깔개.그리기(); 목록그리기(); });
    줄.appendChild(단);
    몸.appendChild(줄);
  }
}

// ── 결과 띠 — [↶ 되돌리기] 볼 곳 N곳 [목록 접기] [×] · 아래 줄에 색 안내 ──
function 띠세우기(답, 칠함) {
  var 말 = 공.만들기("span");
  var 접기 = 공.단추("목록 접기", { 테없음: true, 진하게: true });
  접기.a.dataset.ohocr = "목록";
  접기.할일 = function () {
    목록보임 = !목록보임;
    if (판) 판.style.display = 목록보임 ? "" : "none";
    띠맞추기();
    공.자리바뀜();
  };
  // 색 안내 — 이 쪽 후보에 나온 갈래만
  var 나온 = {};
  후보들.forEach(function (c) { 나온[c.갈래 === "빠짐" || c.갈래 === "더들어감" || c.갈래 === "글자수" ? "누락" : c.갈래] = true; });
  var 색줄 = 공.만들기("div");
  Object.keys(짧은이름).forEach(function (k) {
    if (!나온[k]) return;
    var 빛 = 공.만들기("span", "빛");
    빛.style.background = 색[k].replace(/[\d.]+\)$/, ".7)");
    색줄.appendChild(빛);
    색줄.appendChild(document.createTextNode(짧은이름[k]));
  });
  if (칠함 && 뺀열들.length) {
    var 빗 = 공.만들기("span", "빛");
    빗.style.background = 빗금;
    색줄.appendChild(빗);
    색줄.appendChild(document.createTextNode("맞대지 못한 열"));
  }
  var 둘째 = [색줄.childNodes.length ? 색줄 : null], 뺀칸 = null;
  if (!칠함 && (후보들.length || 뺀열들.length)) 둘째.push("구문 강조가 켜져 있어 편집 상자에 칠하지 못했습니다(끄면 칠합니다) — 아래 목록에서 보세요.");
  if (답.흔들림) {
    둘째.push(공.만들기("div", "경고", "⚠ 이 쪽은 원문 이미지와 전사문이 잘 맞춰지지 않았습니다 — 목록에 헛경보가 많을 수 있습니다."));
  } else if (답.흔들린열) {
    둘째.push("맞대기가 흔들린 열 " + 답.흔들린열 + "개는 뺐습니다 — " + (답.흔들린열 > 1 ? "이 열들은" : "이 열은")
              + " 원문 이미지와 직접 견주어 주세요.");
    if (뺀열들.length) 둘째.push(뺀칸 = 공.만들기("div", "전사대조-뺀열목록"));
  }
  // 띄어 쓰지 않은 책은 알리지 않음(교정 로그에만)
  if (답.띄움까닭 && !답.흔들림 && !/띄어 쓴 곳이 거의 없음/.test(답.띄움까닭)) 둘째.push("이 쪽에서 띄어쓰기를 검사하지 못함: " + 답.띄움까닭);
  if (답.서식까닭 && !답.흔들림) 둘째.push("이 쪽에서 서식을 검사하지 못함: " + 답.서식까닭);
  if (!답.흔들림 && 답.차례다름 && 답.차례다름.length) 둘째.push(차례알림(답.차례다름));
  var 띠 = 공.띠결과({
    되돌리기: { 글: "되돌리기", 할일: 마지막되돌리기, 켬: false },
    말: 말,
    덧: 후보들.length ? [접기.겉] : [],
    둘째: 둘째,
    닫기: 공.결과걷기,
    닫기설명: "칠과 목록 닫기(고친 글은 그대로)",
  });
  띠쪽 = { 말: 말, 접기: 접기, 되돌리기: 띠 && 띠.되돌리기, 일치: 답.일치, 맞댐: 답.맞댐, 방점수: 답.방점수, 방점본: 답.방점본, 뺀칸: 뺀칸 };
  띠맞추기();
}

// 띠 아래 펼치는 목록 — 누르면 편집 상자에서 그 구간을 고름
function 뺀열그리기() {
  var 칸 = 띠쪽 && 띠쪽.뺀칸;
  if (!칸) return;
  칸.textContent = "";
  var 남은 = 뺀열들.filter(function (g) { return !g.지워짐 && !짧은뺀열(g); });   // 1 ~ 2자 못 맞댄 글자는 빗금 칠로만
  if (!남은.length) return;
  var 접 = 공.만들기("a", "", 뺀열보기 ? "▾ 접기" : "▸ 어느 열인지 보기");
  접.href = "#"; 접.setAttribute("role", "button"); 접.setAttribute("aria-expanded", String(뺀열보기));
  접.addEventListener("click", function (e) {
    e.preventDefault();
    뺀열보기 = !뺀열보기;
    뺀열그리기();
    공.자리바뀜();
  });
  칸.appendChild(접);
  if (!뺀열보기) return;
  남은.forEach(function (g) {
    var 줄 = 공.만들기("div");
    줄.style.paddingLeft = "1.2em";
    var a = 공.만들기("a", "", 뺀열이름(g));
    a.href = "#"; a.title = "편집 상자에서 이 구간을 고릅니다";
    if (g === 고른뺀열) a.style.fontWeight = "bold";
    a.addEventListener("click", function (e) {
      e.preventDefault();
      if (뺀열들.indexOf(g) >= 0) 구간보기(g);   // 걷힌 결과의 고리는 실행하지 않음
    });
    줄.appendChild(a);
    칸.appendChild(줄);
  });
}

function 띠맞추기() {
  if (!띠쪽) return;
  var 남은 = 후보들.filter(function (c) { return 보일것(c) && !c.끝남; }).length;
  띠쪽.말.textContent = 후보들.length || 남은 ? "볼 곳 " + 남은 + "곳" : "원문 이미지와 다른 곳을 찾지 못했습니다";
  // 맞대 본 몫(서버 `맞댐`) — 못 맞댄 열 · 상자 없는 글자만 깎임(모델이 달리 읽은 칸은 '볼 곳' 이 맡음). 옛 서버면 일치율
  var 맞댐 = typeof 띠쪽.맞댐 === "number";
  var 몫 = 맞댐 ? Math.floor(띠쪽.맞댐 * 1000) / 10 : Math.round(띠쪽.일치 * 100);
  var 방점봄 = 띠쪽.방점수 && typeof 띠쪽.방점본 === "number", 방점안봄 = 띠쪽.방점수 && !방점봄;
  var 작 = 공.만들기("small", "", 맞댐 ? " (글자" + (방점봄 ? " · 방점 " : " ") + (몫 >= 100 ? "100" : 몫.toFixed(1)) + "% 맞대 봄" + (방점안봄 ? " · 방점은 안 봄" : "") + ")" : " (원문 이미지와 " + 몫 + "% 맞음)");
  작.title = 맞댐 ? "전사문 글자 가운데 원문 이미지의 칸과 짝지어 맞대 본 몫입니다(문장부호는 빼고 셈). 100% 가 아니면 맞대지 못한 글자가 있고, 편집 상자에 빗금으로 칠해 둡니다(열 통째면 아래 목록에도). "
    + (방점봄 ? "방점도 한 글자로 세며 " + 띠쪽.방점수 + "개 가운데 " + 띠쪽.방점본 + "개를 견주었습니다. " : 방점안봄 ? "이 모델은 방점을 읽지 않아 방점 " + 띠쪽.방점수 + "개는 셈에서 뺐습니다(중세 모델로 볼 수 있습니다). " : "")
    + "모델이 다르게 읽은 곳 가운데 고칠 만한 것은 '볼 곳' 으로 짚습니다(모델과 같은 글자 " + Math.round(띠쪽.일치 * 100) + "% — 로그)" : "";
  띠쪽.말.appendChild(작);
  띠쪽.접기.이름.textContent = 목록보임 ? "목록 접기" : "목록 펼치기";
  if (띠쪽.되돌리기) {
    var 있음 = 고친차례.some(되돌릴수);
    띠쪽.되돌리기.켜기(있음);
    띠쪽.되돌리기.a.title = 있음 ? "마지막으로 바꾸거나 넣은 글자를 되돌립니다" : "되돌릴 고침이 없습니다";
  }
  뺀열그리기();
}

function 판세우기() {
  if (판) 판.remove();
  끝난것보기 = false;
  판 = document.createElement("div");
  판.id = "전사대조-판";
  판.style.cssText = "margin:0 0 8px;padding:8px 12px;border:1px solid var(--border-color-subtle,#c8ccd1);border-top:0;"
    + "background:var(--background-color-base,#fff);max-height:min(26em,45vh);overflow:auto";
  var 바뀜수 = 후보들.filter(확실).length;
  var 어긋남수 = 후보들.length - 바뀜수;
  if (어긋남수) {
    // 상자를 조금 움직이면 달리 읽히는 후보는 대개 자르기 실수라 접어 둔다
    var 펼 = document.createElement("button");
    펼.type = "button"; 펼.className = "cdx-button";
    펼.style.cssText = "font-size:12px;margin-bottom:4px";
    펼.dataset.ohocr = "어긋남";
    펼.addEventListener("click", function () { 어긋남보기 = !어긋남보기; if (깔개) 깔개.그리기(); 목록그리기(); });
    판.appendChild(펼);
  }
  var 안내 = document.createElement("div");
  안내.style.cssText = "font-size:12px;color:#72777d;margin-bottom:4px";
  안내.textContent = "인식 결과는 완벽하지 않으며 틀렸을 수도 있습니다. 반드시 원문 이미지를 보고 정하세요. 원문 자체의 오타인 경우 {{SIC}} 틀을 이용해 표시해 주세요.";
  판.appendChild(안내);
  var 몸 = document.createElement("div");
  몸.className = "전사대조-목록";
  판.appendChild(몸);
  공.띠아래(판);
  목록그리기();
}

// ── 단추를 눌렀을 때 ──────────────────────────────────────────────────
async function 시작() {
  var 쪽 = 지금쪽(), 상자 = 편집상자();
  if (!쪽 || !상자) return;
  if (!공.서버) { 공.알림("서버 주소가 없습니다 — Toolforge 도구가 내주는 주소(…/ocr.js)로 불러와 주세요.", "error"); return; }
  var 일 = 공.일("교정");
  if (!일) return;
  var 고른모델 = 공.모델();
  var t0 = performance.now();
  var 언제 = new Date(), 때 = {}, 결과 = [], 살핀 = null, 답 = null, t;
  var 재기 = function (이름, t) { 때[이름] = performance.now() - t; };
  try {
    var 본문 = 편집글(상자);                 // 문법 강조면 보이는 편집기의 글
    결과.push(["편집 상자", 본문.length + "글자(UTF-16)"]);
    일.진행("전사문을 원문 이미지와 맞대는 중…");
    t = performance.now();
    살핀 = await 공.서버살피기(쪽.파일, 일);
    재기("판형 살피기", t);
    일.진행("전사문을 원문 이미지와 맞대는 중…");
    t = performance.now();
    답 = await 공.서버로("api/compare", { file: 쪽.파일, page: 쪽.쪽, text: 본문, model: 고른모델, spacing: 공.띄움(), styles: 공.서식() }, 일);
    재기("대조(서버 왕복)", t);       // 후보 그림(data: 주소)까지 서버가 붙여 줌
    if (답.초 !== undefined) 때["└ 서버 셈"] = 답.초 * 1000;
    if (답.사유) throw new Error(답.사유);
    var 뒤쪽 = 지금쪽();
    if (!뒤쪽 || 뒤쪽.파일 !== 쪽.파일 || 뒤쪽.쪽 !== 쪽.쪽) throw 알릴오류("맞대는 사이에 쪽이 바뀌었습니다 — 다시 눌러 주세요.");
    if (편집상자() !== 상자 || 편집글(상자) !== 본문) throw 알릴오류("맞대는 사이에 편집 상자가 바뀌었습니다 — 다시 눌러 주세요.");
    답.초 = ((performance.now() - t0) / 1000).toFixed(1);
    공.결과놓기(결과걷기);
    후보들 = 답.후보.map(function (c) {
      c.원문 = 본문.slice(c.시작, c.끝);
      if (끼움(c)) {                     // 넣기 전에 앞뒤가 그대로인지 볼 원문 몇 자
        c.앞원문 = 본문.slice(Math.max(0, c.시작 - 6), c.시작);
        c.뒤원문 = 본문.slice(c.시작, c.시작 + 6);
      }
      return c;
    });
    뺀열들 = 답.흔들림 ? [] : (답.뺀열 || []).slice().sort(function (a, b) { return a.시작 - b.시작; });
    기준글 = 본문;
    고른것 = null;
    var 칠함 = 보이나(상자);
    띠세우기(답, 칠함);                  // 띠 · 목록을 먼저 놓아야 칠이 상자 자리에 맞음
    if (후보들.length) 판세우기();
    깔기(상자);
    감시 = setInterval(function () { if (!깔개) 따라가기(); }, 500);   // 깔개가 있으면 깔개 시계가 따라감
    결과.push(["볼 곳", 후보들.filter(확실).length + "곳" + (칠함 ? "" : " · 구문 강조라 칠 못함")]);
  } catch (e) {
    결과걷기();                         // 결과 구성 도중 실패한 경우도 남기지 않음
    공.띠걷기();
    var 메시지 = e && e.message ? e.message : e;
    if (e && e.취소) {
      공.알림("전사대조를 취소했습니다.");
      결과.push(["오류", "취소"]);
    } else {
      if (!(e && e.알림만)) console.error(e);
      공.알림(e && e.알림만 ? 메시지 : "전사대조가 멈췄습니다: " + 메시지, e && e.알림만 ? "warn" : "error");
      결과.push(["오류", String(메시지)]);
      if (e && e.stack && !e.알림만) 결과.push(["오류 자리", "\n  " + String(e.stack).split("\n").slice(0, 6).join("\n  ")]);
    }
  } finally {
    일.끝();
    try { 공.로그쓰기("교정", 공.로그머리("교정 (전사대조)", 쪽, 언제).concat(결과, 로그본문(살핀, 답, 때, t0))); }
    catch (e2) { console.error(e2); }
  }
}

function 알릴오류(글) { var e = new Error(글); e.알림만 = true; return e; }

전역.전사대조 = { 시작: 시작, 후보: function () { return 후보들; }, 뺀열: function () { return 뺀열들; }, 되돌리기: 마지막되돌리기 };   // 시험용

공.세우기();
})(typeof self !== "undefined" ? self : this);
