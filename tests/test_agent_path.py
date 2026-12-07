"""Deep Agents 경로를 실제 API 없이 확인한다. 저가 모델과 상위 모델 역할의 가짜 모델이 도구를 부르고 일부러 틀린 답을 낸다."""
import json
import os
import tempfile

os.environ["NAMKIM_OUT"] = tempfile.mkdtemp()

from langchain_core.language_models.chat_models import BaseChatModel  # noqa: E402
from langchain_core.messages import AIMessage, ToolMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402

import app.agent as A  # noqa: E402

FULL = [
    {"name": "국산 두부", "qty": "1모", "expiry": "2026-12-12", "quote": "- 국산 두부 1모 (소비기한 2026.12.12)"},
    {"name": "저지방 우유", "qty": "1L", "expiry": "2026-12-10", "quote": "- 저지방 우유 1L (소비기한 2026.12.10)"},
    {"name": "시금치", "qty": "1단", "expiry": None, "quote": "- 시금치 1단"},
    {"name": "콩나물", "qty": "300g", "expiry": None, "quote": "- 콩나물 300g"},
    {"name": "설향 딸기", "qty": "500g", "expiry": None, "quote": "- 설향 딸기 500g"},
    {"name": "닭가슴살", "qty": "400g", "expiry": "2026-12-10", "quote": "- 닭가슴살 400g (소비기한 2026.12.10)"},
    {"name": "우리밀 식빵", "qty": "1봉", "expiry": "2026-12-14", "quote": "- 우리밀 식빵 1봉 (소비기한 2026.12.14)"},
    {"name": "무항생제 달걀", "qty": "10구", "expiry": "2026-12-28", "quote": "- 무항생제 달걀 10구 (소비기한 2026.12.28)"},
    {"name": "애호박", "qty": "1개", "expiry": None, "quote": "- 애호박 1개"},
]


class Fake(BaseChatModel):
    tier: str = "low"

    @property
    def _llm_type(self):
        return "fake"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        sys_text = str(messages[0].content)
        task = "parse" if "메일 판독" in sys_text else "plan" if "식단 담당" in sys_text else "ask"
        if not any(isinstance(m, ToolMessage) for m in messages):
            calls = {"parse": [{"name": "read_event", "args": {"event_id": "e1"}, "id": "a"}, {"name": "read_fridge", "args": {}, "id": "b"}],
                     "plan": [{"name": "read_plan", "args": {}, "id": "c"}],
                     "ask": [{"name": "read_fridge", "args": {}, "id": "d"}, {"name": "read_risk", "args": {}, "id": "e"}]}[task]
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="", tool_calls=calls))])
        if task == "parse":
            # 저가 모델은 세 줄을 빠뜨리고 원문에 없는 품목을 하나 지어낸다
            items = FULL[:6] + [{"name": "한우 등심", "qty": "300g", "expiry": "2026-12-09", "quote": "- 한우 등심 300g (소비기한 2026.12.09)"}] if self.tier == "low" else FULL
            ans = {"order_no": "GM-20261207-0412", "items": items}
        elif task == "plan":
            ans = {"meals": [{"at": "2026-12-08T07:30", "dish": "콩나물 두부국과 우유", "uses": ["콩나물", "두부", "우유", "소고기"]}],
                   "message": "서연아 내일부터 MT라서 남는 재료 좀 가져가 줄래?"}
        else:
            fridge = json.loads(next(m.content for m in messages if isinstance(m, ToolMessage) and '"quote"' in m.content))
            tofu = next(i for i in fridge if i["name"] == "두부")
            quote = "지어낸 근거" if self.tier == "low" else tofu["quote"]
            ans = {"text": f"두부는 {tofu['expiry']}까지예요.", "cites": [{"item": "두부", "id": tofu["id"], "quote": quote}]}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=json.dumps(ans, ensure_ascii=False)))])


def test_agent_mode_routes_and_escalates(monkeypatch):
    monkeypatch.delenv("NAMKIM_MODE", raising=False)
    monkeypatch.setattr(A, "model_name", lambda: "fake")
    monkeypatch.setattr(A, "model_for", lambda tier: Fake(tier=tier))
    from app.pipeline import Namkim
    b = Namkim()
    b.reset()
    assert b.mode == "agent"
    t1 = b.run("e1")
    assert [r["tier"] for r in t1["route"]] == ["low", "high"]  # 빠진 줄과 지어낸 품목 때문에 승격
    assert "승격" in t1["route"][1]["why"]
    names = [i["name"] for i in b.state["fridge"]]
    assert "애호박" in names and not any("한우" in n for n in names)
    assert any(not e["verified"] and "한우" in e["quote"] for e in t1["evidence"])
    assert {c["tool"] for c in t1["tool_calls"]} >= {"read_event", "read_fridge"}
    t3 = b.run("e3")
    assert t3["action"] == "propose" and t3["route"][-1]["tier"] == "high"
    p = b.state["pending"]
    assert "소고기" not in p["meals"][0]["uses"]
    assert all(s["name"] in p["message"] for s in p["share"])
    tq = b.ask("두부 언제까지야?")
    assert [r["tier"] for r in tq["route"]] == ["low", "high"] and tq["action"] == "answer"
    assert all(x["verified"] for x in tq["evidence"] if "저가" not in x["field"])


def test_extract_json_survives_messy_model_output():
    messy = '좋아요. 계획입니다.\n```json\n{"meals": [{"at": "2026-12-08T07:30", "dish": "콩나물국 {맑게}", "uses": ["콩나물"]}], "message": ""}\n```\n도움이 되었길!'
    assert A.extract_json(messy)["meals"][0]["dish"] == "콩나물국 {맑게}"
    assert A.extract_json('{"a": 1} 최종 답 {"meals": [], "message": ""}') == {"meals": [], "message": ""}


def test_plan_agent_declares_subagents_and_seeds_files(monkeypatch):
    seen = {}

    def fake_run(prompt, tools, ask, tag, tier="low", calls=None, subagents=None, files=None):
        seen.update(subagents=[s["name"] for s in subagents], files=sorted(files))
        return {"meals": [], "message": ""}

    monkeypatch.setattr(A, "_run", fake_run)
    A.name_plan({"meals": [], "freeze": [], "share": [{"name": "우유", "grams": 750}], "share_to": "서연", "leave": "12월 8일"}, [], [], "high", {"dropped": {}})
    assert seen == {"subagents": ["menu-namer", "message-writer"], "files": ["/plan/history.json", "/plan/skeleton.json"]}
