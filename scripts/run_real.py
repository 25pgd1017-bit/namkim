"""실제 LLM으로 시연 시나리오 전체를 돌리고 제출용 실행 기록을 만든다.

사용법 (프로젝트 폴더에서):
    1) .env 에 NAMKIM_MODEL_LOW, NAMKIM_MODEL_HIGH, 그 회사 API 키, LANGSMITH_API_KEY 를 넣는다
    2) python scripts/run_real.py
    결과: out/trace.jsonl (자체 기록), out/real_run_report.md (요약), LangSmith 프로젝트의 trace

--demo 를 붙이면 키 없이 같은 흐름을 데모 모드로 돌려 스크립트가 동작하는지만 확인한다.
승격은 저가 모델이 실제로 틀렸을 때만 일어난다. 일어나지 않았으면 보고서에 그대로 적는다.
"""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEMO = "--demo" in sys.argv
if DEMO:
    os.environ["NAMKIM_MODE"] = "demo"
    os.environ["NAMKIM_OUT"] = tempfile.mkdtemp()

import app  # noqa: E402,F401  (.env 읽기)
from app import agent as A  # noqa: E402
from app.pipeline import OUT, Namkim  # noqa: E402

if not DEMO:
    missing = []
    if not A.model_name():
        missing.append("NAMKIM_MODEL_LOW / NAMKIM_MODEL_HIGH")
    prov = {str(A.model_for(t)).split(":")[0] for t in ("low", "high")}
    if "anthropic" in prov and not os.environ.get("ANTHROPIC_API_KEY"):
        missing.append("ANTHROPIC_API_KEY")
    if "openai" in prov and not os.environ.get("OPENAI_API_KEY"):
        missing.append("OPENAI_API_KEY")
    if missing:
        sys.exit("빠진 설정: " + ", ".join(missing) + "  (.env.example 참고)")
    if not os.environ.get("LANGSMITH_API_KEY"):
        print("주의: LANGSMITH_API_KEY 가 없어 LangSmith에는 남지 않고 out/trace.jsonl 에만 남습니다.")

b = Namkim()
b.reset()
print(f"모드: {b.mode} · 저가 {A.model_for('low')} · 상위 {A.model_for('high')}\n")
rows = []


def log(label: str, t: dict) -> None:
    route = " → ".join(f"{r['tier']}" for r in t.get("route") or []) or "-"
    esc = any("승격" in r["why"] for r in t.get("route") or [])
    bad = sum(1 for e in t["evidence"] if not e["verified"])
    rows.append((label, t["action"], route, "예" if esc else "", bad, t["reason"][:70]))
    print(f"{label:<22} {t['action']:<9} {route:<14} {'승격' if esc else '':<4} 폐기 {bad}  {t['reason'][:60]}")


for eid in ["e1", "e2", "e8", "e3"]:
    log(eid, b.run(eid))
if b.state["pending"]:
    log("승인", b.decide(b.state["pending"]["id"], True))
for eid in ["e4", "e5", "e6", "e7", "e9"]:
    log(eid, b.run(eid))
    if b.state["pending"] and eid == "e6":
        log("거절", b.decide(b.state["pending"]["id"], False))
for q in ["뭐 먼저 먹어야 해?", "두부 언제까지야?", "버려질 거 있어?", "오늘 날씨 어때?"]:
    t = b.ask(q)
    log("질문 " + q, t)
    print("   답:", (t.get("answer") or {}).get("text", ""))

kinds = {r[1] for r in rows}
esc_n = sum(1 for r in rows if r[3])
lines = [f"# 남김없이 실제 실행 기록 요약", "",
         f"- 실행 시각: {datetime.now():%Y-%m-%d %H:%M}",
         f"- 모드: {b.mode} · 저가 모델 `{A.model_for('low')}` · 상위 모델 `{A.model_for('high')}`",
         f"- LangSmith: {'프로젝트 ' + os.environ.get('LANGSMITH_PROJECT', 'default') if os.environ.get('LANGSMITH_API_KEY') else '키 없음 · 자체 기록만'}",
         f"- 기록 파일: `out/trace.jsonl` ({len(b.state['traces'])}건)",
         f"- 행동 종류: {', '.join(sorted(kinds))}",
         f"- 승격이 일어난 판단: {esc_n}건" + ("" if esc_n else " · 이번 실행에서는 저가 모델이 틀리지 않아 승격이 없었음"), "",
         "| 사건 | 행동 | 라우팅 | 승격 | 폐기된 근거 | 이유 |", "| --- | --- | --- | --- | --- | --- |"]
lines += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} |" for r in rows]
(OUT / "real_run_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
llm = [c for t in b.state["traces"] for c in t.get("tool_calls", []) if c.get("tool") == "llm"]
cost = {}
for c in llm:
    tier = c["arg"].split(" · ")[-1]
    x = cost.setdefault(tier, {"calls": 0, "ms": 0, "tokens_in": 0, "tokens_out": 0})
    x["calls"] += 1
    for k in ("ms", "tokens_in", "tokens_out"):
        x[k] += c.get(k, 0)
print("LLM 호출 비용:", json.dumps(cost, ensure_ascii=False))
real = {"at": f"{datetime.now():%Y-%m-%d %H:%M}", "mode": b.mode, "low": str(A.model_for("low")), "high": str(A.model_for("high")),
        "langsmith": os.environ.get("LANGSMITH_PROJECT", "default") if os.environ.get("LANGSMITH_API_KEY") else None,
        "traces": len(b.state["traces"]), "escalations": esc_n, "cost": cost,
        "rows": [dict(zip(("event", "action", "route", "escalated", "dropped", "reason"), r)) for r in rows]}
(ROOT / "eval/real_run.json").write_text(json.dumps(real, ensure_ascii=False, indent=1), encoding="utf-8")  # 사이트의 실행 기록 페이지가 읽는다
print(f"\n보고서: {OUT / 'real_run_report.md'}")
need = {"silent", "hold", "propose", "execute", "rejected"}
print("대회 필수 사례(실제 행동 · 침묵 · 보류 · 승인 거절):", "모두 있음" if need <= kinds else f"빠짐 {sorted(need - kinds)}")
