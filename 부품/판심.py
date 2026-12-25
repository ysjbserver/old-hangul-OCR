"""읽은 줄에서 판심(옆 끝 열의 책 이름 · 장 · 쪽 번호) · 본문 위 가로 책 이름 · 같이 찍힌 옆 쪽 글을 가려 뺀다.
가장자리 덩이마다 특징 열다섯을 재고, 전사문에 있는 덩이인지로 배운 로지스틱(특징과 그 짝 곱 · `제작/읽은결과/끝제목_20261226/배움8.py`)이 정한다."""
import os
import unicodedata
import numpy as np

문턱 = float(os.environ.get("OCR_판심", "0.7"))     # 바깥 글일 확률이 이 값 이상이면 뺌 · 0 = 끔
한도 = 0.15                                         # 뺄 글자가 이 몫을 넘으면 안 뺌
낮은확신 = 0.4                                      # 확신 가운데값이 이 밑인 열은 글이 아님(로마자 광고 · 그림)
흐린확신, 덩이확신 = 0.7, 0.5                      # 가운데값이 앞 값 밑인 열끼리 붙은 덩이(10자 이상)의 가운데값이 뒤 값 밑이면 역시 글이 아님
바퀴 = 3                                            # 끝 덩이를 뺀 뒤 그 안쪽을 다시 보는 횟수
차례말 = set("뎨제쟝장권편회第章卷一二三四五六七八九十百일이삼사오륙뉵칠팔구십백천") | {"ᄉᆞ", "ᄇᆡᆨ"}    # '뎨 ○ 쟝' · 쪽 번호에 나오는 글자
_가운데 = np.array([
    1.00852, 0.99095, 2.51849, 0.76151, 2.65294, 1.10064, 8.34446, 0.87984, 0.83651, 0.86047, 0.15201, 0.39096,
    0.29342, 1.62041, 0.12709])
_폭 = np.array([
    0.16081, 0.20334, 1.08913, 0.26351, 4.68241, 4.6771, 13.03898, 0.55174, 0.19844, 0.16514, 0.35903, 1.25817,
    0.50222, 0.9295, 0.19147])
_무게 = np.array([
    0.40952, -1.16545, -0.5521, -0.31964, 0.25992, 0.48227, 0.45776, 0.15013, -1.05898, -1.05894, -0.27158, 0.20797,
    -0.02261, 0.1848, 0.09474, 0.09009, -0.04918, 0.07455, 0.24828, -0.31225, -0.04509, -0.40135, -0.15567, 0.15107,
    -0.13463, -0.01093, -0.07352, -0.17662, 0.13842, -0.0237, 0.15266, -0.4627, -0.0765, 0.08618, 0.02416, 0.13814,
    0.01817, -0.09841, 0.15401, -0.04567, 0.05993, 0.08802, -0.05705, 0.0439, -0.21696, -0.29122, -0.45597, -0.10762,
    -0.23084, 0.01819, -0.2533, -0.13425, 0.08802, -0.21066, 0.10053, 0.05174, 0.00982, 0.1389, -0.14434, 0.13353,
    -0.30956, 0.15976, -0.1662, -0.29596, 0.11783, -0.00924, -0.41957, 0.05849, 0.07145, -0.02461, 0.06339, -0.32342,
    0.16371, 0.06699, -0.09047, -0.38612, -0.10479, -0.09293, -0.0891, 0.28754, -0.08473, -0.08503, 0.11073, 0.02952,
    -0.04533, -0.29597, -0.31613, -0.03971, -0.12808, 0.12361, 0.0368, -0.13529, 0.00599, -0.22358, 0.26165, -0.0177,
    -0.0864, -0.0673, 0.07361, 0.13429, 0.01122, 0.31308, 0.21127, -0.17891, -0.13682, 0.0604, -0.09647, 0.21183,
    0.12736, -0.18318, -0.06881, 0.0508, -0.14846, 0.12183, 0.06816, 0.32904, 0.12428, -0.00332, -0.16642, -0.08131,
    -0.1401, 0.13009, 0.17187, 0.0073, 0.00698, -0.10533, -0.24023, -0.09916, -0.20593, -0.0118, 0.18337, 0.03058,
    -0.23237, 0.12621, 0.08293, -2.64176])


def 후보들(줄):
    """줄: [(글자들, 확신들, 모델 상자들, 열 번호, 검출 상자들) …] → [(갈래, [(줄, 글자) 번호 …], 특징)] — 본문 위 가로줄 · 왼 끝 열 · 오른 끝 열."""
    모 = [(i, j, b, z[1][j]) for i, z in enumerate(줄) for j, b in enumerate(z[4])]
    if len(모) < 30:
        return []
    B = np.array([x[2][:4] for x in 모], float)
    F = np.array([x[3] for x in 모], float)
    S = np.array([x[2][4] if len(x[2]) > 4 else 1.0 for x in 모], float)
    h, w = max(1.0, np.median(B[:, 3] - B[:, 1])), max(1.0, np.median(B[:, 2] - B[:, 0]))
    cx, cy = (B[:, 0] + B[:, 2]) / 2, (B[:, 1] + B[:, 3]) / 2
    차 = np.argsort(cx, kind="stable")
    열 = [[차[0]]]
    for k in 차[1:]:
        if cx[k] - np.median(cx[열[-1]]) > 0.55 * w:
            열.append([k])
        else:
            열[-1].append(k)
    긴 = [c for c in 열 if len(c) >= 5]
    if len(긴) < 3:
        return []
    T, D = np.median([B[c, 1].min() for c in 긴]), np.median([B[c, 3].max() for c in 긴])      # 본문 머리 · 꼬리
    가 = np.array([np.median(cx[c]) for c in 열])
    간 = max(1.0, np.median(np.diff([np.median(cx[c]) for c in 긴])))

    def 아래틈(c):
        """바로 아래 글자까지의 틈 — 높임말로 올려 쓴 글자는 제 열에 붙어 있음."""
        안, 값 = set(c.tolist()), []
        for k in c:
            t = [B[q, 1] - B[k, 3] for q in range(len(B)) if q not in 안 and cy[q] > cy[k] and abs(cx[q] - cx[k]) < 0.6 * w]
            값.append(min(t) / h if t else 6.0)
        return float(np.clip(np.median(값), -1, 6))

    def 특징(c, 머리, 간격비=0.0):
        c = np.array(c)
        a, z, 단 = (B[c, 0], B[c, 2], w) if 머리 else (B[c, 1], B[c, 3], h)
        o = np.argsort(a, kind="stable")
        틈 = (a[o][1:] - z[o][:-1]) / 단
        말 = np.mean([unicodedata.normalize("NFC", 줄[모[k][0]][0][모[k][1]]) in 차례말 for k in c])
        return [np.median(B[c, 3] - B[c, 1]) / h, np.median(B[c, 2] - B[c, 0]) / w, np.log(len(c)),
                (z - a).sum() / max(1.0, z.max() - a.min()), min(max([0.0, *틈]), 20.0),
                np.clip((B[c, 1].min() - T) / h, -6, 20), np.clip((D - B[c, 3].max()) / h, -6, 40), 간격비,
                F[c].mean(), S[c].mean(), float(머리), 아래틈(c) if 머리 else 0.0,
                np.log1p((틈 > 1.5).sum()), np.log1p(np.clip(틈, 0, 40).sum()), 말]

    out = []
    위 = [k for k in range(len(모)) if cy[k] < T - 0.6 * h]
    if 위 and len(위) <= 0.15 * len(모):
        out.append(("머리", 위, 특징(위, True)))
    위 = set(위)
    for 갈, 끝, 옆 in (("왼", 0, 1), ("오른", -1, -2)):
        c = [k for k in 열[끝] if k not in 위]
        if c:
            out.append((갈, c, 특징(c, False, min(abs(가[끝] - 가[옆]) / 간, 4.0))))
    return [(갈, [(모[k][0], 모[k][1]) for k in c], v) for 갈, c, v in out]


def 확률(특징):
    """바깥 글일 확률."""
    x = np.clip((np.array(특징, float) - _가운데) / _폭, -4, 4)
    i, j = np.triu_indices(len(x))
    x = np.concatenate([x, x[i] * x[j]])
    return float(1 / (1 + np.exp(-np.clip(x @ _무게[:-1] + _무게[-1], -30, 30))))


def 바깥상자(줄, 문턱값=0.3):
    """줄(다섯째 검출 상자가 없으면 모델 상자로) → 바깥 글일 수 있는 글자의 상자들."""
    줄 = [z if len(z) > 4 else (*z[:3], None, z[2]) for z in 줄 or ()]
    return {tuple(줄[i][2][j][:4]) for _, ks, v in 후보들(줄) if 확률(v) >= 문턱값 for i, j in ks}


def 바깥덩이(줄):
    """줄 → 바깥 글로 보는 덩이들 [[(줄, 글자) 번호 …], …] — 전사대조가 전사문에 없는 덩이를 짝짓기에서 뺄 때."""
    if not 문턱 or not 줄:
        return []
    줄 = [z if len(z) > 4 else (*z[:3], None, z[2]) for z in 줄]
    return [ks for _, ks, v in 후보들(줄) if 확률(v) >= 문턱]


def 엉터리빼기(줄):
    """글이 아닌 것(로마자 광고 · 그림)을 읽은 열을 뺀 줄 — 아주 흐린 열과, 흐린 열끼리 붙은 덩이.
    쪽 전체가 흐려 `한도` 를 넘으면 그대로(남는 글이 또렷하면 뺌)."""
    if not 문턱 or not 줄:
        return 줄
    흐림 = [float(np.median(z[1])) for z in 줄]
    폭 = 2 * float(np.median([b[2] - b[0] for z in 줄 for b in z[4]]))
    틀 = {i: (min(b[0] for b in z[4]), min(b[1] for b in z[4]), max(b[2] for b in z[4]), max(b[3] for b in z[4]))
         for i, z in enumerate(줄) if 흐림[i] < 흐린확신}
    뺄 = {i for i in 틀 if 흐림[i] < 낮은확신}
    남 = set(틀)
    while 남:
        덩 = [남.pop()]
        for i in 덩:                                  # 이웃을 찾는 대로 덩이 끝에 붙임
            a = 틀[i]
            벗 = [j for j in 남 if max(a[0], 틀[j][0]) - min(a[2], 틀[j][2]) < 폭 and max(a[1], 틀[j][1]) - min(a[3], 틀[j][3]) < 폭]
            남.difference_update(벗); 덩 += 벗
        확 = [p for i in 덩 for p in 줄[i][1]]
        if len(확) >= 10 and np.median(확) < 덩이확신:
            뺄.update(덩)
    out = [z for i, z in enumerate(줄) if i not in 뺄]
    확 = [p for z in out for p in z[1]]
    또렷 = len(확) >= 30 and np.median(확) >= 0.9               # 남는 글이 또렷하면 흐린 것은 뒷면 비침 — 많아도 뺌
    return out if 뺄 and (또렷 or len(확) >= (1 - 한도) * sum(len(z[0]) for z in 줄)) else 줄


def 옆쪽빼기(줄):
    """책 골 너머 옆 쪽 글을 뺀 줄 — 벌어진 틈 바깥의 열 묶음(네 열까지)이고, 골에서 휘어 글자 높이는 같은데 폭만 눌린 것."""
    모 = [(i, j, b) for i, z in enumerate(줄) for j, b in enumerate(z[4])] if 문턱 else []
    if len(모) < 60:
        return 줄
    A = np.array([b[:4] for _, _, b in 모], float)
    폭, 높, cx = A[:, 2] - A[:, 0], A[:, 3] - A[:, 1], (A[:, 0] + A[:, 2]) / 2
    h, w = np.median(높), np.median(폭)
    차 = np.argsort(cx, kind="stable")
    열 = [[차[0]]]
    for k in 차[1:]:
        if cx[k] - np.median(cx[열[-1]]) > 0.55 * w:
            열.append([k])
        else:
            열[-1].append(k)
    열 = [c for c in 열 if len(c) >= 2]                        # 짧은 열도 틈을 메움
    if len(열) < 7:
        return 줄
    틈 = np.diff([np.median(cx[c]) for c in 열])
    뺄 = set()
    for 끝틈, 끝열 in ((틈[::-1], 열[::-1]), (틈, 열)):
        k = int(np.argmax(끝틈[:4])) + 1
        묶 = np.concatenate(끝열[:k])
        if 끝틈[k - 1] >= 1.35 * np.median(틈) and 8 <= len(묶) <= 0.2 * len(모) \
                and 0.85 <= np.median(높[묶]) / h <= 1.2 and np.median(폭[묶]) / w < 0.78 * np.median(높[묶]) / h:
            뺄.update(모[q][:2] for q in 묶)
    if not 뺄:
        return 줄
    out = []
    for i, z in enumerate(줄):
        남 = [j for j in range(len(z[0])) if (i, j) not in 뺄]
        if 남:
            out.append(tuple([v[j] for j in 남] if k != 3 else v for k, v in enumerate(z)))
    return out


def 빼기(줄):
    """바깥 글을 뺀 줄(뺄 것이 없으면 받은 것 그대로 · 빈 열은 뺌)."""
    if not 문턱 or not 줄:
        return 줄
    남길 = (1 - 한도) * sum(len(z[0]) for z in 줄)
    for _ in range(바퀴):
        뺄 = {k for _, ks, v in 후보들(줄) if 확률(v) >= 문턱 for k in ks}
        if not 뺄 or sum(len(z[0]) for z in 줄) - len(뺄) < 남길:
            break
        out = []
        for i, z in enumerate(줄):
            k = [j for j in range(len(z[0])) if (i, j) not in 뺄]
            if k:
                out.append(([z[0][j] for j in k], [z[1][j] for j in k], [z[2][j] for j in k], z[3], [z[4][j] for j in k]))
        줄 = out
    return 줄
