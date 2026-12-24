"""글자 검출기가 읽은 줄(전사문 차례)과 전사문을 맞대어, 1~3글자가 빠지거나 더 적힌 곳과 통째로 빠진 긴 글(4글자부터)을 찾는다. 모델은 다시 돌리지 않는다."""
import difflib
import re
import unicodedata
import numpy as np
import align
import 판심


글자수찾기 = True   # 스캔이 더 적거나 수가 다른 곳(덧글자 · 두 글자 ↔ 한 글자)도 낸다
이웃수 = 2          # 앞뒤로 이만큼은 전사문과 같게 읽혀야
이웃창 = (5, 3)     # (칸, 맞음) — 바로 곁이 하나만 맞아도 이 칸 안에 이만큼 맞으면 됨
잘맞음 = 0.9        # 전사문의 이만큼이 같게 읽힌 쪽만 위 `이웃창` 과 아래 앞 값(이웃 확신, 그 칸 확신), 나머지 쪽은 뒤 값
확신들 = (0.0, 0.6), (0.5, 0.8)
몰림 = (15, 3)      # 이 글자 수 안에 후보가 이만큼 모이면 차례나 맞대기가 어긋난 곳
긴확신 = 0.9        # 긴 글 — 읽은 확신 가운데값
두줄폭, 두줄간 = 0.8, 1.3   # 쪽 보통 글자보다 이만큼 좁은 글자 둘이 제 너비의 이만큼 안에 나란하면 두 줄 글

곁글폭, 곁글간 = 1.15, 0.75   # 이만큼 넓은 글자가 열 간격의 이만큼 안에 나란하면 그 글자의 윗주
자리바뀜 = 60       # 이 글자 수 안에서 같은 글이 한쪽은 빠지고 한쪽은 남으면 읽은 차례가 다른 것


def _글자(c):
    """모델 글자표가 같은 글자로 다루는 둥근 부호와 한글 조합을 맞춘다."""
    return unicodedata.normalize('NFC', c).replace('〇', '○')


def _한글(c):
    return any(0xAC00 <= ord(ch) <= 0xD7A3 or 0x1100 <= ord(ch) <= 0x11FF for ch in c)


def _글자인가(c):
    """한글이나 한자(부호 · 고리점은 아님)."""
    return _한글(c) or any(ch == '々' or ' IDEOGRAPH-' in unicodedata.name(ch, '') for ch in c)


def _이웃맞음(ops, i, 쪽, 창):
    """ops[i] 의 앞(쪽=-1) · 뒤(1) 글자들이 전사문과 맞게 읽혔는가. 글의 처음 · 끝이면 True."""
    k = i + 쪽
    if not 0 <= k < len(ops):
        return True
    if ops[k][0] != 'equal':
        return False
    if ops[k][2] - ops[k][1] >= 이웃수:
        return True
    if not 창:
        return False
    칸 = 맞 = 0
    while 0 <= k < len(ops) and 칸 < 창[0]:
        tag, a, b, c, d = ops[k]
        n = min(max(b - a, d - c), 창[0] - 칸)
        칸 += n
        맞 += n if tag == 'equal' else 0
        k += 쪽
    return 맞 >= 창[1]


def _겹침(b, y0, y1):
    return min(b[3], y1) - max(b[1], y0) > 0.5 * (y1 - y0)


def _칸성함(읽음, c, d, 적음, 맞은):
    """읽음[c:d] 의 칸이 곁 글자만 하고 본문 높이에 있으며, 스캔이 더 적으면(적음) 못 본 글자가 들어갈 빈 자리가 없는가."""
    곁 = [z[2] for z in 읽음[max(0, c - 4):c] + 읽음[d:d + 4]]
    H, W = (float(np.median([b[k + 2] - b[k] for b in 곁])) for k in (1, 0))

    def 같은높이(열, y0, y1):                    # 다른 두 열 이상에 전사문과 맞은 글자가 있는 높이인가
        return len({z[3] for z in 맞은 if z[3] != 열 and _겹침(z[2], y0, y1)}) >= 2

    for _, _, b, 열, 끝칸 in 읽음[c:d]:
        if not 0.55 * H <= b[3] - b[1] <= (1.3 if 적음 else 1.7) * H or b[2] - b[0] < 0.5 * W:
            return False
        if 끝칸 and not 같은높이(열, b[1], b[3]):  # 열 끝에 붙은 책 이름 · 쪽 번호
            return False
    if 적음 and c and d < len(읽음):
        둘레 = 읽음[max(0, c - 5):d + 5]
        예사 = float(np.median([q[2][1] - p[2][3] for p, q in zip(둘레, 둘레[1:]) if p[3] == q[3]] or [0]))
        for p, q in zip(읽음[c - 1:d], 읽음[c:d + 1]):
            if p[3] == q[3]:
                if q[2][1] - p[2][3] - 예사 > 0.7 * H:
                    return False
            elif any(같은높이(열, y, y + H) for 열, y in ((p[3], p[2][3] + 예사), (q[3], q[2][1] - 예사 - H))):
                return False
    return True


def _두줄사이(읽음, c, d):
    """작은 글자 두 줄이 나란한 자리에서 줄이 바뀌는 곳인가 — 어느 줄을 먼저 읽었는지 믿을 수 없음."""
    둘레 = 읽음[max(0, c - 1):d + 1]
    if len({z[3] for z in 둘레}) < 2:
        return False
    W = 두줄폭 * float(np.median([z[2][2] - z[2][0] for z in 읽음]))
    for _, _, b, 열, _ in 둘레:
        w = b[2] - b[0]
        if w < W and any(z[3] != 열 and z[2][2] - z[2][0] < W and _겹침(z[2], b[1], b[3])
                         and abs(z[2][0] + z[2][2] - b[0] - b[2]) < 2 * 두줄간 * w for z in 읽음):
            return True
    return False


def _곁글(읽음, c, d):
    """읽음[c:d] 가 본문 옆에 찍힌 윗주인가."""
    def 곁(k):
        _, _, b, 열, _ = 읽음[k]
        return min(((abs(z[2][0] + z[2][2] - b[0] - b[2]) / 2, z[2][2] - z[2][0]) for z in 읽음
                    if z[3] != 열 and _겹침(z[2], b[1], b[3])), default=(9e9, 0))
    if d == c:
        return False
    간 = float(np.median([곁(k)[0] for k in range(0, len(읽음), max(1, len(읽음) // 60))]))
    수 = sum(r < 곁글간 * 간 and w >= 곁글폭 * (읽음[k][2][2] - 읽음[k][2][0]) for k in range(c, d) for r, w in [곁(k)])
    return 수 > 0.5 * (d - c)


def _긴빠짐(전사, 읽음, c, d):
    """읽음[c:d](4글자 넘게)가 전사문에 통째로 없는 본문인가 — 본문만 한 한글이 확실하게 읽혔고 전사문 다른 곳에도 없음."""
    칸 = 읽음[c:d]
    글 = ''.join(z[0] for z in 칸)
    크기 = lambda 들, k: float(np.median([z[2][k + 2] - z[2][k] for z in 들]))
    if (np.median([z[1] for z in 칸]) < 긴확신 or np.mean([_한글(z[0]) for z in 칸]) < 0.8
            or 크기(칸, 0) < 0.75 * 크기(읽음, 0) or 크기(칸, 1) < 0.75 * 크기(읽음, 1)):
        return False
    온 = ''.join(전사)
    셋 = [''.join(z[0] for z in 칸[k:k + 3]) for k in range(len(칸) - 2)]
    return bool(글) and sum(t in 온 for t in 셋) < 0.5 * len(셋)      # 있으면 읽은 차례가 다른 것


def 후보찾기(글자들, raw, 검출줄):
    """검출줄: [(글자들, 확신들, 상자들, …)] — `대조.검출기기하` 의 줄(차례를 맞췄으면 그 줄). 없으면 후보도 없음."""
    전사 = [_글자(g[0]) for g in 글자들]
    읽음 = [(_글자(c), float(p), tuple(b[:4]), 열, j in (0, len(글) - 1))
            for 열, (글, 확신, 상자, *_) in enumerate(검출줄 or ()) for j, (c, p, b) in enumerate(zip(글, 확신, 상자))
            if c not in align.PUNCT_DROP]
    글 = [z[0] for z in 읽음]
    ops = difflib.SequenceMatcher(None, 전사, 글, autojunk=False).get_opcodes()
    맞은 = [z for tag, _, _, c, d in ops if tag == 'equal' for z in 읽음[c:d]]
    잘 = len(맞은) >= 잘맞음 * len(전사)
    창, (이웃확신, 칸확신) = 이웃창 if 잘 else None, 확신들[0 if 잘 else 1]
    후보, 바깥 = [], None
    for i, (tag, a, b, c, d) in enumerate(ops):
        n전, n읽 = b - a, d - c
        if tag == 'equal' or n전 == n읽 or n전 > 3 or n전 and (n읽 > 3 or not 글자수찾기):
            continue
        긴 = n읽 > 3
        if 긴 and not (잘 and 0 < i < len(ops) - 1 and _긴빠짐(전사, 읽음, c, d)):
            continue                              # 쪽 처음 · 끝은 이웃 쪽 글이나 판심일 수 있음
        if len(ops) < 2 or not (_이웃맞음(ops, i, -1, 창) and _이웃맞음(ops, i, 1, 창)):
            continue
        if any(g[3] for g in 글자들[max(0, a - 3):b + 3]):
            continue                              # SIC/의도적 원문 오식 주변은 제외
        # 전사문이 더 많은 쪽은 한글만 — 한자는 병기(윗주)거나 검출기가 놓친 얇은 글자(一 · 二)일 수 있음
        if not all(map(_한글, 전사[a:b])) or not 긴 and (not all(map(_글자인가, 글[c:d])) or len({z[3] for z in 읽음[c:d]}) > 1):
            continue
        # 앞 글자와 뒤 글자 사이의 원문 — 각주 · 틀이 시작되거나 뺀 글자가 있는 자리는 내지 않음
        틈 = raw[글자들[a - 1][2] if a else 0:글자들[a][1] if a < len(글자들) else len(raw)]
        if n전:
            틈 += raw[글자들[b - 1][2]:글자들[b][1] if b < len(글자들) else len(raw)]
            if "".join(raw[글자들[a][1]:글자들[b - 1][2]].split()) != "".join(g[0] for g in 글자들[a:b]):
                continue
        틈 = re.sub(r'<br\s*/?>|\{\{공백\}\}', '', 틈)
        if any(ch in '<>{|' or _글자인가(ch) for ch in 틈) or n전 > n읽 and re.search(r'\n\s*\n', 틈):
            continue                              # 문단이 바뀌는 자리의 덧글자는 따로 선 제목일 수 있음
        이웃 = 읽음[max(0, c - 3):c] + 읽음[d:d + 3]
        if min(z[1] for z in 이웃) < 이웃확신 or not 긴 and any(z[1] < 칸확신 for z in 읽음[c:d]):
            continue
        if any(o[0] != 'equal' and (n읽 and 글[c:d] == 전사[o[1]:o[2]] or n전 and 전사[a:b] == 글[o[3]:o[4]])
               for o in ops[max(0, i - 2):i] + ops[i + 1:i + 3]):
            continue                              # 바로 곁에서 거꾸로 남거나 모자람 = 읽은 차례가 다른 것
        if any(o[0] == ('insert' if n전 else 'delete') and abs(o[1] - a) <= 자리바뀜
               and (글[o[3]:o[4]] == 전사[a:b] if n전 else 전사[o[1]:o[2]] == 글[c:d]) for o in ops) and 0 in (n전, n읽):
            continue
        if _두줄사이(읽음, c, d) or _곁글(읽음, c, d) or not 긴 and not _칸성함(읽음, c, d, n전 > n읽, 맞은):
            continue
        if n읽:
            바깥 = 판심.바깥상자(검출줄) if 바깥 is None else 바깥
            if sum(z[2] in 바깥 for z in 읽음[c:d]) >= 0.3 * n읽:
                continue                          # 판심 · 본문 위 책 이름이나 주석
        칸 = [z[2] for z in 읽음[c:min(d, c + 6)] if z[3] == 읽음[c][3]] or [읽음[min(c, len(읽음) - 1)][2]]
        box = (min(q[0] for q in 칸), 칸[0][1], max(q[2] for q in 칸), 칸[-1][3])
        확신 = float(min(z[1] for z in 읽음[c:d] or 이웃))
        후 = dict(번호=a, 전사=''.join(g[0] for g in 글자들[a:b]), 스캔=''.join(글[c:d]), 칸=n읽, 전사확률=0.0,
                 확신=확신, 점수=float(abs(n전 - n읽)), 합의=True, 누락상자=box,
                 누락이웃=[읽음[c - 1][2] if c else box, box, 읽음[d][2] if d < len(읽음) else box])
        if n전:
            후.update(갈래='글자수', 끝번호=b - 1)
        else:                                     # 넣을 자리 = 다음 인쇄 글자 앞
            pos = 글자들[a][1] if a < len(글자들) else 글자들[-1][2]
            while a >= len(글자들) and raw[pos:pos + 1] in ("〮", "〯"):
                pos += 1
            후.update(갈래='누락', 시작=pos, 끝=pos, 앞=''.join(g[0] for g in 글자들[max(0, a - 5):a]),
                     뒤=''.join(g[0] for g in 글자들[a:a + 5]))
        후보.append(후)
    긴것 = [c for c in 후보 if not c['전사'] and c['점수'] > 3]
    if len(긴것) >= 3:                              # 한 쪽에 여럿이면 본문 위 주석이 섞인 것
        후보 = [c for c in 후보 if c not in 긴것]
    뺄 = {k for i in range(len(후보) - 몰림[1] + 1) if 후보[i + 몰림[1] - 1]['번호'] - 후보[i]['번호'] <= 몰림[0]
         for k in range(i, i + 몰림[1])}
    return [c for k, c in enumerate(후보) if k not in 뺄]
