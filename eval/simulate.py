"""일주일 시뮬레이션: 비서가 실제로 버리는 양을 줄이는지와 계획이 지킬 수 있는 것인지 잰다.

같은 장보기와 같은 일정을 세 가지 방식으로 흘려 보낸다.
- 비서 없음: 집에서 먹는 끼니마다 남은 재료 가운데 아무거나 고른다.
- 소비기한 알림: 같은 습관이지만 하루 안에 기한이 끝나는 재료를 먼저 먹는다.
- 남김없이: 일정이 생길 때 app/core.py의 같은 계산(risk · remedy)으로 계획을 내고
  사용자가 승인하면 그 끼니에는 계획대로 먹고 냉동과 나눔을 한다. 승인률을 100%와 70%로 나눠 잰다.
계획 끼니가 아닌 끼니는 세 방식 모두 같은 습관으로 먹는다. 남김없이는 출발 전에만 끼어든다.

이 결과는 사람의 습관을 가정한 시뮬레이션이다. 실제 효과는 field/의 실사용 기록으로 다시 재야 한다.
"""
from __future__ import annotations

import copy
import json
import random
import statistics
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from app import core  # noqa: E402

N = 300
START = datetime(2026, 12, 7, 18, 0)
PROFILE = {"slots": [{"label": "아침", "time": "07:30"}, {"label": "저녁", "time": "19:00"}], "per_meal": 3,
           "breakfast": True, "share": True, "min_alert_g": 100, "share_to": "친구"}
PERISHABLE = [e for e in core.CATALOG["items"] if e["shelf_days"] <= 10]


def scenario(rng: random.Random) -> dict:
    basket = rng.sample(PERISHABLE, rng.randint(6, 10))
    items = []
    for n, e in enumerate(basket, 1):
        mult = rng.choice([1, 1, 1, 2])
        exp = START.date() + timedelta(days=max(1, e["shelf_days"] + rng.randint(-1, 2)))
        items.append(core.make_item(n, e["key"], f"{e['grams'] * mult}g", exp, START.date(), e["key"]))
    cal, made = [], []
    for k in range(rng.choice([0, 1, 1, 2])):  # 외박
        s = START + timedelta(days=rng.randint(1, 6), hours=rng.choice([0, 3, 14]))
        e = s + timedelta(days=rng.randint(1, 3))
        cal.append({"id": f"a{k}", "title": f"외박{k}", "kind": "away", "status": "confirmed", "start": s.isoformat(timespec="minutes"), "end": e.isoformat(timespec="minutes")})
        made.append(max(START, s - timedelta(hours=rng.randint(6, 48))))
    for k in range(rng.choice([0, 1, 2])):  # 외식
        s = (START + timedelta(days=rng.randint(1, 7))).replace(hour=18, minute=30)
        cal.append({"id": f"o{k}", "title": f"외식{k}", "kind": "meal_out", "status": "confirmed", "start": s.isoformat(timespec="minutes"),
                    "end": (s + timedelta(hours=3)).isoformat(timespec="minutes")})
        made.append(max(START, s - timedelta(hours=rng.randint(4, 48))))
    order = sorted(range(len(cal)), key=lambda i: made[i])
    pref = [i["name"] for i in items]
    rng.shuffle(pref)
    return {"items": items, "cal": [cal[i] for i in order], "made": [made[i] for i in order], "pref": pref}


def run(sc: dict, policy: str, seed: int, approve_rate: float = 1.0, habit: str = "random") -> dict:
    rng = random.Random(seed)
    st = {"profile": copy.deepcopy(PROFILE), "fridge": copy.deepcopy(sc["items"]), "calendar": [], "meals": []}
    end = max(core.d(i["expiry"]) for i in st["fridge"]) + timedelta(days=1)
    planned, out = {}, {"waste": 0, "frozen": 0, "shared": 0, "alerts": 0, "proposals": 0, "meals_planned": 0, "meals_kept": 0}
    pending = list(zip(sc["made"], sc["cal"]))
    t = START
    all_slots = core.slots(PROFILE, [], START, end)  # 시각만 쓰고 막힘은 그때그때 본다
    for s in all_slots:
        at = core.dt(s["at"])
        while pending and pending[0][0] <= at:  # 이 끼니 전에 생긴 일정을 반영한다
            made, ev = pending.pop(0)
            st["calendar"].append(ev)
            if policy == "namkim":
                r = core.risk(st, made)
                if r["grams"] >= PROFILE["min_alert_g"]:
                    out["proposals"] += 1
                    if rng.random() < approve_rate:
                        rm = core.remedy(st, made)
                        by = {i["id"]: i for i in st["fridge"]}
                        for f in rm["freeze"]:
                            it = by[f["id"]]
                            out["frozen"] += round(it["grams"] * it["left"] / it["portions"])
                            it["status"] = "frozen"
                        for w in rm["share"]:
                            it = by[w["id"]]
                            out["shared"] += w["grams"]
                            it["left"] = max(0, it["left"] - w["units"])
                        for m in rm["meals"]:
                            planned[m["at"]] = m["uses"]
                            out["meals_planned"] += 1
        if core.blocked(at, st["calendar"], False):
            continue
        day = at.date()
        live = [i for i in st["fridge"] if i["status"] == "fresh" and i["left"] > 0 and core.d(i["expiry"]) >= day]
        chosen = []
        if s["at"] in planned:  # 계획한 끼니는 계획대로 먹는다
            want = planned.pop(s["at"])
            ok = all(any(i["name"] == u for i in live) for u in want)
            out["meals_kept"] += ok
            chosen = [next(i for i in live if i["name"] == u) for u in want if any(i["name"] == u for i in live)]
        rest = [i for i in live if i not in chosen]
        if policy == "expiry":
            soon = [i for i in rest if (core.d(i["expiry"]) - day).days <= 1]
            out["alerts"] += len(soon)
            rng.shuffle(rest)
            rest.sort(key=lambda i: (core.d(i["expiry"]) - day).days > 1)
        elif habit == "favorite":  # 좋아하는 재료부터 먹는 사람: 장면마다 정해진 선호 순서
            rest.sort(key=lambda i: sc["pref"].index(i["name"]) if i["name"] in sc["pref"] else 99)
        elif habit == "careful":  # 기한이 이른 것부터 챙겨 먹는 꼼꼼한 사람
            rng.shuffle(rest)
            rest.sort(key=lambda i: i["expiry"])
        else:
            rng.shuffle(rest)
        chosen += rest[: max(0, PROFILE["per_meal"] - len(chosen))]
        for i in chosen:
            i["left"] -= 1
    for i in st["fridge"]:
        if i["status"] == "fresh" and i["left"] > 0:
            out["waste"] += round(i["grams"] * i["left"] / i["portions"])
    return out


def main() -> None:
    rows = {k: [] for k in ("none", "expiry", "namkim", "namkim70")}
    for seed in range(N):
        sc = scenario(random.Random(seed))
        rows["none"].append(run(sc, "none", seed))
        rows["expiry"].append(run(sc, "expiry", seed))
        rows["namkim"].append(run(sc, "namkim", seed))
        rows["namkim70"].append(run(sc, "namkim", seed, 0.7))
    name = {"none": "비서 없음", "expiry": "소비기한 알림", "namkim": "남김없이 · 모두 승인", "namkim70": "남김없이 · 70% 승인"}
    base = statistics.mean(r["waste"] for r in rows["none"])
    summary = []
    for k, rs in rows.items():
        w = [r["waste"] for r in rs]
        planned = sum(r["meals_planned"] for r in rs)
        summary.append({"key": k, "name": name[k], "waste_g": round(statistics.mean(w)), "waste_sd": round(statistics.pstdev(w)),
                        "reduction": round(1 - statistics.mean(w) / base, 3) if base else 0,
                        "frozen_g": round(statistics.mean(r["frozen"] for r in rs)), "shared_g": round(statistics.mean(r["shared"] for r in rs)),
                        "alerts": round(statistics.mean(r["alerts"] + r["proposals"] for r in rs), 2),
                        "plan_kept": round(sum(r["meals_kept"] for r in rs) / planned, 3) if planned else None,
                        "zero_waste_share": round(sum(1 for x in w if x == 0) / len(w), 3)})
    habits = []
    for h, hn in (("random", "아무거나 고르는 사람"), ("favorite", "좋아하는 것부터 먹는 사람"), ("careful", "기한 이른 것부터 먹는 꼼꼼한 사람")):
        a = [run(scenario(random.Random(sd)), "none", sd, habit=h)["waste"] for sd in range(N)]
        b = [run(scenario(random.Random(sd)), "namkim", sd, habit=h)["waste"] for sd in range(N)]
        ma, mb = statistics.mean(a), statistics.mean(b)
        habits.append({"key": h, "name": hn, "none_g": round(ma), "namkim_g": round(mb), "reduction": round(1 - mb / ma, 3) if ma else 0})
    rep = {"n": N, "summary": summary, "habits": habits,
           "assumptions": ["장보기 6~10가지 · 소비기한 10일 이하 재료 · 기한은 재료별 기본값에서 -1~+2일",
                           "외박 0~2번 1~3박 · 외식 0~2번 · 일정은 출발 6~48시간 전에 생김",
                           "아침과 저녁 집밥 · 한 끼에 재료 3가지 · 계획 밖 끼니는 남은 재료 중 무작위로 고름",
                           "냉동과 나눔은 버림에서 빼고 따로 셈 · 사람의 습관과 승인률은 가정값"]}
    (HERE / "sim_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# 일주일 시뮬레이션", "", f"무작위 장보기와 일정 {N}가지를 네 방식으로 흘려 보냈다.", "",
          "| 방식 | 평균 버림 g | 줄어든 비율 | 냉동 g | 나눔 g | 알림 · 제안 수 | 계획 끼니를 지킬 수 있던 비율 | 하나도 안 버린 비율 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    md += [f"| {s['name']} | {s['waste_g']} ± {s['waste_sd']} | {s['reduction']:.0%} | {s['frozen_g']} | {s['shared_g']} | {s['alerts']} | {s['plan_kept'] if s['plan_kept'] is not None else '-'} | {s['zero_waste_share']:.0%} |" for s in summary]
    md += ["", "## 습관을 바꿔도 줄어드는가", "", "| 사람 | 비서 없음 | 남김없이 | 줄어든 비율 |", "| --- | --- | --- | --- |"]
    md += [f"| {h['name']} | {h['none_g']}g | {h['namkim_g']}g | {h['reduction']:.0%} |" for h in habits]
    md += ["", "## 가정", ""] + [f"- {a}" for a in rep["assumptions"]] + ["", "실제 사람의 습관은 이보다 덜 무작위일 수 있다. 효과의 크기는 field/ 실사용 기록으로 다시 재야 한다."]
    (HERE / "sim_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
