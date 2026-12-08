"""남김없이의 규칙 부분.

LLM에게 맡기면 안 되는 계산을 모았다.
- 냉장고 장부와 품목 카탈로그 대조
- 근거 문구 검증
- 집에서 먹을 수 있는 끼니 계산
- 소비기한이 이른 것부터 먹는 EDF 배정으로 예상 폐기량 계산
- 냉동과 나눔 처방과 탄소 환산
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"
CATALOG = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
FACTORS = CATALOG["factors"]

ITEM_RX = re.compile(
    r"^[-•*]\s*(?P<name>.+?)\s+(?P<qty>\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l|모|개|단|봉|구|팩|송이|마리|통))"
    r"\s*(?:\((?:소비기한|유통기한)\s*(?P<exp>20\d\d[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2})\))?\s*$")
ORDER_RX = re.compile(r"(?:주문|영수증)\s*번호\s*[:：]?\s*([A-Za-z0-9\-]+)")
GROCERY_WORDS = ("주문", "영수증", "배송", "구매", "결제")
QTY_RX = re.compile(r"\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l|모|개|단|봉|구|팩|송이|마리|통)(?![가-힣])")
# 상위 판독기: 글머리표가 없어도, 가격과 기한 표기가 섞여도 읽는다
LOOSE_RX = re.compile(
    r"^(?:[-•*]\s*)?(?P<name>[가-힣A-Za-z][가-힣A-Za-z ]*?)\s*(?P<qty>\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l|모|개|단|봉|구|팩|송이|마리|통))"
    r"(?P<rest>.*)$")
EXP_RX = re.compile(r"(?:소비기한|유통기한)\s*(20\d\d[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2})|~?\s*(\d{1,2}/\d{1,2})\s*까지")


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip()


ENTITIES = (("&nbsp;", " "), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'"), ("&amp;", "&"))
HTML_HINT = re.compile(r"<(?:br|p|div|tr|td|th|li|table|span|b|strong|html|body|font)\b", re.I)


def clean_body(body: str) -> str:
    """쇼핑몰 HTML 메일을 줄 단위 글로 바꾼다. 태그가 없으면 그대로 둔다."""
    if not HTML_HINT.search(body or ""):
        return body
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", body)
    t = re.sub(r"(?i)<br\s*/?>|</(?:p|div|tr|li|h\d|table)>", "\n", t)
    t = re.sub(r"(?i)</t[dh]>", " ", t)
    t = re.sub(r"<[^>]+>", "", t)
    for k, v in ENTITIES:
        t = t.replace(k, v)
    t = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), t)
    return "\n".join(x for x in (norm(l) for l in t.split("\n")) if x)


MULT_RX = re.compile(r"^\s*(?:[x×X*]\s*(\d+)\s*(?:개|봉|팩|통|입|단)?|(\d+)\s*(?:개|봉|팩|통|입))(?![가-힣\d])")


def dt(s: str) -> datetime:
    return datetime.fromisoformat(s[:16])


def d(s: str) -> date:
    return date.fromisoformat(s[:10])


def parse_date(s: str | None, now: date | None = None) -> date | None:
    """YYYY.MM.DD 또는 YYYY-MM-DD. now가 있으면 연도 없는 MM/DD도 가장 가까운 미래로 읽는다."""
    if not s:
        return None
    try:
        m = re.search(r"(20\d\d)\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})", s)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", s)
        if m and now:
            c = date(now.year, int(m.group(1)), int(m.group(2)))
            return c if c >= now - timedelta(days=180) else date(now.year + 1, c.month, c.day)
    except ValueError:
        return None
    return None


def match(name: str) -> dict | None:
    best, size = None, 0
    for e in CATALOG["items"]:
        for w in e["words"]:
            if w in name and len(w) > size:
                best, size = e, len(w)
    return best


def grams_of(qty: str, entry: dict | None) -> int:
    mm = re.search(r"\s*[x×X*]\s*(\d+)\s*$", qty or "")
    if mm:  # 200g x 2
        return grams_of(qty[:mm.start()], entry) * int(mm.group(1))
    m = re.match(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|L|l)\b", qty or "")
    if m:
        v = float(m.group(1))
        return int(v * 1000) if m.group(2) in ("kg", "L", "l") else int(v)
    return entry["grams"] if entry else 300


def make_item(n: int, name: str, qty: str, expiry: date | None, bought: date, quote: str) -> dict:
    e = match(name)
    g = grams_of(qty, e)
    portions = max(1, round((e["portions"] if e else 2) * g / (e["grams"] if e else 300)))
    shelf = e["shelf_days"] if e else 5
    exp = expiry or bought + timedelta(days=shelf)
    return {
        "id": f"i{n}", "name": e["key"] if e else norm(name), "label": norm(name), "qty": qty, "grams": g,
        "portions": portions, "left": portions, "expiry": exp.isoformat(),
        "expiry_from": ("유통기한 표시 · 소비기한은 더 길 수 있음" if "유통기한" in (quote or "") else "소비기한 표시") if expiry else (f"추정 기본값 {shelf}일" if e else "모르는 재료 · 기한 확인 필요"),
        "unsure": e is None and not expiry,
        "freeze": bool(e and e["freeze"]), "freeze_note": (e or {}).get("freeze_note", ""),
        "factor_name": e["factor"] if e else None, "factor": FACTORS.get(e["factor"]) if e else None,
        "factor_note": (e or {}).get("factor_note", ""), "known": e is not None, "kind": e["kind"] if e else "기타",
        "status": "fresh", "quote": quote,
    }


# ---------------- 메일 읽기 ----------------

def candidates(body: str) -> list[str]:
    """수량이 붙어 있고 카탈로그 식품 이름이 들어간 줄. 판독기가 읽어야 할 줄의 수를 센다."""
    out = []
    for l in body.splitlines():
        l = l.strip()
        if QTY_RX.search(l) and not re.search(r"합계|결제|금액|봉투", l):
            name = QTY_RX.split(l)[0]
            if match(name):
                out.append(l)
    return out


def body_sig(body: str) -> str:
    """주문번호 없는 영수증의 중복을 알아보는 열쇠: 식품 줄을 정리해 정렬한 것."""
    return "|".join(sorted(re.sub(r"\s+", "", l) for l in candidates(body)))


def is_grocery(subject: str, body: str) -> bool:
    text = subject + "\n" + body
    return any(w in text for w in GROCERY_WORDS) and bool(candidates(body))


def order_no(body: str) -> str | None:
    m = ORDER_RX.search(body)
    return m.group(1) if m else None


def demo_parse_low(body: str) -> dict:
    """저가 판독기 흉내. '- 품목 수량 (소비기한 날짜)' 형식만 읽는다. 데모 모드 전용."""
    items = []
    for line in body.splitlines():
        m = ITEM_RX.match(line.strip())
        if m:
            items.append({"name": m.group("name"), "qty": norm(m.group("qty")), "expiry": m.group("exp"),
                          "quote": line.strip()})
    return {"order_no": order_no(body), "items": items}


def demo_parse_high(body: str) -> dict:
    """상위 판독기 흉내. 글머리표 없는 줄과 가격과 '~12/09까지' 같은 기한도 읽고 식품이 아닌 줄은 뺀다."""
    items = []
    for line in body.splitlines():
        line = line.strip()
        if re.search(r"합계|결제|금액|봉투", line):
            continue
        for seg in re.split(r",\s+(?=[가-힣])", line):  # 한 줄에 여러 품목
            clean = re.sub(r"^\d+[.)]\s*", "", seg.replace("|", " "))  # 번호 목록 · 표
            clean = re.sub(r"[\[【<][^\]】>]*[\]】>]\s*", "", clean)  # [할인] 【특가】 <국산> 같은 꼬리표
            clean = re.sub(r"\((\d+(?:\.\d+)?\s*(?:kg|g|ml|L|l))\)", r" \1", clean)  # 시금치(200g)
            m = LOOSE_RX.match(clean.strip())
            if not m or not match(m.group("name")):
                continue
            rest = m.group("rest") or ""
            e = EXP_RX.search(rest)
            exp = (e.group(1) or e.group(2)) if e else None
            qty = norm(m.group("qty"))
            mx = MULT_RX.match(rest)
            n = int(mx.group(1) or mx.group(2)) if mx else 1
            if n > 1 and re.search(r"(kg|g|ml|L|l)$", qty):
                qty = f"{qty} x {n}"
            items.append({"name": norm(m.group("name")), "qty": qty, "expiry": exp, "quote": seg.strip()})
    return {"order_no": order_no(body), "items": items}


def needs_escalation(kept: list[dict], log: list[dict], body: str) -> str | None:
    """저가 판독 결과를 상위 모델로 올릴 이유. 없으면 None."""
    bad = sum(1 for x in log if not x["verified"])
    if bad:
        return f"근거 확인에서 {bad}건이 원문과 맞지 않음"
    miss = len(candidates(body)) - len(kept)
    if miss > 0:
        return f"식품 줄 {len(candidates(body))}개 중 {miss}개를 읽지 못함"
    return None


def verify_items(claims: dict, body: str, now: date | None = None) -> tuple[list[dict], list[dict]]:
    """LLM이 읽은 품목 줄이 원문에 글자 그대로 있는지 대조한다."""
    src = norm(body)
    kept, log = [], []
    for it in claims.get("items") or []:
        q = it.get("quote") or ""
        ok = bool(q) and norm(q) in src and norm(it.get("name", ""))[:2] in norm(q)
        exp = it.get("expiry")
        if ok and exp and parse_date(exp, now) and not re.search(re.escape(str(parse_date(exp, now).day)), q):
            ok = False  # 소비기한 숫자가 그 줄에 없으면 지어낸 날짜로 본다
        log.append({"field": "품목", "quote": q, "verified": ok})
        if ok:
            kept.append(it)
    return kept, log


# ---------------- 끼니와 EDF ----------------

def slots(profile: dict, calendar: list[dict], start: datetime, end: date, include_tentative: bool = False) -> list[dict]:
    out = []
    day = start.date()
    while day <= end:
        for s in profile["slots"]:
            if s["label"] == "아침" and profile.get("breakfast", True) is False:
                continue
            t = datetime.fromisoformat(f"{day.isoformat()}T{s['time']}")
            if t <= start:
                continue
            why = blocked(t, calendar, include_tentative)
            out.append({"at": t.isoformat(timespec="minutes"), "date": day.isoformat(), "label": s["label"],
                        "blocked": why})
        day += timedelta(days=1)
    return out


def blocked(t: datetime, calendar: list[dict], include_tentative: bool) -> str | None:
    for ev in calendar:
        if ev.get("status") == "tentative" and not include_tentative:
            continue
        a, b = dt(ev["start"]), dt(ev["end"])
        if ev["kind"] == "away" and a <= t <= b:
            return ev["title"]
        if ev["kind"] == "meal_out" and a - timedelta(minutes=30) <= t <= b:
            return ev["title"]
    return None


def edf(items: list[dict], slot_list: list[dict], per_meal: int) -> dict:
    """소비기한이 이른 것부터 먹는 배정. 한 끼에 서로 다른 재료 per_meal개까지 한 번씩."""
    left = {i["id"]: i["left"] for i in items if i["status"] == "fresh" and i["left"] > 0}
    exp = {i["id"]: i["expiry"] for i in items}
    name = {i["id"]: i["name"] for i in items}
    assign = []
    for s in slot_list:
        if s["blocked"]:
            continue
        cand = sorted((k for k, v in left.items() if v > 0 and exp[k] >= s["date"]), key=lambda k: (exp[k], name[k]))
        pick = cand[:per_meal]
        for k in pick:
            left[k] -= 1
        if pick:
            assign.append({**s, "ids": pick})
    return {"assign": assign, "left": {k: v for k, v in left.items() if v > 0}}


def assign_optimal(items: list[dict], slot_list: list[dict], per_meal: int) -> dict:
    """버려지는 무게가 가장 적은 배정 (최소 비용 유량, 정수 비용).
    주 비용: 1끼 분량 무게(mg)를 많이 먹을수록 이득. 보조 비용: 같은 무게면 이른 끼니에 먹는다.
    결과 형식은 edf()와 같다. 평가용 정답(oracle.py)과는 따로 짠 구현이다."""
    live = sorted((i for i in items if i["status"] == "fresh" and i["left"] > 0), key=lambda i: (i["expiry"], i["name"], i["id"]))
    sl = [s for s in slot_list if not s["blocked"]]
    n_i, n_s = len(live), len(sl)
    S, T = 0, 1 + n_i + n_s
    g: list[list] = [[] for _ in range(T + 1)]

    def add(u, v, cap, cost):
        g[u].append([v, cap, cost, len(g[v])])
        g[v].append([u, 0, -cost, len(g[u]) - 1])

    src = []
    for a, it in enumerate(live):
        src.append(len(g[S]))
        add(S, 1 + a, it["left"], -round(it["grams"] * 1000 / it["portions"]) * 1000)
    link = {}
    for a, it in enumerate(live):
        for b, x in enumerate(sl):
            if it["expiry"] >= x["date"]:
                link[(a, b)] = len(g[1 + a])
                add(1 + a, 1 + n_i + b, 1, b)
    for b in range(n_s):
        add(1 + n_i + b, T, per_meal, 0)
    while True:
        dist = [None] * (T + 1)
        prev = [None] * (T + 1)
        inq = [False] * (T + 1)
        dist[S] = 0
        q = [S]
        inq[S] = True
        head = 0
        while head < len(q):
            u = q[head]
            head += 1
            inq[u] = False
            for k, e in enumerate(g[u]):
                v, cap, cost = e[0], e[1], e[2]
                if cap > 0 and (dist[v] is None or dist[u] + cost < dist[v]):
                    dist[v] = dist[u] + cost
                    prev[v] = (u, k)
                    if not inq[v]:
                        inq[v] = True
                        q.append(v)
        if dist[T] is None or dist[T] >= 0:
            break
        f, v = None, T
        while v != S:
            u, k = prev[v]
            f = g[u][k][1] if f is None else min(f, g[u][k][1])
            v = u
        v = T
        while v != S:
            u, k = prev[v]
            g[u][k][1] -= f
            g[v][g[u][k][3]][1] += f
            v = u
    assign = []
    for b, x in enumerate(sl):
        ids = [live[a]["id"] for a in range(n_i) if (a, b) in link and g[1 + a][link[(a, b)]][1] == 0]
        if ids:
            assign.append({**x, "ids": ids})
    left = {}
    for a, it in enumerate(live):
        r = g[S][src[a]][1]
        if r:
            left[it["id"]] = r
    return {"assign": assign, "left": left}


def assigner():
    """기본은 최적 배정. NAMKIM_ASSIGN=greedy면 v1 그리디(EDF)로 돌린다 (평가 비교용)."""
    import os
    return edf if os.environ.get("NAMKIM_ASSIGN") == "greedy" else assign_optimal


def waste_of(items: list[dict], left: dict) -> list[dict]:
    out = []
    for i in items:
        u = left.get(i["id"], 0)
        if u:
            g = round(i["grams"] * u / i["portions"])
            out.append({"id": i["id"], "name": i["name"], "units": u, "grams": g,
                        "co2": round(g / 1000 * i["factor"], 3) if i["factor"] else None,
                        "expiry": i["expiry"], "freeze": i["freeze"], "freeze_note": i["freeze_note"]})
    return out


def risk(state: dict, now: datetime, include_tentative: bool = False) -> dict:
    items = [i for i in state["fridge"] if not i.get("unsure")]  # 기한을 모르는 재료는 계산에서 빼고 따로 묻는다
    dropped = (state.get("history") or {}).get("dropped") or {}
    if dropped:  # 두 번 이상 버린 재료는 하루 일찍 상한다고 보고 더 서둘러 배정한다
        items = [{**i, "expiry": (d(i["expiry"]) - timedelta(days=1)).isoformat()} if dropped.get(i["name"], 0) >= 2 else i for i in items]
    live = [i for i in items if i["status"] == "fresh" and i["left"] > 0]
    if not live:
        return {"waste": [], "grams": 0, "co2": 0.0, "assign": [], "slots": []}
    end = max(d(i["expiry"]) for i in live)
    sl = slots(state["profile"], state["calendar"], now, end, include_tentative)
    r = assigner()(items, sl, state["profile"]["per_meal"])
    w = waste_of(items, r["left"])
    return {"waste": w, "grams": sum(x["grams"] for x in w), "co2": round(sum(x["co2"] or 0 for x in w), 3),
            "assign": r["assign"], "slots": sl}


def compare(state: dict, now: datetime, expiry: dict | None = None) -> dict:
    """같은 장부를 그리디(EDF)와 최소비용 유량 두 방식으로 배정해 버려질 양을 나란히 낸다.
    expiry는 {재료 id: 새 기한}으로, 온도 실험실이 예측한 기한을 넣어 볼 때 쓴다. 장부는 바꾸지 않는다."""
    expiry = expiry or {}
    dropped = (state.get("history") or {}).get("dropped") or {}
    items = []
    for i in state["fridge"]:
        if i.get("unsure"):
            continue
        e = expiry.get(i["id"], i["expiry"])
        if dropped.get(i["name"], 0) >= 2 and i["id"] not in expiry:
            e = (d(e) - timedelta(days=1)).isoformat()
        items.append({**i, "expiry": e})
    live = [i for i in items if i["status"] == "fresh" and i["left"] > 0]
    out = {"slots": [], "items": [{"id": i["id"], "name": i["name"], "expiry": i["expiry"], "left": i["left"]} for i in live]}
    if not live:
        for k in ("edf", "opt"):
            out[k] = {"assign": [], "waste": [], "grams": 0, "co2": 0.0}
        return out
    sl = slots(state["profile"], state["calendar"], now, max(d(i["expiry"]) for i in live), False)
    out["slots"] = sl
    for k, f in (("edf", edf), ("opt", assign_optimal)):
        r = f(items, sl, state["profile"]["per_meal"])
        w = waste_of(items, r["left"])
        out[k] = {"assign": r["assign"], "waste": w, "grams": sum(x["grams"] for x in w), "co2": round(sum(x["co2"] or 0 for x in w), 3)}
    return out


def remedy(state: dict, now: datetime) -> dict:
    """냉동할 수 있는 것은 냉동하고 남는 것만 나눔으로 돌린 뒤 식단을 다시 짠다."""
    before = risk(state, now)
    freeze_ids = [w["id"] for w in before["waste"] if w["freeze"]]
    sim = {**state, "fridge": [{**i, "status": "frozen"} if i["id"] in freeze_ids else i for i in state["fridge"]]}
    after = risk(sim, now)
    share = after["waste"] if state["profile"].get("share", True) else []
    left_g = 0 if share or not after["waste"] else after["grams"]
    first_block = next((s["at"] for s in after["slots"] if s["blocked"]), None)
    at_risk = {w["id"] for w in before["waste"]}
    meals = [a for a in after["assign"] if (first_block is None or a["at"] < first_block) and set(a["ids"]) & at_risk]
    if not meals:
        meals = [a for a in after["assign"] if set(a["ids"]) & at_risk][:3]
    by = {i["id"]: i for i in state["fridge"]}
    return {
        "before": before, "freeze": [{"id": k, "name": by[k]["name"], "note": by[k]["freeze_note"]} for k in freeze_ids],
        "share": share, "meals": [{"at": m["at"], "label": m["label"], "uses": [by[k]["name"] for k in m["ids"]]} for m in meals],
        "saved_g": before["grams"] - left_g, "saved_co2": round(before["co2"] - (0 if share or not after["waste"] else after["co2"]), 3),
        "left_g": left_g,
    }


# ---------------- 데모 모드 식단 이름과 메시지 ----------------

DISHES = CATALOG["dishes"]  # 파이썬과 브라우저 엔진이 같은 표를 읽는다
MIXED = [(set(a), b) for a, b in DISHES["mixed"]]
MAIN = [(set(a), b) for a, b in DISHES["main"]]
SIDE = [(set(a), b) for a, b in DISHES["side"]]
PROTEIN_WAY = DISHES["way"]


def _kind(name: str) -> str:
    e = match(name)
    return e["kind"] if e else "기타"


def _take(rest: set, table: list) -> list[str]:
    out = []
    for need, dish in table:
        if need <= rest:
            out.append(dish)
            rest -= need
    return out


def demo_dish(uses: list[str]) -> str:
    """데모 모드의 식단 이름. 국 · 볶음 같은 주된 요리와 과일 · 유제품 곁들임을 따로 짓는다."""
    rest = set(uses)
    parts = _take(rest, MIXED)
    mains = {u for u in rest if _kind(u) in ("단백질", "채소", "기타")}
    sides = rest - mains
    main = _take(mains, [x for x in MAIN if len(x[0]) > 1])
    prot = sorted(u for u in mains if u in PROTEIN_WAY)
    if prot:  # 남은 채소는 단백질 요리에 넣는다
        veg = sorted(mains - set(prot))
        main.append(f"{' '.join(veg) + ' 넣은 ' if veg else ''}{prot[0]} {PROTEIN_WAY[prot[0]]}")
        main += [f"{p} {PROTEIN_WAY[p]}" for p in prot[1:]]
        mains.clear()
    main += _take(mains, [x for x in MAIN if len(x[0]) == 1])
    if mains:
        main.append(f"{' '.join(sorted(mains))} 볶음")
    side = _take(sides, SIDE) + sorted(sides)
    head = " · ".join(parts + main)
    if side:
        return (head + " · 곁들임 " if head else "") + " · ".join(side)
    return head


def demo_message(to: str, share: list[dict], leave: str) -> str:
    stuff = ", ".join(f"{s['name']} {s['grams']}g" for s in share)
    return f"{to}에게: {leave}부터 집을 비워서 {stuff}이 남을 것 같아. 오늘 중에 가져가서 먹어 줄 수 있어?"


def catalog_rows() -> list[list[str]]:
    """근거 표: 재료, 적용 분류, 계수, 추정 기본값."""
    rows = []
    for e in CATALOG["items"]:
        cls = e["factor"] + (f" ({e['factor_note']})" if e.get("factor_note") else "")
        rows.append([e["key"], cls, f"{FACTORS[e['factor']]:.2f}",
                     f"{e['shelf_days']}일" + (f" · 냉동 가능: {e['freeze_note']}" if e["freeze"] else " · 냉동 비권장")])
    return rows


# ---------------- 사용자 질문 ----------------

def jo(word: str, a: str, b: str) -> str:
    """받침이 있으면 a, 없으면 b. 예: jo('두부','은','는') -> '두부는'"""
    ch = word[-1] if word else ""
    has = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    return word + (a if has else b)


def answer_rule(state: dict, now: datetime, q: str) -> dict:
    """장부에 있는 사실만으로 답한다. 장부 밖 질문이면 intent는 none."""
    live = [i for i in state["fridge"] if i["left"] > 0]
    e = match(q)
    it = next((i for i in live if e and i["name"] == e["key"]), None)
    gone = None if it or not e else next((i for i in state["fridge"] if i["name"] == e["key"]), None)
    r = risk(state, now)
    nxt = {}
    for a in r["assign"]:
        for k in a["ids"]:
            nxt.setdefault(k, a)
    md = lambda s: f"{int(s[5:7])}/{int(s[8:10])}"

    def cite(i):
        return {"item": i["name"], "id": i["id"], "quote": i["quote"]}

    if "버려" in q or "위험" in q:
        if not r["waste"]:
            return {"intent": "risk", "text": "지금 일정대로면 버려질 음식이 없어요.", "cites": []}
        by = {i["id"]: i for i in live}
        txt = " · ".join(f"{w['name']} {w['grams']}g (소비기한 {md(w['expiry'])})" for w in r["waste"])
        return {"intent": "risk", "text": f"지금 일정대로면 {txt}. 합계 {r['grams']}g, {r['co2']:g}kgCO2e가 버려져요.",
                "cites": [cite(by[w['id']]) for w in r["waste"] if w["id"] in by]}
    if gone:
        how = "나눔으로 보냈거나 다 먹어서" if gone["status"] == "fresh" else "장부에서 빠져서"
        return {"intent": "gone", "text": f"{jo(gone['name'], '은', '는')} {how} 냉장고에 남아 있지 않아요.", "cites": [cite(gone)]}
    if e and not it:
        return {"intent": "absent", "text": f"{jo(e['key'], '은', '는')} 장부에 없어요. 장 본 기록에 없거나 다른 이름으로 적혔을 수 있어요.", "cites": []}
    if it and "보관" in q and it["status"] == "frozen":
        return {"intent": "store", "text": f"{jo(it['name'], '은', '는')} 냉동 칸에 있어요. {md(it['freeze_until'])}까지 드시면 돼요.", "cites": [cite(it)]}
    if it and "보관" in q:
        tip = f"냉동하면 한 달쯤 더 둘 수 있어요. {it['freeze_note']}" if it["freeze"] else "냉동은 권하지 않아요."
        return {"intent": "store", "text": f"{jo(it['name'], '은', '는')} 냉장으로 {md(it['expiry'])}까지예요. {tip}", "cites": [cite(it)]}
    if it and any(w in q for w in ("언제", "기한", "까지")):
        return {"intent": "expiry", "text": f"{jo(it['name'], '은', '는')} {md(it['expiry'])}까지예요. ({it['expiry_from']})", "cites": [cite(it)]}
    if it and any(w in q for w in ("남", "얼마")):
        g = round(it["grams"] * it["left"] / it["portions"])
        return {"intent": "left", "text": f"{jo(it['name'], '은', '는')} {it['left']}끼 분량, 약 {g}g 남았어요.", "cites": [cite(it)]}
    if any(w in q for w in ("저녁", "점심", "아침", "해 먹", "메뉴")):
        by = {i["id"]: i for i in live}
        nx = next((a for a in sorted(r["assign"], key=lambda a: a["at"]) if any(k in by for k in a["ids"])), None)
        if not nx:
            return {"intent": "meal", "text": "아직 배정된 끼니가 없어요. 장 본 기록이 들어오면 계획을 세워요.", "cites": []}
        used = [by[k] for k in dict.fromkeys(nx["ids"]) if k in by]
        return {"intent": "meal", "text": f"다음 끼니는 {md(nx['at'])} {nx['label']}이에요. {', '.join(i['name'] for i in used)}부터 쓰면 기한 안에 다 먹을 수 있어요.", "cites": [cite(i) for i in used]}
    if any(w in q for w in ("먼저", "뭐 먹", "먹어야", "부터")):
        fresh = sorted((i for i in live if i["status"] == "fresh"), key=lambda i: (i["expiry"], i["name"]))[:3]
        if not fresh:
            return {"intent": "first", "text": "냉장고에 먹을 재료가 없어요.", "cites": []}
        parts = []
        for i in fresh:
            a = nxt.get(i["id"])
            parts.append(f"{i['name']} ({md(i['expiry'])}까지" + (f", {md(a['at'])} {a['label']}에 배정)" if a else ", 배정된 끼니 없음)"))
        return {"intent": "first", "text": "소비기한이 가까운 순서로 " + " · ".join(parts) + " 순이에요.", "cites": [cite(i) for i in fresh]}
    if "냉동" in q:
        fz = [i for i in live if i["status"] == "frozen"]
        can = [w for w in r["waste"] if w["freeze"]]
        txt = ("냉동한 재료: " + ", ".join(i["name"] + (f" ({md(i['freeze_until'])}까지)" if i.get("freeze_until") else "") for i in fz) + ".") if fz else "아직 냉동한 재료는 없어요."
        if can:
            txt += " 지금 냉동하면 막을 수 있는 재료: " + ", ".join(f"{w['name']} ({w['freeze_note']})" for w in can) + "."
        return {"intent": "freeze", "text": txt, "cites": [cite(i) for i in fz]}
    if "탄소" in q or "co2" in q.lower():
        return {"intent": "co2", "text": f"지금 버려질 위험이 있는 생산 탄소는 {r['co2']:g}kgCO2e이고 승인으로 막은 양은 {state['saved']['co2']:g}kgCO2e예요.", "cites": []}
    if it:
        return {"intent": "item", "text": f"{it['name']}: {it['left']}끼 분량 남음, {md(it['expiry'])}까지, {'냉동 중' if it['status'] == 'frozen' else '냉장'}.", "cites": [cite(it)]}
    return {"intent": "none", "text": "장부에서 근거를 찾지 못해 답하지 않을게요. 재료 이름이나 '뭐 먼저 먹어야 해'처럼 물어봐 주세요.", "cites": []}


def verify_answer(state: dict, ans: dict) -> list[dict]:
    """답변이 인용한 재료와 근거 문구가 장부에 그대로 있는지 확인한다."""
    by = {i["id"]: i for i in state["fridge"]}
    names = {i["name"] for i in state["fridge"] if i["left"] > 0}
    log = []
    for c in ans.get("cites") or []:
        i = by.get(c.get("id"))
        ok = bool(i) and i["name"] == c.get("item") and i["quote"] == c.get("quote")
        log.append({"field": "인용", "quote": f"{c.get('item')} · {c.get('quote', '')}"[:80], "verified": ok})
    for n in re.findall(r"[가-힣]{1,6}", ans.get("text", "")):
        e = match(n)
        if e and e["key"] == n and n not in names:
            log.append({"field": "언급", "quote": n, "verified": False})
    return log


UPD_EAT = ("먹었", "먹음")
UPD_DROP = ("버렸", "버림")
UPD_FREEZE = ("냉동했", "얼렸")
UPD_LEFT = ("남았", "남아")
UPD_GONE = ("떨어졌", "다 썼")
UPD_SPOIL = ("상했", "곰팡이")


def parse_update(q: str, state: dict) -> dict | None:
    """'두부 반 먹었어' '딸기 버렸어' '닭가슴살 냉동했어' '우유 반 남았어' '어제 거 다 먹었어' 처럼 장부를 바꾸는 짧은 말을 읽는다."""
    if re.search(r"\?|얼마|몇|언제|뭐|무엇|어때", q):  # 묻는 말은 장부를 바꾸지 않는다
        return None
    e = match(q)
    if not e:
        if any(w in q for w in UPD_EAT) and state.get("to_confirm"):
            return {"op": "confirm", "name": "계획한 끼니", "id": None, "amount": len(state["to_confirm"])}
        return None
    if any(w in q for w in UPD_GONE):
        op = "eat"
    elif any(w in q for w in UPD_SPOIL + UPD_DROP):
        op = "drop"
    elif any(w in q for w in UPD_FREEZE):
        op = "freeze"
    elif any(w in q for w in UPD_LEFT):
        op = "left"
    elif any(w in q for w in UPD_EAT):
        op = "eat"
    else:
        return None
    it = next((i for i in state["fridge"] if i["name"] == e["key"] and (i["left"] > 0 or op == "left") and (op != "freeze" or i["status"] == "fresh")
               and i["status"] != "gone"), None)
    amt = None
    if it:
        m = re.search(r"(\d+)\s*(?:끼|개|번)", q)
        if op == "left":  # 남은 양을 새로 알려 줌
            amt = max(1, round(it["portions"] / 2)) if "반" in q else 1 if "조금" in q else min(it["portions"], int(m.group(1))) if m else it["left"]
        elif any(w in q for w in UPD_GONE) or re.search(r"(^|\s)(다|전부|모두)(\s|$)", q) or op == "drop" and not m and "반" not in q:
            amt = it["left"]
        elif "반" in q:
            amt = max(1, math.ceil(it["left"] / 2))
        elif m:
            amt = min(it["left"], int(m.group(1)))
        else:
            amt = 1
    return {"op": op, "name": e["key"], "id": it["id"] if it else None, "amount": amt}


def dates_view(names: list[str]) -> dict:
    """사진이나 직접 고른 음식마다 평균 유통기한과 소비기한 참고값을 돌려준다. 근거가 없으면 앱 추정치라고 밝힌다."""
    rows, seen = [], set()
    for n in names:
        e = match(n)
        if not e or e["key"] in seen:
            continue
        seen.add(e["key"])
        d = e.get("dates") or {}
        src = CATALOG.get("date_sources", {}).get(d.get("src", ""), None)
        row = {"name": e["key"], "kind": e["kind"], "type": d.get("type", ""), "use_by": d.get("use_by"), "consume": d.get("consume"),
               "use_by_range": d.get("use_by_range"), "consume_range": d.get("consume_range"), "fresh": d.get("fresh"),
               "note": d.get("note", ""), "estimate": e["shelf_days"], "source": src}
        if row["use_by"] and row["consume"]:
            row["gain"] = round(row["consume"] / row["use_by"] - 1, 2)
        rows.append(row)
    both = [r for r in rows if r["use_by"] and r["consume"]]
    summary = None
    if both:
        u = sum(r["use_by"] for r in both) / len(both)
        c = sum(r["consume"] for r in both) / len(both)
        summary = {"n": len(both), "use_by": round(u, 1), "consume": round(c, 1), "gain_days": round(c - u, 1)}
    return {"rows": rows, "summary": summary, "unknown": [n for n in names if not match(n)]}
