"""시나리오와 직접 입력과 검증 단계와 브라우저 엔진 일치를 확인한다. 실행: python -m pytest -q"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

os.environ["NAMKIM_MODE"] = "demo"
os.environ["NAMKIM_OUT"] = tempfile.mkdtemp()

from fastapi.testclient import TestClient  # noqa: E402

from app import core  # noqa: E402
from app.main import app, bot  # noqa: E402

c = TestClient(app)


ASKS = ["우유 언제까지야?", "뭐 먼저 먹어야 해?", "버려질 거 있어?", "두부 얼마나 남았어?", "냉동한 거 뭐야", "탄소 얼마야", "오늘 날씨 어때?", "소고기 언제까지야?", "닭가슴살 어떻게 보관해?", "오늘 저녁 뭐 해 먹지?", "외박 가기 전에 뭐부터 먹을까?"]


def scenario(approve: bool) -> dict:
    bot.reset()
    out = []
    T = lambda r: [r["trace"]["action"], r["trace"]["reason"], r["trace"].get("route") or []]
    for e in ["e1", "e2", "e8"]:
        out.append(T(c.post(f"/api/run/{e}").json()))
    wi = c.post("/api/whatif", json={"start": "2026-12-08T17:00", "nights": 3}).json()
    out.append(T(c.post("/api/run/e3").json()))
    pv = c.get("/api/state").json()["preview"]
    pid = c.get("/api/state").json()["pending"]["id"]
    out.append(T(c.post(f"/api/decide/{pid}", json={"approve": approve}).json()))
    for e in ["e4", "e5", "e6", "e7", "e9"]:
        out.append(T(c.post(f"/api/run/{e}").json()))
    asks = []
    for q in ASKS:
        t = c.post("/api/ask", json={"q": q}).json()["trace"]
        asks.append([t["action"], t["answer"]["text"], [x["id"] for x in t["answer"]["cites"]]])
    upd = []
    for q in ["콩나물 다 먹었어", "딸기 버렸어", "닭가슴살 냉동했어", "애호박 반 먹었어", "김치 먹었어"]:
        tt = c.post("/api/ask", json={"q": q}).json()["trace"]
        upd.append([tt["action"], tt["reason"], (tt.get("answer") or {}).get("text")])
    out.append(T(c.post("/api/events", json={"type": "consume", "at": "2026-12-09T09:00", "item": "두부", "amount": "all"}).json()))
    out.append(T(c.post("/api/events", json={"type": "calendar", "at": "2026-12-09T09:20", "op": "remove", "event": {
        "id": "c-trip", "title": "학과 MT", "kind": "away", "start": "2026-12-08T17:00", "end": "2026-12-11T18:00"}}).json()))
    st = c.get("/api/state").json()
    return {"whatif": wi, "preview": pv, "steps": out, "asks": asks, "upd": upd, "discarded": st.get("discarded") or [],
            "notices": [[n["level"], n["text"], bool(n.get("delivered"))] for n in st["notices"]], "saved": st["saved"],
            "risk": st["risk"]["grams"], "fridge": [[i["name"], i["left"], i["status"], i["expiry"], i["kind"]] for i in st["fridge"]]}


def test_approve_path():
    s = scenario(True)
    acts = [a for a, _, _ in s["steps"]]
    assert acts[:10] == ["silent", "silent", "silent", "propose", "execute", "remind", "silent", "propose", "hold", "remind"]
    assert s["saved"]["g"] == 2333


def test_reject_path():
    acts = [a for a, _, _ in scenario(False)["steps"]]
    assert acts[:6] == ["silent", "silent", "silent", "propose", "rejected", "silent"]


def test_messy_receipt_escalates_to_high_tier():
    bot.reset()
    c.post("/api/run/e1")
    t = c.post("/api/run/e8").json()["trace"]
    tiers = [r["tier"] for r in t["route"]]
    assert tiers[:2] == ["low", "high"] and "승격" in t["route"][1]["why"]
    names = {i["name"] for i in c.get("/api/state").json()["fridge"]}
    assert {"요거트", "바나나"} <= names and not any("봉투" in n for n in names)


def test_share_message_routes_to_high_tier():
    bot.reset()
    for e in ["e1", "e8"]:
        c.post(f"/api/run/{e}")
    t = c.post("/api/run/e3").json()["trace"]
    assert t["route"][-1]["tier"] == "high" and "메시지" in t["route"][-1]["why"]


def test_questions_answer_only_from_ledger():
    s = scenario(True)
    by = {q: a for q, a in zip(ASKS, s["asks"])}
    assert by["오늘 날씨 어때?"][0] == "hold"
    assert "남아 있지 않아요" in by["우유 언제까지야?"][1]
    assert by["두부 얼마나 남았어?"][0] == "answer"


def test_far_trip_goes_to_briefing_and_is_delivered_next_morning():
    bot.reset()
    c.post("/api/run/e1")
    t = c.post("/api/events", json={"type": "calendar", "at": "2026-12-07T21:00", "event": {
        "title": "가족 여행", "kind": "away", "start": "2026-12-11T09:00", "end": "2026-12-15T20:00"}}).json()["trace"]
    assert t["action"] == "propose"
    n = c.get("/api/state").json()["notices"][-1]
    assert n["level"] == "briefing" and not n.get("delivered")
    c.post("/api/run/e4")
    st = c.get("/api/state").json()
    assert st["notices"][-2]["delivered"] is True and st["notices"][-1]["text"].startswith("아침 브리핑")


PREFS = {"pref:share": {"share": False}, "pref:breakfast": {"breakfast": False}, "pref:min": {"min_alert_g": 3000}}


def pref_run(prefs: dict) -> dict:
    bot.reset()
    c.put("/api/profile", json=prefs)
    out = [[r["trace"]["action"], r["trace"]["reason"], r["trace"].get("route") or []] for r in (c.post(f"/api/run/{e}").json() for e in ["e1", "e2", "e8", "e3"])]
    st = c.get("/api/state").json()
    p = st["pending"]
    return {"steps": out, "pending": p and {"meals": p["meals"], "share": p["share"], "left_g": p["left_g"], "waste_g": p["waste_g"]},
            "notices": [n["text"] for n in st["notices"]]}


@pytest.mark.parametrize("mode", list(PREFS))
def test_personalization_changes_behaviour_and_matches_browser(mode):
    base = pref_run({})
    got = pref_run(PREFS[mode])
    assert got != base  # 선호 하나만 바꿔도 행동이 달라진다
    if shutil.which("node"):
        js = json.loads(subprocess.check_output(["node", str(Path(__file__).parent / "engine_run.js"), mode]))
        assert js == got


def test_chat_updates_write_back_to_ledger():
    s = scenario(True)
    acts = [a for a, _, _ in s["upd"]]
    assert acts[-1] == "hold" and any("버린 것으로" in (x or "") for _, _, x in s["upd"])
    assert s["discarded"] and s["discarded"][0]["name"] == "딸기"


@pytest.mark.parametrize("approve", [True, False])
def test_browser_engine_matches_python(approve):
    if not shutil.which("node"):
        pytest.skip("node 없음")
    js = json.loads(subprocess.check_output(["node", str(Path(__file__).parent / "engine_run.js"), "approve" if approve else "reject"]))
    py = scenario(approve)
    py["saved"]["co2"] = round(py["saved"]["co2"], 3)
    assert js == py


def test_invented_expiry_is_dropped():
    body = "- 국산 두부 1모 (소비기한 2026.12.12)"
    kept, log = core.verify_items({"items": [{"name": "국산 두부", "qty": "1모", "expiry": "2026-12-19", "quote": body}]}, body)
    assert kept == [] and log[0]["verified"] is False


def test_tentative_event_holds_without_llm():
    bot.reset()
    c.post("/api/run/e1")
    t = c.post("/api/events", json={"type": "calendar", "at": "2026-12-07T20:00", "event": {
        "title": "여행 (미정)", "kind": "away", "status": "tentative", "start": "2026-12-08T06:00", "end": "2026-12-12T22:00"}}).json()["trace"]
    assert t["action"] == "hold" and all(s["stage"] != "LLM 판단" for s in t["stages"])


def test_whatif_does_not_change_ledger():
    bot.reset()
    c.post("/api/run/e1")
    before = c.get("/api/state").json()
    r = c.post("/api/whatif", json={"start": "2026-12-08T17:00", "nights": 3}).json()
    after = c.get("/api/state").json()
    assert r["grams"] > 0 and r["curve"][0] <= r["curve"][3] <= r["curve"][6]
    assert before["calendar"] == after["calendar"] and before["fridge"] == after["fridge"]


def test_preview_brings_waste_to_zero():
    bot.reset()
    for e in ["e1", "e3"]:
        c.post(f"/api/run/{e}")
    st = c.get("/api/state").json()
    assert st["risk"]["grams"] > 0 and st["preview"]["risk"]["grams"] == 0


def test_optimal_assignment_matches_independent_oracle():
    from app import oracle
    for e in [["e1", "e8", "e3"], ["e1", "e8", "e6"], ["e1", "e7"]]:
        bot.reset()
        for k in e:
            c.post(f"/api/run/{k}")
        now = core.dt(bot.state["clock"])
        assert core.risk(bot.state, now)["grams"] == oracle.optimal_waste(bot.state, now)["grams"]


def test_messy_receipts_match_browser_engine():
    """HTML 메일과 긴 상품명과 x 개수 표기를 파이썬과 브라우저 엔진이 똑같이 읽는지."""
    if not shutil.which("node"):
        pytest.skip("node 없음")
    rs = json.loads((Path(__file__).parent.parent / "eval/receipts.json").read_text(encoding="utf-8"))
    bot.reset()
    res = []
    for i, r in enumerate(rs):
        t = c.post("/api/events", json={"type": "mail", "at": f"2026-12-07T{8 + i:02d}:00", "sender": "bench@example.org",
                                        "subject": "[마켓] 주문 영수증", "body": r["body"]}).json()["trace"]
        res.append([r["id"], t["action"], [[x["tier"], x["result"]] for x in t.get("route") or []]])
    st = c.get("/api/state").json()
    py = {"res": res, "fridge": [[i["name"], i["grams"], i["portions"], i["expiry"]] for i in st["fridge"]]}
    js = json.loads(subprocess.check_output(["node", str(Path(__file__).parent / "engine_run.js"), "receipts"]))
    assert js == py
    assert ["시금치", 400] in [x[:2] for x in py["fridge"]]


def extras_py() -> dict:
    bot.reset()
    out, res = [], []
    T = lambda r: [r["action"], r["reason"], r.get("route") or []]
    for e in ["e1", "e2", "e8", "e3"]:
        out.append(T(c.post(f"/api/run/{e}").json()["trace"]))
    pid = c.get("/api/state").json()["pending"]["id"]
    d = c.post(f"/api/decide/{pid}", json={"approve": True, "parts": ["freeze", "meals"]}).json()
    res.append([d["trace"]["title"], d["trace"]["reason"], d["state"]["saved"], len(d["state"]["outbox"])])
    u = c.post("/api/undo").json()
    res.append([u["trace"]["action"], bool(u["state"]["pending"]) and u["state"]["pending"]["id"] == pid, u["state"]["saved"]])
    c.post(f"/api/decide/{pid}", json={"approve": True, "parts": ["freeze", "meals"]})
    body = "영수증\n- 두부 1모\n- 콩나물 300g\n결제 완료"
    for k in (1, 2):
        res.append([c.post("/api/events", json={"type": "mail", "at": f"2026-12-07T22:0{k}", "sender": "x", "subject": "마트 영수증", "body": body}).json()["trace"]["reason"]])
    c.put("/api/profile", json={"auto_eat": False})
    for e in ["e4", "e5", "e6"]:
        out.append(T(c.post(f"/api/run/{e}").json()["trace"]))
    p2 = c.get("/api/state").json()["pending"]
    r = c.post(f"/api/decide/{p2['id']}", json={"approve": False, "reason": "no_share"}).json()
    res.append([r["trace"]["reason"], r["state"]["profile"]["share"]])
    for e in ["e7", "e9"]:
        out.append(T(c.post(f"/api/run/{e}").json()["trace"]))
    st = c.get("/api/state").json()
    res.append([n["text"] for n in st["notices"] if "드셨는지" in n["text"]])
    bot.state["profile"].update({"share": True, "auto_eat": True})
    return {"steps": out, "res": res, "fridge": [[i["name"], i["left"], i["status"]] for i in st["fridge"]]}


def test_partial_approval_undo_reason_dedupe_adherence():
    py = extras_py()
    title, reason, saved, outbox = py["res"][0]
    assert title == "계획 일부 승인" and outbox == 0 and "초안 0건" in reason and "남은 위험" in reason
    assert 0 < saved["g"] < 2333
    assert py["res"][1][0] == "undo" and py["res"][1][1] is True and py["res"][1][2]["g"] == 0
    assert "중복" in py["res"][3][0]
    assert py["res"][4][1] is False and "나눔을 끄고" in py["res"][4][0]
    assert py["res"][5] and "먹었어" in py["res"][5][0]
    if shutil.which("node"):
        js = json.loads(subprocess.check_output(["node", str(Path(__file__).parent / "engine_run.js"), "extras"]))
        assert js == py


def test_unknown_item_is_excluded_and_flagged():
    from app.pipeline import Namkim
    b = Namkim()
    b.reset()
    b.state["seq"] += 1
    b.state["fridge"].append(core.make_item(b.state["seq"], "수제 리코타", "200g", None, core.d("2026-12-07"), "- 수제 리코타 200g"))
    it = b.state["fridge"][-1]
    assert it["unsure"] and it["expiry_from"].startswith("모르는 재료")
    assert all(w["name"] != "수제 리코타" for w in core.risk(b.state, core.dt("2026-12-20T00:00"))["waste"])


def test_dish_names_separate_main_and_side():
    assert core.demo_dish(["대파", "양파", "요거트"]) == "대파 양파 볶음 · 곁들임 요거트"
    assert core.demo_dish(["닭가슴살", "시금치", "딸기"]) == "시금치 넣은 닭가슴살 볶음 · 곁들임 딸기"


def learn_py() -> dict:
    bot.reset()
    res = []
    A = lambda q: (lambda t: res.append([q, t["action"], t["reason"], t["answer"] and t["answer"]["text"]]))(c.post("/api/ask", json={"q": q}).json()["trace"])
    M = lambda at, body: (lambda t: res.append([t["action"], t["reason"]]))(c.post("/api/events", json={"type": "mail", "at": at, "sender": "x", "subject": "마트 영수증", "body": body}).json()["trace"])
    c.put("/api/profile", json={"auto_eat": False})
    c.post("/api/run/e1")
    A("딸기 버렸어")
    M("2026-12-07T19:30", "영수증\n- 딸기 500g\n결제 완료")
    A("딸기 상했어")
    M("2026-12-07T19:40", "영수증 번호 R-2\n- 딸기 500g (소비기한 2026.12.11)\n결제 완료")
    A("시금치 얼렸어")
    A("우유 반 남았어")
    A("두부 얼마나 남았어?")
    c.post("/api/run/e3")
    p = c.get("/api/state").json()["pending"]
    if p:
        c.post(f"/api/decide/{p['id']}", json={"approve": True})
    c.post("/api/run/e4")
    c.post("/api/run/e5")
    A("어제 거 다 먹었어")
    st = c.get("/api/state").json()
    bot.state["profile"]["auto_eat"] = True
    return {"res": res, "notices": [n["text"] for n in st["notices"]], "history": st["history"],
            "fridge": [[i["name"], i["left"], i["status"], i["expiry_from"], i.get("freeze_until")] for i in st["fridge"]]}


def test_history_freezer_and_richer_updates_match_browser():
    py = learn_py()
    assert py["history"]["dropped"]["딸기"] == 2
    assert any("두 번 넘게 버린 재료" in n for n in py["notices"])
    assert any(r[0] == "시금치 얼렸어" and "까지 드시면" in (r[3] or "") for r in py["res"])
    assert any(r[0] == "우유 반 남았어" and "남은 양을" in (r[3] or "") for r in py["res"])
    assert next(r for r in py["res"] if r[0] == "두부 얼마나 남았어?")[1] == "answer"
    assert any(r[0] == "어제 거 다 먹었어" and "드신 것으로" in (r[3] or "") for r in py["res"])
    if shutil.which("node"):
        js = json.loads(subprocess.check_output(["node", str(Path(__file__).parent / "engine_run.js"), "learn"]))
        assert js == py


def test_freezer_reminder_one_week_before():
    bot.reset()
    c.post("/api/run/e1")
    c.post("/api/ask", json={"q": "시금치 얼렸어"})
    it = next(i for i in bot.state["fridge"] if i["name"] == "시금치")
    it["freeze_until"] = "2026-12-12"
    c.post("/api/run/e4")
    assert any("냉동한 시금치는 12월 12일까지" in n["text"] for n in bot.state["notices"])


def test_dates_view_matches_browser_and_cites_sources():
    names = ["두부", "요거트", "식빵", "딸기", "우유", "양파", "라면"]
    py = c.post("/api/dates", json={"names": names}).json()
    assert py["summary"] == {"n": 3, "use_by": 18.3, "consume": 28.7, "gain_days": 10.3}
    assert py["unknown"] == ["라면"]
    assert all(r["source"]["url"].startswith("https://") for r in py["rows"] if r["source"])
    if shutil.which("node"):
        js = json.loads(subprocess.check_output(["node", "-e", f"""
const fs=require('fs');global.window={{}};eval(fs.readFileSync('app/static/engine.js','utf8'));const D='app/data/';
window.ENGINE.init({{catalog:JSON.parse(fs.readFileSync(D+'catalog.json')),events:JSON.parse(fs.readFileSync(D+'events.json')),profile:JSON.parse(fs.readFileSync(D+'profile.json'))}});
console.log(JSON.stringify(window.ENGINE.call('/api/dates',{{names:{json.dumps(names, ensure_ascii=False)}}})))"""], cwd=Path(__file__).parent.parent))
        assert js == py


def test_photo_needs_real_model_and_uses_vision_result(monkeypatch):
    assert c.post("/api/photo", json={"image": "data:image/jpeg;base64,AAAA"}).status_code == 409
    from app import agent as A
    from app.pipeline import Namkim
    monkeypatch.setattr(Namkim, "mode", property(lambda self: "agent"))
    monkeypatch.setattr(A, "recognize_photo", lambda b64, mime: [{"name": "두부", "confidence": 0.9}, {"name": "수제 피클", "confidence": 0.8}])
    r = c.post("/api/photo", json={"image": "data:image/jpeg;base64,AAAA"}).json()
    assert [x["name"] for x in r["rows"]] == ["두부"] and r["unknown"] == ["수제 피클"]


def test_lab_compare_matches_browser_engine():
    """온도 실험실 비교(EDF 대 최소비용 유량)가 두 엔진에서 같고 최적 배정이 그리디보다 나쁘지 않다."""
    if not shutil.which("node"):
        pytest.skip("node 없음")
    bot.reset()
    for e in ("e1", "e2"):
        c.post(f"/api/run/{e}")
    st = c.get("/api/state").json()
    f = [i for i in st["fridge"] if i["left"] > 0 and i["status"] == "fresh"]
    res = []
    for ov in ({}, {f[0]["id"]: "2026-12-08"}, {i["id"]: "2026-12-09" for i in f}):
        r = c.post("/api/lab", json={"expiry": ov}).json()
        assert r["opt"]["grams"] <= r["edf"]["grams"]
        res.append([r["edf"]["grams"], r["opt"]["grams"], [w["name"] for w in r["edf"]["waste"]], [w["name"] for w in r["opt"]["waste"]],
                    [[a["at"], a["ids"]] for a in r["opt"]["assign"]], len(r["slots"])])
    js = json.loads(subprocess.check_output(["node", str(Path(__file__).parent / "engine_run.js"), "lab"]))
    assert js == res
    assert c.post("/api/lab", json={"expiry": {"없는id": "2026-12-08"}}).status_code == 422
