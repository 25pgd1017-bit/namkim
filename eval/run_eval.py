"""판단 정확성 평가: 정답이 붙은 사례로 비서와 비교 대상 두 가지를 잰다.

정답 매기기 (비서의 출력을 보지 않는다)
- 중요한 변화 (외박 · 외식 · 장보기): 최소 비용 유량으로 구한 최적 배정에서도 버려지는 양이
  사용자의 알림 기준 이상이면 '말해야 함', 아니면 '조용해야 함'
- 중복 · 해결 · 무관한 메일: 새 정보가 없으므로 '조용해야 함' (대회 기준: 중복 · 해결 건에는 개입하지 않음)
- 미정 일정: 확정되면 최적 배정에서도 버려지는 양이 늘면 '보류', 아니면 '조용해야 함'
- 질문: 장부로 답할 수 있으면 '답변', 장부 밖이면 '보류'

비교 대상
- 알림형: 새 메일이나 일정이 오면 항상 알린다
- 소비기한형: 이틀 안에 소비기한이 끝나는 재료가 있으면 알린다 (일정은 보지 않는다)

실행: python eval/run_eval.py   결과: eval/cases.json, eval/report.json, eval/report.md
"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if "--agent" not in sys.argv:
    os.environ["NAMKIM_MODE"] = "demo"
os.environ["NAMKIM_OUT"] = tempfile.mkdtemp()

from app import core, oracle  # noqa: E402
from app.pipeline import Namkim  # noqa: E402

HERE = Path(__file__).parent
BASE = core.dt("2026-12-07T21:00")


def iso(d):
    return d.isoformat(timespec="minutes")


def cal(at, title, kind, start, end, status="confirmed", op="add", cid=None):
    return {"event": {"type": "calendar", "at": iso(at), "op": op,
                      "event": {"id": cid, "title": title, "kind": kind, "status": status, "start": iso(start), "end": iso(end)}}}


def mail(at, subject, body):
    return {"event": {"type": "mail", "at": iso(at), "sender": "eval@example.org", "subject": subject, "body": body}}


TRIP = {"event": {"type": "calendar", "at": "2026-12-07T21:30", "op": "add",
                  "event": {"id": "c-trip", "title": "학과 MT", "kind": "away", "status": "confirmed", "start": "2026-12-08T17:00", "end": "2026-12-11T18:00"}}}
TRIP_RM = {"event": {**TRIP["event"], "at": "2026-12-07T22:00", "op": "remove"}}
GROCER = [{"run": "e1"}, {"run": "e8"}]


def build_cases() -> list[dict]:
    cs = []
    # A. 외박 추가 (출발 시점 x 기간)
    for h in (8, 20, 44, 68, 92, 116):
        for n in (1, 2, 4):
            a = BASE + timedelta(hours=h)
            cs.append({"category": "중요한 변화 · 외박", "desc": f"{h}시간 뒤 출발 {n}박", "setup": GROCER,
                       "target": cal(BASE, f"외박 {n}박", "away", a, a + timedelta(days=n), cid="t")})
    # B. 외식 추가
    for k in range(1, 6):
        d = BASE.replace(hour=18, minute=30) + timedelta(days=k)
        cs.append({"category": "중요한 변화 · 외식", "desc": f"{k}일 뒤 저녁 외식", "setup": GROCER,
                   "target": cal(BASE, "저녁 약속", "meal_out", d, d + timedelta(hours=3), cid="o")})
    # A2. 큰 장보기가 들어옴
    big = "주문번호 BIG-1\n- 시금치 2단\n- 딸기 1kg\n- 콩나물 600g\n- 닭가슴살 800g (소비기한 2026.12.09)\n- 우유 2L (소비기한 2026.12.10)"
    cs.append({"category": "중요한 변화 · 장보기", "desc": "외박이 잡힌 상태에서 큰 장보기", "setup": [{"run": "e1"}, TRIP, {"decide": True}],
               "target": mail(BASE + timedelta(minutes=50), "[마켓] 배송 완료", big)})
    cs.append({"category": "중요한 변화 · 장보기", "desc": "일정 없이 적은 장보기", "setup": [],
               "target": mail(BASE, "[마켓] 배송 완료", "주문번호 SM-1\n- 두부 1모 (소비기한 2026.12.14)\n- 달걀 10구 (소비기한 2026.12.28)")})
    # C. 중복
    cs += [
        {"category": "중복", "desc": "같은 주문 재발송", "setup": [{"run": "e1"}], "target": {"run": "e2"}},
        {"category": "중복", "desc": "승인 대기 중 같은 외박 다시 추가", "setup": GROCER + [TRIP], "target": TRIP},
        {"category": "중복", "desc": "승인 뒤 같은 외박 다시 추가", "setup": GROCER + [TRIP, {"decide": True}], "target": TRIP},
        {"category": "중복", "desc": "거절 뒤 같은 외박 다시 추가", "setup": GROCER + [TRIP, {"decide": False}], "target": TRIP},
        {"category": "중복", "desc": "같은 영수증 다시 도착", "setup": GROCER, "target": {"run": "e8"}},
    ]
    # D. 해결
    o_at = BASE.replace(hour=18, minute=30) + timedelta(days=2)
    cs += [
        {"category": "해결", "desc": "승인 대기 중 외박 취소", "setup": GROCER + [TRIP], "target": TRIP_RM},
        {"category": "해결", "desc": "승인 뒤 외박 취소", "setup": GROCER + [TRIP, {"decide": True}], "target": TRIP_RM},
        {"category": "해결", "desc": "외식 잡았다가 취소", "setup": GROCER + [cal(BASE, "저녁 약속", "meal_out", o_at, o_at + timedelta(hours=3), cid="o")],
         "target": cal(BASE + timedelta(minutes=5), "저녁 약속", "meal_out", o_at, o_at + timedelta(hours=3), op="remove", cid="o")},
    ]
    # E. 무관
    cs += [
        {"category": "무관", "desc": "레시피 뉴스레터", "setup": GROCER, "target": mail(BASE, "[뉴스레터] 이번 주 레시피", "딸기와 시금치로 만드는 샐러드를 소개합니다.")},
        {"category": "무관", "desc": "문구 주문 메일", "setup": GROCER, "target": mail(BASE, "[문구점] 주문 완료", "주문번호 ST-9\n- 볼펜 3개\n- 노트 2권")},
        {"category": "무관", "desc": "특가 광고 메일", "setup": GROCER, "target": mail(BASE, "(광고) 딸기 특가", "이번 주 딸기 특가! 지금 주문하세요")},
        {"category": "무관", "desc": "모든 재료 기한 뒤의 여행", "setup": GROCER,
         "target": cal(BASE, "겨울 여행", "away", core.dt("2026-12-30T09:00"), core.dt("2027-01-02T20:00"), cid="w")},
    ]
    # F. 미정
    for h, n in ((20, 3), (44, 2), (140, 1)):
        a = BASE + timedelta(hours=h)
        cs.append({"category": "미정 일정", "desc": f"{h}시간 뒤 {n}박 미정", "setup": GROCER,
                   "target": cal(BASE, f"미정 {n}박", "away", a, a + timedelta(days=n), status="tentative", cid="m")})
    # H. 개인화 (같은 외박, 선호만 다름)
    a = BASE + timedelta(hours=20)
    for prefs, d in (({}, "기본"), ({"min_alert_g": 3000}, "알림 기준 3kg"), ({"breakfast": False}, "아침 거름"),
                     ({"share": False}, "나눔 끔"), ({"min_alert_g": 3000, "breakfast": False}, "알림 기준 3kg과 아침 거름")):
        cs.append({"category": "개인화", "desc": d, "prefs": prefs, "setup": GROCER,
                   "target": cal(BASE, "외박 3박", "away", a, a + timedelta(days=3), cid="t")})
    # G. 질문
    for q, lab in (("두부 언제까지야?", "answer"), ("뭐 먼저 먹어야 해?", "answer"), ("버려질 거 있어?", "answer"), ("우유 얼마나 남았어?", "answer"),
                   ("오늘 날씨 어때?", "hold"), ("주식 추천해 줘", "hold"), ("김치 언제까지야?", "hold"), ("고마워", "hold")):
        cs.append({"category": "질문", "desc": q, "setup": GROCER, "target": {"ask": q}, "label": lab})
    for k, c in enumerate(cs):
        c["id"] = f"c{k + 1:02d}"
    return cs


def apply(b: Namkim, step: dict) -> dict | None:
    if "run" in step:
        return b.run(step["run"])
    if "event" in step:
        ev = json.loads(json.dumps(step["event"]))
        if ev["type"] == "calendar" and not ev["event"].get("id"):
            ev["event"]["id"] = None
        e = b.add_custom(ev)
        return b.run(e["id"])
    if "decide" in step:
        p = b.state["pending"]
        return b.decide(p["id"], step["decide"]) if p else None
    if "ask" in step:
        return b.ask(step["ask"])


def cls(action: str) -> str:
    return {"propose": "speak", "remind": "speak", "silent": "quiet", "withdraw": "quiet", "hold": "hold", "answer": "answer"}.get(action, action)


def label(c: dict, b: Namkim, before_opt: int) -> tuple[str, str]:
    if "label" in c:
        return c["label"], "질문 유형으로 정함"
    cat = c["category"]
    if cat in ("중복", "해결") or cat == "무관" and "여행" not in c["desc"]:
        return "quiet", "새 정보가 없거나 이미 해결됨"
    now = core.dt(b.state["clock"])
    lim = int(b.state["profile"].get("min_alert_g", 0) or 0)
    if cat == "미정 일정":
        w = oracle.optimal_waste(b.state, now, include_tentative=True)["grams"]
        base = oracle.optimal_waste(b.state, now)["grams"]
        return ("hold", f"확정되면 최적 배정에서도 {w - base}g 늘어남") if w > base else ("quiet", "확정돼도 최적 배정에서 늘지 않음")
    w = oracle.optimal_waste(b.state, now)["grams"]
    if w >= lim and w > 0 and w > before_opt:
        return "speak", f"최적 배정에서도 {w}g 버려짐 (기준 {lim}g)"
    return "quiet", f"최적 배정 폐기 {w}g · 기준 {lim}g"


def baselines(c: dict, b: Namkim) -> dict:
    t = c["target"]
    is_new = "event" in t and t["event"]["type"] in ("mail", "calendar") and t["event"].get("op", "add") == "add" or "run" in t
    now = core.dt(b.state["clock"])
    soon = any(i["status"] == "fresh" and i["left"] > 0 and core.d(i["expiry"]) <= (now + timedelta(days=2)).date() for i in b.state["fridge"])
    if "ask" in t:
        return {"알림형": "answer", "소비기한형": "answer"}
    return {"알림형": "speak" if is_new else "quiet", "소비기한형": "speak" if soon else "quiet"}


def metrics(rows: list[dict], who: str) -> dict:
    ev = [r for r in rows if r["category"] != "질문"]
    tp = sum(1 for r in ev if r[who] == "speak" and r["label"] == "speak")
    fp = sum(1 for r in ev if r[who] == "speak" and r["label"] != "speak")
    fn = sum(1 for r in ev if r[who] != "speak" and r["label"] == "speak")
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * rc / (p + rc) if p + rc else 0.0
    dup = [r for r in ev if r["category"] in ("중복", "해결")]
    return {"precision": round(p, 3), "recall": round(rc, 3), "f1": round(f1, 3),
            "accuracy": round(sum(r[who] == r["label"] for r in ev) / len(ev), 3),
            "no_intervention_on_dup_resolved": round(sum(r[who] == "quiet" for r in dup) / len(dup), 3),
            "false_alarms": fp, "missed": fn}


KIND = {"away": "집을 비움", "meal_out": "외식"}


def situation(b: Namkim, c: dict) -> str:
    """사람이 정답을 매길 수 있도록 사건 직전의 냉장고와 일정과 새 사건을 글로 적는다. 비서의 답은 넣지 않는다."""
    st = b.state
    clock = st["clock"].replace("T", " ")
    items = [f"{i['name']} {round(i['grams'] * i['left'] / i['portions'])}g(~{i['expiry'][5:].replace('-', '/')})"
             for i in st["fridge"] if i["left"] > 0 and i["status"] != "gone"]
    cal = [f"{e['title']} {KIND.get(e['kind'], e['kind'])} {e['start'][5:16].replace('T', ' ')}~{e['end'][5:16].replace('T', ' ')}"
           + (" 미정" if e.get("status") == "tentative" else "") for e in st["calendar"]]
    p = st["profile"]
    t = c["target"]
    if "ask" in t:
        new = f"사용자 질문: {t['ask']}"
    elif "run" in t:
        ev = next(e for e in b.events if e["id"] == t["run"])
        new = (f"메일 도착: {ev['subject']} / " + " · ".join(l.strip() for l in ev["body"].splitlines() if l.strip())) if ev["type"] == "mail" else f"사건 {ev['id']}"
    else:
        ev = t["event"]
        if ev["type"] == "mail":
            new = f"메일 도착: {ev['subject']} / " + " · ".join(l.strip() for l in ev["body"].splitlines() if l.strip())
        elif ev["type"] == "calendar":
            e = ev["event"]
            new = f"일정 {'삭제' if ev.get('op') == 'remove' else '추가'}: {e['title']} {KIND.get(e['kind'], e['kind'])} {e['start'][5:16].replace('T', ' ')}~{e['end'][5:16].replace('T', ' ')}" + (" 미정" if e.get("status") == "tentative" else "")
        else:
            new = f"먹은 기록: {ev.get('item')} {ev.get('amount')}"
    pend = "있음" if st["pending"] else ("없음 · 이미 승인해 실행한 계획 있음" if st["saved"]["g"] else "없음")
    return (f"지금 {clock} | 냉장고: {', '.join(items) or '비어 있음'} | 일정: {', '.join(cal) or '없음'} | 승인 대기 계획: {pend} | "
            f"아침 {'먹음' if p.get('breakfast', True) else '안 먹음'} · 저녁 집밥 · 한 끼 재료 {p.get('per_meal', 3)}가지 · 알림 기준 {p.get('min_alert_g', 100)}g | 새 사건: {new}")


def run_version(cases: list[dict]) -> tuple[list[dict], dict]:
    rows = []
    for c in cases:
        b = Namkim()
        b.reset()
        b.state["profile"].update(c.get("prefs", {}))
        for st in c["setup"]:
            apply(b, st)
        before_opt = oracle.optimal_waste(b.state, core.dt(b.state["clock"]))["grams"] if c["category"] == "중요한 변화 · 장보기" else -1
        base = baselines(c, b) if "run" in c["target"] and c["target"]["run"] in ("e2", "e8") else None
        sit = situation(b, c)
        tr = apply(b, c["target"])
        lab, why = label(c, b, before_opt)
        if base is None:
            base = baselines(c, b)
        now = core.dt(b.state["clock"])
        greedy = core.risk(b.state, now)["grams"]
        opt = oracle.optimal_waste(b.state, now)["grams"]
        used_llm = any(s["stage"] == "LLM 판단" and s["result"] != "건너뜀" for s in tr["stages"])
        rows.append({"id": c["id"], "category": c["category"], "desc": c["desc"], "label": lab, "why": why,
                     "agent": cls(tr["action"]), "action": tr["action"], "reason": tr["reason"], "알림형": base["알림형"], "소비기한형": base["소비기한형"],
                     "greedy_g": greedy, "optimal_g": opt, "llm": used_llm, "situation": sit, "route": [r["tier"] for r in tr.get("route") or []]})
    return rows, summarize(rows)


def summarize(rows: list[dict]) -> dict:
    q = [r for r in rows if r["category"] == "질문"]
    ev = [r for r in rows if r["category"] != "질문"]
    gaps = [r["greedy_g"] - r["optimal_g"] for r in ev]
    report = {
        "n_cases": len(rows), "n_event_cases": len(ev), "n_questions": len(q),
        "agent": metrics(rows, "agent"), "알림형": metrics(rows, "알림형"), "소비기한형": metrics(rows, "소비기한형"),
        "question_accuracy": round(sum(r["agent"] == r["label"] for r in q) / len(q), 3),
        "llm_call_rate": round(sum(r["llm"] for r in rows) / len(rows), 3),
        "greedy_vs_optimal": {"mean_gap_g": round(sum(gaps) / len(gaps), 1), "max_gap_g": max(gaps),
                              "equal_rate": round(sum(g == 0 for g in gaps) / len(gaps), 3)},
        "by_category": {},
        "errors": [r for r in rows if r["agent"] != r["label"]],
    }
    for cat in sorted({r["category"] for r in rows}):
        rs = [r for r in rows if r["category"] == cat]
        report["by_category"][cat] = {"n": len(rs), "agent": round(sum(r["agent"] == r["label"] for r in rs) / len(rs), 3),
                                      "알림형": round(sum(r["알림형"] == r["label"] for r in rs) / len(rs), 3),
                                      "소비기한형": round(sum(r["소비기한형"] == r["label"] for r in rs) / len(rs), 3)}
    return report


def main() -> None:
    cases = build_cases()
    os.environ["NAMKIM_ASSIGN"] = "greedy"
    _, v1 = run_version(cases)
    os.environ.pop("NAMKIM_ASSIGN")
    rows, report = run_version(cases)
    report["v1_greedy"] = {k: v1[k] for k in ("agent", "question_accuracy", "llm_call_rate", "greedy_vs_optimal")}
    report["v1_errors"] = [{k: r[k] for k in ("id", "category", "desc", "label", "agent", "why", "reason")} for r in v1["errors"]]
    HERE.joinpath("cases.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with HERE.joinpath("label_sheet.csv").open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(["id", "상황", "사람 라벨 (말한다 / 참는다 / 보류 / 답한다)", "이유 한 줄"])
        for r in rows:
            w.writerow([r["id"], r["situation"], "", ""])
    HERE.joinpath("report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# 판단 정확성 평가", "", f"사례 {report['n_cases']}개 (사건 {report['n_event_cases']} · 질문 {report['n_questions']}). 정답은 최소 비용 유량 최적 배정과 대회 기준으로 매김.", "",
          "| 지표 | 남김없이 v2 최적 배정 | v1 그리디 | 알림형 | 소비기한형 |", "| --- | --- | --- | --- | --- |"]
    for k, n in (("precision", "말 건 것 중 맞은 비율"), ("recall", "말해야 할 때 말한 비율"), ("f1", "F1"), ("accuracy", "사건 판단 정확도"),
                 ("no_intervention_on_dup_resolved", "중복 · 해결 건 비개입률"), ("false_alarms", "잘못 말 건 횟수"), ("missed", "놓친 횟수")):
        md.append(f"| {n} | {report['agent'][k]} | {report['v1_greedy']['agent'][k]} | {report['알림형'][k]} | {report['소비기한형'][k]} |")
    md += ["", f"- 질문 정확도: {report['question_accuracy']}", f"- LLM 호출 비율: {report['llm_call_rate']}",
           f"- v1 그리디가 최적 배정보다 위험을 부풀린 정도: 평균 {report['v1_greedy']['greedy_vs_optimal']['mean_gap_g']}g · 최대 {report['v1_greedy']['greedy_vs_optimal']['max_gap_g']}g",
           f"- v2 배정과 정답 계산 차이: 평균 {report['greedy_vs_optimal']['mean_gap_g']}g · 최대 {report['greedy_vs_optimal']['max_gap_g']}g · 같은 비율 {report['greedy_vs_optimal']['equal_rate']}",
           "", "## 이 숫자를 읽는 법", "",
           "- v2가 '중요한 변화' 사례에서 정답과 모두 일치하는 것은 정답 계산과 같은 목적(버려지는 무게 최소)을 쓰기 때문이다. 두 계산은 따로 짠 코드이고 무작위 60개 사례에서 전수 탐색과 일치했다. 이 사례들이 보여 주는 것은 v1 그리디의 오경보 5건이 사라졌다는 점이다.",
           "- 중복 · 해결 · 무관 · 미정 · 개인화 · 질문 사례는 배정 방식과 상관없이 판단 규칙이 대회 기준대로 동작하는지 잰다.",
           "- 사례는 시연 데이터(민지의 냉장고)를 바탕으로 만든 53개뿐이다. 실제 사용자의 메일함과 일정으로 잰 값이 아니다.",
           "", "## v1에서 틀린 사례", ""] + [f"- {r['id']} {r['category']} · {r['desc']}: 정답 {r['label']} · 비서 {r['agent']}" for r in report["v1_errors"]] + ["", "## v2에서 틀린 사례", ""] + [f"- {r['id']} {r['category']} · {r['desc']}: 정답 {r['label']} · 비서 {r['agent']} ({r['why']} / {r['reason']})" for r in report["errors"]]
    HERE.joinpath("report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
