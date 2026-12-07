"""라우터 실측: 영수증 형식별로 저가와 상위 판독기가 품목을 얼마나 맞히는지, 승격 신호가 제때 켜지는지 잰다.

기본은 데모 판독기(정규식)끼리 비교한다. --agent 를 붙이면 .env 의 저가 · 상위 모델로 같은 비교를 하고
걸린 시간도 잰다. 실제 모델 결과로 라우터 기준값(본문 길이 · 품목 수)을 다시 정하는 것이 목적이다.
결과: eval/router_report.json, eval/router_report.md
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
AGENT = "--agent" in sys.argv

import app  # noqa: E402,F401
from app import agent as A  # noqa: E402
from app import core  # noqa: E402

HERE = Path(__file__).parent
DAY = date(2026, 12, 7)


def read(body: str, tier: str) -> tuple[dict, float]:
    t0 = time.perf_counter()
    if AGENT:
        ev = {"id": "bench", "sender": "bench@example.org", "subject": "영수증", "at": "2026-12-07T20:00", "body": body}
        out = A.parse_order(ev, [], [], tier)
    else:
        out = core.demo_parse_low(body) if tier == "low" else core.demo_parse_high(body)
    return out, time.perf_counter() - t0


def score(claims: dict, body: str, gold: list) -> dict:
    kept, log = core.verify_items(claims, body, DAY)
    got = set()
    for k in kept:
        e = core.match(k["name"])
        if e:
            got.add((e["key"], core.norm(k.get("qty", "")).replace(" ", "")))
    g = {(n, q) for n, q in gold}
    tp = len(got & g)
    return {"tp": tp, "found": len(got), "gold": len(g), "dropped": sum(1 for x in log if not x["verified"]),
            "escalate": core.needs_escalation(kept, log, body), "candidates": len(core.candidates(body))}


def main() -> None:
    rs = json.loads((HERE / "receipts.json").read_text(encoding="utf-8"))
    rows = []
    for r in rs:
        r = {**r, "body": core.clean_body(r["body"])}
        lo, tl = read(r["body"], "low")
        hi, th = read(r["body"], "high")
        sl, sh = score(lo, r["body"], r["gold"]), score(hi, r["body"], r["gold"])
        rows.append({"id": r["id"], "format": r["format"], "gold": sl["gold"], "low_tp": sl["tp"], "high_tp": sh["tp"],
                     "low_found": sl["found"], "high_found": sh["found"], "escalate": bool(sl["escalate"]), "why": sl["escalate"],
                     "candidates": sl["candidates"], "chars": len(r["body"]), "low_s": round(tl, 3), "high_s": round(th, 3)})

    def rec(k):
        return round(sum(x[k] for x in rows) / sum(x["gold"] for x in rows), 3)

    def prec(k, f):
        return round(sum(x[k] for x in rows) / max(1, sum(x[f] for x in rows)), 3)

    need = [x for x in rows if x["low_tp"] < x["gold"]]
    fired = [x for x in rows if x["escalate"]]
    routed = [x for x in rows if x["escalate"]]
    final_tp = sum(x["high_tp"] if x["escalate"] else x["low_tp"] for x in rows)
    rep = {
        "mode": "agent" if AGENT else "demo",
        "low": str(A.model_for("low")) if AGENT else "데모 저가 판독기 (글머리표 형식만)",
        "high": str(A.model_for("high")) if AGENT else "데모 상위 판독기 (가격 · ~까지 · 글머리표 없는 줄)",
        "n_receipts": len(rows), "n_items": sum(x["gold"] for x in rows),
        "low_recall": rec("low_tp"), "high_recall": rec("high_tp"), "low_precision": prec("low_tp", "low_found"), "high_precision": prec("high_tp", "high_found"),
        "router_recall": round(final_tp / sum(x["gold"] for x in rows), 3),
        "escalation_rate": round(len(routed) / len(rows), 3),
        "escalation_hit": round(len([x for x in fired if x in need]) / max(1, len(fired)), 3),
        "escalation_catch": round(len([x for x in need if x["escalate"]]) / max(1, len(need)), 3),
        "rows": rows,
    }
    (HERE / "router_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    md = [f"# 라우터 실측 ({'실제 모델' if AGENT else '데모 판독기'})", "",
          f"영수증 {rep['n_receipts']}장 · 품목 {rep['n_items']}개 · 저가 `{rep['low']}` · 상위 `{rep['high']}`", "",
          "| 지표 | 값 |", "| --- | --- |",
          f"| 저가만 썼을 때 품목 재현율 | {rep['low_recall']} |", f"| 상위만 썼을 때 품목 재현율 | {rep['high_recall']} |",
          f"| 라우터(저가 → 필요하면 승격) 재현율 | {rep['router_recall']} |", f"| 상위 모델 호출 비율 | {rep['escalation_rate']} |",
          f"| 승격 신호가 켜졌을 때 저가가 실제로 놓친 비율 | {rep['escalation_hit']} |", f"| 저가가 놓친 영수증 중 승격으로 잡은 비율 | {rep['escalation_catch']} |", "",
          "| 영수증 | 형식 | 정답 | 저가 | 상위 | 승격 |", "| --- | --- | --- | --- | --- | --- |"]
    md += [f"| {x['id']} | {x['format']} | {x['gold']} | {x['low_tp']} | {x['high_tp']} | {'예' if x['escalate'] else ''} |" for x in rows]
    md += ["", "데모 판독기는 정규식이라 표 형식 · 번호 목록 · 한 줄 여러 품목은 둘 다 놓친다. 이 표는 승격 신호가 제대로 켜지는지 확인하는 용도이며 모델의 실력을 뜻하지 않는다. 실제 모델 값은 `python eval/router_bench.py --agent`로 잰다."]
    (HERE / "router_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
