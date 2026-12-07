"""수집 -> 장부 -> 사전 차단 -> LLM 판단 -> 근거 확인 -> 알림. 그리고 사람의 승인 뒤 실행."""
from __future__ import annotations

import copy
import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from . import core
from . import agent as A

ROOT = Path(__file__).parent
OUT = Path(os.environ.get("NAMKIM_OUT", ROOT.parent / "out"))
ACT = {"silent": "침묵", "hold": "보류", "propose": "승인 요청", "remind": "알림", "withdraw": "계획 철회", "answer": "답변", "undo": "실행 취소"}


def load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


class Namkim:
    def __init__(self) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        self.base = load(Path(os.environ.get("NAMKIM_EVENTS") or core.DATA / "events.json"), [])
        self.state = load(OUT / "state.json", None) or self.empty()

    @staticmethod
    def empty() -> dict:
        prof = load(Path(os.environ.get("NAMKIM_PROFILE") or core.DATA / "profile.json"), {})
        fridge = [core.make_item(n + 1, f["name"], f["qty"], None, core.d(f["bought"]), "처음 냉장고에 있던 재료")
                  for n, f in enumerate(prof.get("fridge", []))]
        return {"profile": prof, "fridge": fridge, "calendar": list(prof.get("calendar", [])), "orders": [],
                "declined": [], "pending": None, "meals": [], "outbox": [], "notices": [], "traces": [],
                "processed": [], "custom": [], "asked": 0, "seq": len(fridge), "clock": prof.get("start_clock", "2026-12-07T18:00"), "saved": {"g": 0, "co2": 0.0},
                "bodies": [], "undo": None, "unconfirmed": [], "to_confirm": [], "history": {"dropped": {}}}

    # ---------- 공통 ----------
    @property
    def events(self) -> list[dict]:
        return self.base + self.state["custom"]

    @property
    def mode(self) -> str:
        return "demo" if os.environ.get("NAMKIM_MODE") == "demo" or not A.model_name() else "agent"

    def save(self) -> None:
        (OUT / "state.json").write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")

    def reset(self) -> None:
        self.state = self.empty()
        for f in ("state.json", "trace.jsonl", "meals.ics", "outbox.jsonl"):
            (OUT / f).unlink(missing_ok=True)

    def view(self) -> dict:
        now = core.dt(self.state["clock"])
        r = core.risk(self.state, now)
        return {**copy.deepcopy(self.state), "mode": self.mode, "model": A.model_name(), "events": self.events,
                "risk": {"grams": r["grams"], "co2": r["co2"], "waste": r["waste"], "assign": r["assign"], "slots": r["slots"]},
                "preview": preview(self.state)}

    def note(self, level: str, text: str, eid: str) -> None:
        self.state["notices"].append({"level": level, "text": text, "event_id": eid, "at": self.state["clock"]})

    def stage(self, tr: dict, name: str, result: str, detail: str) -> None:
        tr["stages"].append({"stage": name, "result": result, "detail": detail})

    def finish(self, tr: dict, action: str, reason: str) -> dict:
        tr["action"], tr["reason"] = action, reason
        self.stage(tr, "알림", ACT.get(action, action), reason)
        if tr["event_id"] not in self.state["processed"]:
            self.state["processed"].append(tr["event_id"])
        self.state["traces"].append(tr)
        with (OUT / "trace.jsonl").open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(tr, ensure_ascii=False) + "\n")
        self.save()
        return tr

    # ---------- 계획대로 먹은 끼니 반영 ----------
    def eat_past_meals(self, now: datetime) -> list[str]:
        done = []
        by = {i["name"]: i for i in self.state["fridge"] if i["status"] == "fresh"}
        for m in self.state["meals"]:
            if not m["done"] and core.dt(m["at"]) <= now:
                if self.state["profile"].get("auto_eat", True):
                    for u in m["uses"]:
                        if u in by and by[u]["left"] > 0:
                            by[u]["left"] -= 1
                else:  # 먹었다는 기록이 올 때까지 장부를 줄이지 않고 아침에 묻는다
                    self.state.setdefault("unconfirmed", []).append(f"{m['at'][5:16].replace('T', ' ')} {m['dish']}")
                    self.state.setdefault("to_confirm", []).append(m["uses"])
                m["done"] = True
                done.append(f"{m['at'][5:16].replace('T', ' ')} {m['dish']}")
        return done

    # ---------- 이벤트 한 건 ----------
    def run(self, eid: str) -> dict:
        ev = next(e for e in self.events if e["id"] == eid)
        if ev["type"] == "mail":
            ev = {**ev, "body": core.clean_body(ev["body"])}
        now = core.dt(ev["at"])
        if now > core.dt(self.state["clock"]):
            self.state["clock"] = ev["at"]
        tr = {"id": uuid.uuid4().hex[:8], "event_id": eid, "type": ev["type"], "title": self.title(ev), "at": ev["at"],
              "mode": self.mode, "stages": [], "tool_calls": [], "evidence": [], "route": [], "action": "", "reason": ""}
        self.stage(tr, "수집", {"mail": "메일", "calendar": "캘린더", "consume": "먹은 기록", "clock": "예약 시각"}[ev["type"]],
                   f"{ev['at'].replace('T', ' ')} · {ev.get('sender') or ev.get('note', '')}")
        self.state["undo"] = None  # 실행 취소는 다음 사건 전까지만
        eaten = self.eat_past_meals(now)
        try:
            return getattr(self, "on_" + ev["type"])(ev, now, tr, eaten)
        except Exception as e:  # 판단이 실패하면 아무것도 바꾸지 않고 보류한다
            self.stage(tr, "LLM 판단", "실패", str(e)[:200])
            return self.finish(tr, "hold", "판단 실패로 보류. 원문을 직접 확인해 주세요")

    @staticmethod
    def title(ev: dict) -> str:
        if ev["type"] == "mail":
            return ev["subject"]
        if ev["type"] == "calendar":
            e = ev["event"]
            return f"일정 {'추가' if ev['op'] == 'add' else '삭제'}: {e['title']}"
        if ev["type"] == "consume":
            return ev.get("text") or f"{ev['item']} 먹음"
        return ev.get("label", "예약 시각")

    def judge_name(self, task: str, tier: str) -> str:
        if self.mode == "agent":
            return f"Deep Agents · {A.tier_label(tier)}"
        return {"parse": "데모 {t} 판독기", "plan": "데모 {t} 식단 이름", "ask": "데모 {t} 답변"}[task].format(t="저가" if tier == "low" else "상위") + " (LLM 없음)"

    def read_order(self, ev: dict, tr: dict, tier: str) -> dict:
        if self.mode == "agent":
            return A.parse_order(ev, self.state["fridge"], tr["tool_calls"], tier)
        return core.demo_parse_low(ev["body"]) if tier == "low" else core.demo_parse_high(ev["body"])

    def on_mail(self, ev: dict, now: datetime, tr: dict, eaten: list[str]) -> dict:
        no = core.order_no(ev["body"])
        seen = no in self.state["orders"] if no else False
        self.stage(tr, "장부", "주문 기록 있음" if seen else "새 주문", f"주문번호 {no or '없음'}")
        if not core.is_grocery(ev["subject"], ev["body"]):
            self.stage(tr, "사전 차단", "차단", "장보기 품목 줄이 없는 메일")
            return self.finish(tr, "silent", "장보기 메일이 아니라 냉장고와 관계없음")
        if seen:
            self.stage(tr, "사전 차단", "차단", "이미 장부에 넣은 주문의 재발송")
            return self.finish(tr, "silent", "같은 주문번호의 재발송 메일")
        body_sig = core.body_sig(ev["body"])
        if not no and body_sig in self.state.setdefault("bodies", []):
            self.stage(tr, "사전 차단", "차단", "주문번호는 없지만 품목 줄이 이미 받은 메일과 같음")
            return self.finish(tr, "silent", "주문번호 없는 같은 영수증의 중복 메일")
        self.stage(tr, "사전 차단", "통과", "품목 줄이 있는 새 장보기 메일")
        nc = len(core.candidates(ev["body"]))
        tier = "high" if len(ev["body"]) > 1500 or nc > 12 else "low"
        why = f"본문이 길거나 품목이 {nc}개로 많아 처음부터 상위 모델" if tier == "high" else f"식품 줄 {nc}개의 평범한 장보기 메일이라 저가 모델"
        claims = self.read_order(ev, tr, tier)
        kept, log = core.verify_items(claims, ev["body"], now.date())
        tr["route"].append({"task": "품목 판독", "tier": tier, "why": why, "result": f"품목 {len(kept)}개 확인"})
        tr["evidence"] += [{**x, "field": f"품목 · {'저가' if tier == 'low' else '상위'}"} for x in log]
        esc = core.needs_escalation(kept, log, ev["body"]) if tier == "low" else None
        judge = self.judge_name("parse", tier)
        if esc:
            claims2 = self.read_order(ev, tr, "high")
            kept2, log2 = core.verify_items(claims2, ev["body"], now.date())
            tr["route"].append({"task": "품목 판독", "tier": "high", "why": "승격: " + esc, "result": f"품목 {len(kept2)}개 확인"})
            tr["evidence"] += [{**x, "field": "품목 · 상위"} for x in log2]
            seen_q = {k["quote"] for k in kept2}
            kept = kept2 + [k for k in kept if k["quote"] not in seen_q]
            log = log + log2
            judge = f"{self.judge_name('parse', 'low')} → 승격 → {self.judge_name('parse', 'high')}"
        self.stage(tr, "LLM 판단", f"품목 {len(kept)}개" + (" · 승격" if esc else ""), judge)
        bought = now.date()
        for it in kept:
            self.state["seq"] += 1
            self.state["fridge"].append(core.make_item(self.state["seq"], it["name"], it.get("qty", ""),
                                                       core.parse_date(it.get("expiry"), bought), bought, it["quote"]))
        if no:
            self.state["orders"].append(no)
        self.state.setdefault("bodies", []).append(body_sig)
        self.state["bodies"] = self.state["bodies"][-50:]
        unsure = [i["label"] for i in self.state["fridge"][-len(kept):] if i.get("unsure")] if kept else []
        dropped = self.state.get("history", {}).get("dropped", {})
        again = sorted({i["name"] for i in self.state["fridge"][-len(kept):] if dropped.get(i["name"], 0) >= 2}) if kept else []
        if again:
            self.note("briefing", f"{', '.join(again)}은 전에 두 번 넘게 버린 재료예요. 이번엔 먼저 먹도록 배정했고 다음엔 조금 적게 사는 걸 권해요.", ev["id"])
        if unsure:
            self.note("briefing", f"{', '.join(unsure)}은 처음 보는 재료라 소비기한을 몰라 계산에서 뺐어요. 언제까지인지 알려 주세요.", ev["id"])
        bad = sum(1 for x in log if not x["verified"])
        self.stage(tr, "근거 확인", f"확인 {len(kept)} / 폐기 {bad}", "품목 줄과 소비기한 숫자를 원문 글자와 대조" + (" · 승격 전 결과도 함께 대조" if esc else ""))
        if not kept:
            self.note("briefing", f"{ev['subject']}: 품목을 원문에서 확인하지 못해 장부에 넣지 않음", ev["id"])
            return self.finish(tr, "hold", "확인된 품목이 없어 장부에 넣지 않고 보류")
        return self.decide_risk(ev, now, tr, f"장부에 {len(kept)}개 추가")

    def on_calendar(self, ev: dict, now: datetime, tr: dict, eaten: list[str]) -> dict:
        e = ev["event"]
        cal = self.state["calendar"]
        if ev["op"] == "add":
            cal[:] = [c for c in cal if c["id"] != e["id"]] + [e]
        else:
            cal[:] = [c for c in cal if c["id"] != e["id"]]
        self.stage(tr, "장부", "일정 반영", f"{e['title']} {e['start'][5:16].replace('T', ' ')} ~ {e['end'][5:16].replace('T', ' ')}")
        if e.get("status") == "tentative" and ev["op"] == "add":
            now_r = core.risk(self.state, now)
            what_if = core.risk(self.state, now, include_tentative=True)
            extra = what_if["grams"] - now_r["grams"]
            if extra > 0:
                self.stage(tr, "사전 차단", "차단", f"미정 일정이라 확정 전까지 LLM을 부르지 않음 (확정되면 {extra}g 추가 위험)")
                base = {w["name"]: w["grams"] for w in now_r["waste"]}
                names = ", ".join(w["name"] for w in what_if["waste"] if w["grams"] > base.get(w["name"], 0))
                self.note("briefing", f"'{e['title']}'이 확정되면 {names} {extra}g이 버려질 수 있어요. 확정되면 다시 계획할게요.", ev["id"])
                return self.finish(tr, "hold", f"미정 일정. 확정되면 {extra}g 위험이라 계획을 미룸")
            self.stage(tr, "사전 차단", "차단", "미정 일정이 확정돼도 버려질 음식이 없음")
            return self.finish(tr, "silent", "미정 일정이 냉장고에 영향 없음")
        return self.decide_risk(ev, now, tr, "일정 변경 반영")

    def on_consume(self, ev: dict, now: datetime, tr: dict, eaten: list[str]) -> dict:
        it = next((i for i in self.state["fridge"] if i["name"] == ev["item"] and i["status"] == "fresh" and i["left"] > 0), None)
        if not it:
            self.stage(tr, "장부", "품목 없음", ev["item"])
            self.stage(tr, "사전 차단", "차단", "냉장고 장부에 없는 품목의 먹은 기록")
            return self.finish(tr, "hold", f"장부에 남은 {ev['item']}이 없어 기록을 반영하지 않음")
        amt = it["left"] if ev.get("amount") in (None, "all") else min(it["left"], int(ev["amount"]))
        it["left"] -= amt
        self.stage(tr, "장부", "먹은 양 반영", f"{it['name']} {amt}끼 분량 · 남은 {it['left']}끼")
        return self.decide_risk(ev, now, tr, "먹은 기록 반영")

    def on_clock(self, ev: dict, now: datetime, tr: dict, eaten: list[str]) -> dict:
        today = [m for m in self.state["meals"] if m["at"][:10] == ev["at"][:10] and not m["done"]]
        frz = [f for f in (self.state.get("todo") or []) if not f.get("done")]
        soon = [i for i in self.state["fridge"] if i["status"] == "frozen" and i.get("freeze_until") and not i.get("reminded")
                and (core.d(i["freeze_until"]) - now.date()).days <= 7]
        for i in soon:  # 냉동실에서 잊히지 않게 냉동 보관 기한 일주일 전에 한 번 알린다
            i["reminded"] = True
            self.note("briefing", f"냉동한 {core.jo(i['name'], '은', '는')} {int(i['freeze_until'][5:7])}월 {int(i['freeze_until'][8:10])}일까지 드시는 게 좋아요.", ev["id"])
        briefs = [n for n in self.state["notices"] if n["level"] == "briefing" and not n.get("delivered")]
        unc = self.state.get("unconfirmed") or []
        if unc:
            self.note("briefing", f"계획한 끼니 {len(unc)}번을 드셨는지 기록이 없어요: {', '.join(unc)}. 먹었으면 '먹었어'라고 알려 주세요. 그 전까지는 남아 있는 것으로 계산해요.", ev["id"])
            self.state["unconfirmed"] = []
            briefs = [n for n in self.state["notices"] if n["level"] == "briefing" and not n.get("delivered")]
        self.stage(tr, "장부", f"오늘 계획 {len(today)}끼 · 묶을 브리핑 {len(briefs)}건", ", ".join(eaten) or "지난 계획 끼니 없음")
        if today or frz or briefs:
            self.stage(tr, "사전 차단", "통과", "승인된 계획이나 미뤄 둔 브리핑이 있음")
            self.stage(tr, "LLM 판단", "건너뜀", "이미 검증된 계획과 브리핑을 그대로 묶으므로 LLM이 필요 없음")
            self.stage(tr, "근거 확인", "계획 대조", "승인된 계획과 저장된 브리핑의 항목만 알림")
            lines = [f"{m['at'][11:16]} {m['label']} {m['dish']}" for m in today] + [f"냉동: {f['name']} ({f['note']})" for f in frz] + [n["text"] for n in briefs]
            self.note("now", "아침 브리핑 · " + " / ".join(lines), ev["id"])
            for f in frz:
                f["done"] = True
            for n in briefs:
                n["delivered"] = True
            parts = ([f"오늘 계획 {len(today) + len(frz)}건"] if today or frz else []) + ([f"미뤄 둔 브리핑 {len(briefs)}건"] if briefs else [])
            return self.finish(tr, "remind", " · ".join(parts) + "을 아침에 한 번에 알림")
        return self.decide_risk(ev, now, tr, "예약 시각 점검")

    # ---------- 위험 판단과 계획 ----------
    def decide_risk(self, ev: dict, now: datetime, tr: dict, what: str) -> dict:
        r = core.risk(self.state, now)
        tr["risk"] = {"grams": r["grams"], "co2": r["co2"], "waste": r["waste"]}
        p = self.state["pending"]
        lim = int(self.state["profile"].get("min_alert_g", 0) or 0)
        if r["grams"] == 0 or r["grams"] < lim:
            small = r["grams"] > 0
            stages_left = [s["stage"] for s in tr["stages"]]
            if "사전 차단" not in stages_left:
                self.stage(tr, "사전 차단", "차단", f"예상 폐기 {r['grams']}g이 알림 기준 {lim}g보다 작아 LLM을 부르지 않음" if small else "예상 폐기 0g이라 LLM을 부르지 않음")
            if p:
                self.state["pending"] = None
                self.note("briefing", "버려질 음식이 사라져 승인 대기 계획을 거뒀어요." if not small else f"남은 위험 {r['grams']}g이 알림 기준보다 작아 승인 대기 계획을 거뒀어요.", ev["id"])
                return self.finish(tr, "withdraw", f"{what}. 예상 폐기 {r['grams']}g이 되어 승인 대기 계획을 철회")
            if small:
                return self.finish(tr, "silent", f"{what}. 예상 폐기 {r['grams']}g이 사용자의 알림 기준 {lim}g보다 작음")
            return self.finish(tr, "silent", f"{what}. 집에서 먹을 끼니 안에 모두 먹을 수 있어 예상 폐기 0g")
        sig = "|".join(sorted(f"{w['name']}:{w['units']}" for w in r["waste"]))
        if p and p["sig"] == sig:
            return self.finish(tr, "silent", f"{what}. 같은 위험이 이미 승인 대기 중")
        if sig in self.state["declined"] or any(sig_le(sig, s) for s in self.state["declined"]):
            return self.finish(tr, "silent", f"{what}. 사용자가 거절한 위험과 같거나 작음")
        if "사전 차단" not in [s["stage"] for s in tr["stages"]]:
            self.stage(tr, "사전 차단", "통과", f"예상 폐기 {r['grams']}g · {r['co2']:g}kgCO2e")
        return self.plan(ev, now, tr, sig)

    def plan(self, ev: dict, now: datetime, tr: dict, sig: str) -> dict:
        rm = core.remedy(self.state, now)
        prof = self.state["profile"]
        leave = next((s["at"] for s in rm["before"]["slots"] if s["blocked"]), None)
        leave_txt = f"{int(leave[5:7])}월 {int(leave[8:10])}일" if leave else "곧"
        skel = {"meals": rm["meals"], "freeze": rm["freeze"], "share": [{"name": s["name"], "grams": s["grams"]} for s in rm["share"]],
                "share_to": prof["share_to"], "leave": leave_txt}
        tier = "high" if skel["share"] or rm["saved_g"] >= 1000 else "low"
        why = ("다른 사람에게 보낼 메시지가 있어 상위 모델" if skel["share"] else
               "예상 폐기 1kg 이상이라 상위 모델" if tier == "high" else "작은 계획이라 저가 모델")

        def name(t: str) -> dict:
            if self.mode == "agent":
                try:
                    return A.name_plan(skel, self.state["fridge"], tr["tool_calls"], t, {"dropped": self.state.get("history", {}).get("dropped", {}),
                                                                                    "breakfast": prof.get("breakfast", True)})
                except Exception as err:  # 모델이 실패하면 규칙으로 지은 이름으로 돌아가고 기록에 남긴다
                    tr["tool_calls"].append({"tool": "llm_error", "arg": str(err)[:80], "chars": 0})
            return {"meals": [{"at": m["at"], "dish": core.demo_dish(m["uses"]), "uses": m["uses"]} for m in rm["meals"]],
                    "message": core.demo_message(prof["share_to"], skel["share"], leave_txt) if skel["share"] else ""}

        out = name(tier)
        meals, log = verify_plan(rm["meals"], out, skel["share"])
        tr["route"].append({"task": "식단과 메시지", "tier": tier, "why": why, "result": f"끼니 {len(meals)}개"})
        judge = self.judge_name("plan", tier)
        if tier == "low" and any(not x["verified"] for x in log):
            out = name("high")
            meals, log2 = verify_plan(rm["meals"], out, skel["share"])
            tr["route"].append({"task": "식단과 메시지", "tier": "high", "why": "승격: 요리 재료가 뼈대와 맞지 않음", "result": f"끼니 {len(meals)}개"})
            log = log + log2
            judge += " → 승격 → " + self.judge_name("plan", "high")
        self.stage(tr, "LLM 판단", f"끼니 {len(rm['meals'])} · 냉동 {len(rm['freeze'])} · 나눔 {len(rm['share'])}", judge)
        msg = out.get("message") or ""
        if skel["share"] and not all(s["name"] in msg for s in skel["share"]):
            log.append({"field": "메시지", "quote": msg[:60], "verified": False})
            msg = core.demo_message(prof["share_to"], skel["share"], leave_txt)
        elif msg:
            log.append({"field": "메시지", "quote": msg[:60], "verified": True})
        tr["evidence"] += log
        bad = sum(1 for x in log if not x["verified"])
        self.stage(tr, "근거 확인", f"확인 {len(log) - bad} / 고침 {bad}", "끼니 재료가 뼈대와 냉장고에 있는지 대조")
        self.state["pending"] = {"id": uuid.uuid4().hex[:8], "sig": sig, "event_id": ev["id"], "made": ev["at"],
                                 "meals": meals, "freeze": rm["freeze"], "share": rm["share"], "share_to": prof["share_to"],
                                 "message": msg if skel["share"] else "", "waste_g": rm["saved_g"], "co2": rm["saved_co2"],
                                 "waste": rm["before"]["waste"], "left_g": rm.get("left_g", 0)}
        names = ", ".join(f"{w['name']} {w['grams']}g" for w in rm["before"]["waste"])
        hours = (core.dt(leave) - now).total_seconds() / 3600 if leave else None
        level = "now" if hours is not None and hours <= 72 else "briefing"
        kind = next((e["kind"] for e in self.state["calendar"] if leave and e["title"] == next(s["blocked"] for s in rm["before"]["slots"] if s["at"] == leave)), "away")
        when = f"{'출발' if kind == 'away' else '약속'}까지 {int(hours)}시간. " if level == "now" else ""
        rest = f" 나눔을 꺼 두셔서 {rm['left_g']}g은 남아요." if rm.get("left_g") else ""
        by_id = {i["id"]: i for i in self.state["fridge"]}
        if any(by_id[w["id"]]["expiry_from"].startswith("추정") for w in rm["before"]["waste"] if w["id"] in by_id):
            rest += " 기한 일부는 영수증에 없어 추정했어요."
        self.note(level, f"{when}이대로면 {names}이 버려져요 ({rm['before']['co2']:g}kgCO2e). 식단과 냉동{'과 나눔' if rm['share'] else ''} 계획을 승인해 주세요.{rest}", ev["id"])
        return self.finish(tr, "propose", f"예상 폐기 {rm['before']['grams']}g을 {rm.get('left_g', 0)}g으로 줄이는 계획 승인 요청")

    # ---------- 사용자 질문 ----------
    def ask(self, q: str) -> dict:
        q = (q or "").strip()[:200]
        now = core.dt(self.state["clock"])
        self.state["asked"] = self.state.get("asked", 0) + 1
        tr = {"id": uuid.uuid4().hex[:8], "event_id": f"q{self.state['asked']}", "type": "ask", "title": f"질문: {q}",
              "at": self.state["clock"], "mode": self.mode, "stages": [], "tool_calls": [], "evidence": [], "route": [],
              "action": "", "reason": "", "answer": None}
        self.stage(tr, "수집", "질문", q)
        live = [i for i in self.state["fridge"] if i["left"] > 0]
        self.stage(tr, "장부", f"재료 {len(live)}개 읽음", "냉장고 장부와 지금 일정 기준 끼니 배정")
        upd = core.parse_update(q, self.state)
        if upd:
            return self.apply_update(tr, upd, now)
        rule = core.answer_rule(self.state, now, q)
        if rule["intent"] == "none":
            self.stage(tr, "사전 차단", "차단", "장부의 재료나 기한이나 폐기와 관련된 말이 없어 LLM을 부르지 않음")
            tr["answer"] = rule
            return self.finish_ask(tr, "hold", "장부에 근거가 없어 답하지 않음")
        self.stage(tr, "사전 차단", "통과", "장부로 답할 수 있는 질문")
        tier, ans = "low", rule
        tr["route"].append({"task": "질문 답변", "tier": "low", "why": "장부 조회 질문이라 저가 모델", "result": ""})
        if self.mode == "agent":
            r = core.risk(self.state, now)
            ans = A.answer(q, self.state["fridge"], r, tr["tool_calls"], "low")
            log = core.verify_answer(self.state, ans)
            if any(not x["verified"] for x in log):
                tr["evidence"] += [{**x, "field": x["field"] + " · 저가"} for x in log]
                tier = "high"
                tr["route"].append({"task": "질문 답변", "tier": "high", "why": "승격: 답변이 장부와 맞지 않음", "result": ""})
                ans = A.answer(q, self.state["fridge"], r, tr["tool_calls"], "high")
                if any(not x["verified"] for x in core.verify_answer(self.state, ans)):
                    ans = rule
                    tr["route"].append({"task": "질문 답변", "tier": "rule", "why": "상위 모델도 장부와 맞지 않아 규칙 답변으로 대체", "result": ""})
        self.stage(tr, "LLM 판단", "답변 작성", self.judge_name("ask", tier) if tier != "rule" else "규칙 답변")
        log = core.verify_answer(self.state, ans)
        tr["evidence"] += log
        bad = sum(1 for x in log if not x["verified"])
        self.stage(tr, "근거 확인", f"인용 {len(log) - bad} / 어긋남 {bad}", "인용한 재료와 근거 문구가 장부에 그대로 있는지 대조")
        tr["answer"] = {"text": ans.get("text", ""), "cites": ans.get("cites") or []}
        return self.finish_ask(tr, "answer", tr["answer"]["text"][:120])

    def apply_update(self, tr: dict, upd: dict, now: datetime) -> dict:
        """사용자가 말로 알려 준 먹음 · 버림 · 냉동을 장부에 반영하고 위험을 다시 판단한다."""
        op_name = {"eat": "먹음", "drop": "버림", "freeze": "냉동", "left": "남은 양", "confirm": "먹음 확인"}[upd["op"]]
        self.stage(tr, "사전 차단", "통과", f"장부를 바꾸는 말 · {upd['name']} {op_name}")
        self.stage(tr, "LLM 판단", "건너뜀", "짧은 기록 문장이라 규칙으로 읽고 LLM을 부르지 않음")
        if upd["op"] == "confirm":
            by = {i["name"]: i for i in self.state["fridge"] if i["status"] == "fresh"}
            used = []
            for uses in self.state.get("to_confirm", []):
                for u in uses:
                    if u in by and by[u]["left"] > 0:
                        by[u]["left"] -= 1
                        used.append(u)
            n = len(self.state.get("to_confirm", []))
            self.state["to_confirm"] = []
            tr["evidence"].append({"field": "장부", "quote": f"계획한 끼니 {n}번 · {', '.join(used)}", "verified": True})
            self.stage(tr, "근거 확인", "장부 반영", f"계획한 끼니 {n}번을 먹은 것으로")
            tr["answer"] = {"text": f"계획한 끼니 {n}번을 드신 것으로 기록했어요. {', '.join(used)} 한 끼 분량씩 줄였어요.", "cites": []}
            return self.decide_risk({"id": tr["event_id"], "at": self.state["clock"]}, now, tr, f"계획한 끼니 {n}번 먹음 확인")
        it = next((i for i in self.state["fridge"] if i["id"] == upd["id"]), None)
        if not it:
            tr["evidence"].append({"field": "장부", "quote": upd["name"], "verified": False})
            self.stage(tr, "근거 확인", "장부에 없음", f"남아 있는 {upd['name']}이 장부에 없음")
            tr["answer"] = {"text": f"장부에 남아 있는 {upd['name']}이 없어서 반영하지 않았어요.", "cites": []}
            return self.finish_ask(tr, "hold", f"장부에 남은 {upd['name']}이 없어 반영하지 않음")
        tr["evidence"].append({"field": "장부", "quote": f"{it['name']} · {it['quote']}", "verified": True})
        n = upd["amount"]
        if upd["op"] == "freeze":
            freeze_item(it, self.state["clock"])
            txt = f"{core.jo(it['name'], '을', '를')} 냉동 칸으로 옮겼어요. {int(it['freeze_until'][5:7])}월 {int(it['freeze_until'][8:10])}일까지 드시면 돼요."
        elif upd["op"] == "left":
            it["left"] = n
            txt = f"{it['name']} 남은 양을 {n}끼 분량으로 고쳤어요."
        else:
            g = round(it["grams"] * n / it["portions"])
            it["left"] -= n
            if upd["op"] == "drop":
                self.state.setdefault("discarded", []).append({"name": it["name"], "grams": g, "at": self.state["clock"]})
                dr = self.state.setdefault("history", {}).setdefault("dropped", {})
                dr[it["name"]] = dr.get(it["name"], 0) + 1
            txt = f"{core.jo(it['name'], '을', '를')} {n}끼 분량({g}g) {'먹은 것으로' if upd['op'] == 'eat' else '버린 것으로'} 기록했어요. 남은 양 {it['left']}끼."
        self.stage(tr, "근거 확인", "장부 반영", f"{it['name']} {op_name} {n if n else ''}")
        tr["answer"] = {"text": txt, "cites": [{"item": it["name"], "id": it["id"], "quote": it["quote"]}]}
        return self.decide_risk({"id": tr["event_id"], "at": self.state["clock"]}, now, tr, f"말로 알려 준 {it['name']} {op_name} 반영")

    def finish_ask(self, tr: dict, action: str, reason: str) -> dict:
        tr["action"], tr["reason"] = action, reason
        self.stage(tr, "알림", ACT[action], reason)
        self.state["traces"].append(tr)
        with (OUT / "trace.jsonl").open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(tr, ensure_ascii=False) + "\n")
        self.save()
        return tr

    # ---------- 승인 뒤에만 실행 ----------
    PARTS = ("meals", "freeze", "share")
    REASONS = {"no_share": "나눔은 싫음", "will_eat": "이미 먹을 계획이 있음", "not_needed": "필요 없음"}

    def decide(self, pid: str, approve: bool, parts: list[str] | None = None, reason: str | None = None) -> dict:
        p = self.state["pending"]
        if not p or p["id"] != pid:
            raise KeyError(pid)
        parts = [x for x in (parts or self.PARTS) if x in self.PARTS]
        if approve and not parts:
            approve = False
        self.state["pending"] = None
        now = core.dt(self.state["clock"])
        some = approve and len(parts) < len(self.PARTS)
        tr = {"id": uuid.uuid4().hex[:8], "event_id": p["event_id"], "type": "decision", "at": self.state["clock"],
              "title": "계획 " + (("일부 승인" if some else "승인") if approve else "거절"), "mode": "human", "stages": [], "tool_calls": [], "evidence": [], "route": [],
              "action": "", "reason": ""}
        label = {"meals": "식단", "freeze": "냉동", "share": "나눔"}
        self.stage(tr, "사람의 승인", ("일부 승인" if some else "승인") if approve else "거절",
                   f"계획 {p['id']} · " + (" · ".join(label[x] for x in parts) if approve else self.REASONS.get(reason or "", "이유 없음")))
        if approve:
            q = {**p, "meals": p["meals"] if "meals" in parts else [], "freeze": p["freeze"] if "freeze" in parts else [],
                 "share": p["share"] if "share" in parts else [], "message": p["message"] if "share" in parts else ""}
            snap = copy.deepcopy({k: self.state.get(k) for k in ("fridge", "meals", "todo", "outbox", "saved")})
            before = core.risk(self.state, now)
            apply_plan(self.state, q)
            after = core.risk(self.state, now)
            g, co2 = max(0, before["grams"] - after["grams"]), round(max(0.0, before["co2"] - after["co2"]), 3)
            if q["message"]:
                self.state["outbox"].append({"to": q["share_to"], "text": q["message"], "at": self.state["clock"], "status": "초안 · 사용자가 보냄"})
                with (OUT / "outbox.jsonl").open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps(self.state["outbox"][-1], ensure_ascii=False) + "\n")
            self.write_ics()
            self.state["saved"]["g"] += g
            self.state["saved"]["co2"] = round(self.state["saved"]["co2"] + co2, 3)
            self.state["undo"] = {"plan": p, "snap": snap, "g": g, "co2": co2}
            tr["tool_calls"] = [{"tool": "mark_frozen", "arg": ", ".join(f["name"] for f in q["freeze"]), "chars": 0},
                                {"tool": "add_meal_events", "arg": f"{len(q['meals'])}끼", "chars": 0}]
            if q["message"]:
                tr["tool_calls"].append({"tool": "draft_message", "arg": q["share_to"], "chars": len(q["message"])})
            left = f" 남은 위험 {after['grams']}g." if after["grams"] else ""
            tr["action"], tr["reason"] = "execute", (f"승인받아 냉동 할 일 {len(q['freeze'])}건과 식단 {len(q['meals'])}끼를 일정에 넣고 "
                                                     f"나눔 메시지 초안 {1 if q['message'] else 0}건을 준비.{left}")
        else:
            self.state["declined"].append(p["sig"])
            extra = ""
            if reason == "no_share" and self.state["profile"].get("share", True):
                self.state["profile"]["share"] = False  # 거절 이유를 다음 판단에 반영한다
                extra = " 나눔을 끄고 다음부터 나눔 없는 계획만 냅니다."
            tr["action"], tr["reason"] = "rejected", f"사용자가 거절해 아무것도 바꾸지 않음. 같은 위험은 다시 묻지 않음.{extra}"
        self.stage(tr, "알림", ("실행" if approve else "거절"), tr["reason"])
        return self._log(tr)

    def undo(self) -> dict:
        u = self.state.get("undo")
        if not u:
            raise KeyError("undo")
        self.state.update(copy.deepcopy(u["snap"]))
        self.state["pending"] = u["plan"]  # 다시 고를 수 있게 계획을 되돌린다
        self.state["undo"] = None
        self.write_ics()
        tr = {"id": uuid.uuid4().hex[:8], "event_id": u["plan"]["event_id"], "type": "decision", "at": self.state["clock"],
              "title": "실행 취소", "mode": "human", "stages": [], "tool_calls": [], "evidence": [], "route": [], "action": "undo",
              "reason": f"승인을 취소해 장부와 식단 일정을 되돌리고 계획을 다시 승인 대기로 둠 · 줄인 양 {u['g']}g도 되돌림"}
        self.stage(tr, "사람의 승인", "취소", "다음 사건 전까지만 되돌릴 수 있음")
        self.stage(tr, "알림", "되돌림", tr["reason"])
        return self._log(tr)

    def _log(self, tr: dict) -> dict:
        self.state["traces"].append(tr)
        with (OUT / "trace.jsonl").open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(tr, ensure_ascii=False) + "\n")
        self.save()
        return tr

    def write_ics(self) -> None:
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//namkim//KO"]
        for n, m in enumerate(self.state["meals"]):
            s = m["at"].replace("-", "").replace(":", "") + "00"
            lines += ["BEGIN:VEVENT", f"UID:namkim-{n}@local", f"SUMMARY:{m['label']} {m['dish']}", f"DTSTART:{s}",
                      f"DESCRIPTION:재료 {', '.join(m['uses'])}", "END:VEVENT"]
        lines.append("END:VCALENDAR")
        (OUT / "meals.ics").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")

    # ---------- 직접 입력 ----------
    def add_custom(self, ev: dict) -> dict:
        n = len(self.state["custom"]) + 1
        ev = {**ev, "id": f"u{n}", "source": "user", "note": "직접 입력"}
        if ev["type"] == "calendar":
            ev["event"]["id"] = ev["event"].get("id") or f"cu{n}"
        self.state["custom"].append(ev)
        self.save()
        return ev


def sig_le(a: str, b: str) -> bool:
    """위험 a가 이미 거절한 위험 b에 포함되면 True."""
    pa = dict(x.split(":") for x in a.split("|") if x)
    pb = dict(x.split(":") for x in b.split("|") if x)
    return all(k in pb and int(v) <= int(pb[k]) for k, v in pa.items())


def verify_plan(skeleton: list[dict], out: dict, share: list[dict]) -> tuple[list[dict], list[dict]]:
    """LLM이 붙인 요리의 재료가 그 끼니 뼈대 안에 있는지 확인한다. 아니면 규칙 이름으로 바꾼다."""
    given = {m["at"]: m for m in (out.get("meals") or []) if isinstance(m, dict)}
    meals, log = [], []
    for s in skeleton:
        g = given.get(s["at"])
        ok = bool(g) and bool(g.get("uses")) and set(g["uses"]) <= set(s["uses"]) and bool(g.get("dish"))
        dish = g["dish"] if ok else core.demo_dish(s["uses"])
        log.append({"field": "끼니", "quote": f"{s['at'][5:16].replace('T', ' ')} {g.get('dish') if g else '없음'}", "verified": ok})
        meals.append({"at": s["at"], "label": s["label"], "dish": dish, "uses": s["uses"]})
    return meals, log


def freeze_item(it: dict, clock: str) -> None:
    """냉동 칸으로 옮기고 냉동 보관 기한을 적는다. 기한 일주일 전에 아침 브리핑으로 알린다."""
    it["status"] = "frozen"
    it["frozen_at"] = clock[:10]
    it["freeze_until"] = (core.d(clock[:10]) + timedelta(days=core.CATALOG.get("freeze_days", 30))).isoformat()


def apply_plan(st: dict, p: dict) -> None:
    """승인된 계획을 장부에 반영한다. 미리보기도 같은 함수를 쓴다."""
    by = {i["name"]: i for i in st["fridge"] if i["status"] == "fresh"}
    for f in p["freeze"]:
        if f["name"] in by:
            freeze_item(by[f["name"]], st["clock"])
    st["todo"] = [{"name": f["name"], "note": f["note"], "done": False} for f in p["freeze"]]
    for s_ in p["share"]:
        if s_["name"] in by:
            by[s_["name"]]["left"] = max(0, by[s_["name"]]["left"] - s_["units"])
    for m in p["meals"]:
        st["meals"].append({**m, "done": False})


WHATIF_NIGHTS = 6


def whatif(st: dict, start: str, nights: int) -> dict:
    """가정한 외박을 넣었을 때의 예상 폐기. 장부는 바꾸지 않는다. nights 0은 12시간 외출."""
    now = core.dt(st["clock"])
    a = core.dt(start)
    b = a + (timedelta(hours=12) if nights == 0 else timedelta(days=nights))
    sim = {**st, "calendar": st["calendar"] + [{"id": "whatif", "title": "가정", "kind": "away", "status": "confirmed",
                                                 "start": a.isoformat(timespec="minutes"), "end": b.isoformat(timespec="minutes")}]}
    base = core.risk(st, now)
    r = core.risk(sim, now)
    curve = []
    for n in range(WHATIF_NIGHTS + 1):
        e = a + (timedelta(hours=12) if n == 0 else timedelta(days=n))
        sc = {**st, "calendar": st["calendar"] + [{"id": "whatif", "title": "가정", "kind": "away", "status": "confirmed",
                                                    "start": a.isoformat(timespec="minutes"), "end": e.isoformat(timespec="minutes")}]}
        curve.append(core.risk(sc, now)["grams"])
    return {"start": a.isoformat(timespec="minutes"), "end": b.isoformat(timespec="minutes"), "grams": r["grams"], "co2": r["co2"],
            "extra": r["grams"] - base["grams"], "waste": r["waste"], "curve": curve}


def preview(st: dict) -> dict | None:
    """승인 대기 계획을 적용했다고 가정한 냉장고와 위험. 장부는 바꾸지 않는다."""
    p = st.get("pending")
    if not p:
        return None
    sim = copy.deepcopy(st)
    apply_plan(sim, p)
    r = core.risk(sim, core.dt(st["clock"]))
    return {"fridge": sim["fridge"], "risk": {"grams": r["grams"], "co2": r["co2"], "waste": r["waste"], "assign": r["assign"]}}
