"""4단계 LLM 판단. Deep Agents가 맡는 일은 두 가지다.

1. 장보기 메일을 읽고 품목과 소비기한을 근거 문구와 함께 뽑는다.
2. 서버가 계산한 식단 뼈대에 요리 이름을 붙이고 나눔 메시지 초안을 쓴다.

에이전트는 읽기 도구만 가진다. 냉동 표시와 일정 등록과 메시지 보내기는
서버가 사람의 승인을 받은 뒤에만 실행한다. 에이전트가 낸 답은 서버가 다시 검증한다.
"""
from __future__ import annotations

import json
import os
import re
import time

from langchain_core.tools import tool

PARSE_PROMPT = """너는 '남김없이' 냉장고 비서의 메일 판독 담당이다.
read_event로 장보기 메일 원문을 읽고 read_fridge로 지금 냉장고를 확인하라.
그 뒤 아래 JSON 하나만 출력하라. 설명 문장은 쓰지 않는다.
{"order_no": "주문번호 또는 null",
 "items": [{"name": "품목 이름", "qty": "수량과 단위 예 300g, 1모", "expiry": "YYYY-MM-DD 또는 null", "quote": "그 품목이 적힌 줄을 원문 그대로"}]}
규칙: 상품명 앞뒤의 [국산] 같은 꼬리표와 유기농 같은 수식어는 name에서 빼도 된다. "200g x 2봉"처럼 개수가 곱해지면 qty에 "200g x 2"로 적는다. quote는 원문 한 줄을 글자 그대로 복사한다. 소비기한이 그 줄에 없으면 expiry는 null이다. 원문에 없는 품목은 만들지 않는다."""

PLAN_PROMPT = """너는 '남김없이' 냉장고 비서의 식단 담당 책임자다.
서버가 계산한 식단 뼈대가 /plan/skeleton.json 파일에 있고 read_plan 도구로도 읽을 수 있다. 뼈대에는 끼니 시각과
그 끼니에 먹어야 할 재료와 냉동할 재료와 나눔할 재료가 있다. 사용자가 자주 버린 재료와 선호는 /plan/history.json에 있다.
일하는 순서
1. write_todos로 할 일을 적는다: 뼈대 읽기 · 끼니 이름 맡기기 · 나눔 메시지 맡기기 · 답 저장.
2. 끼니 이름은 menu-namer 하위 에이전트에게 task로 맡긴다. 뼈대의 meals를 그대로 넘긴다.
3. 나눔 재료가 있을 때만 message-writer 하위 에이전트에게 메시지를 맡긴다.
4. 두 결과를 모아 /plan/answer.json에 write_file로 저장하고 같은 JSON을 마지막에 그대로 출력한다.
하위 에이전트가 없거나 실패하면 네가 직접 짓는다.
출력 JSON
{"meals": [{"at": "뼈대의 시각 그대로", "dish": "재료로 만들 수 있는 집밥 이름", "uses": ["뼈대에 있는 그 끼니 재료만"]}],
 "message": "나눔 상대에게 보낼 짧고 다정한 한국어 메시지. 나눔 재료 이름과 양을 모두 넣는다"}
규칙: uses에는 그 끼니 뼈대에 있는 재료 이름만 쓴다. 냉장고에 없는 재료를 더하지 않는다. 나눔 재료가 없으면 message는 빈 문자열이다."""


MENU_PROMPT = """너는 집밥 이름을 짓는 하위 에이전트다. 끼니마다 받은 재료만으로 실제로 만들어 먹을 만한 요리 이름을 짓는다.
국 · 찌개 · 볶음 같은 주된 요리와 과일 · 유제품 곁들임은 ' · 곁들임 '으로 나눈다. 대파와 요거트처럼 한 그릇에 넣기 어색한 재료를 섞지 않는다.
받지 않은 재료를 더하지 않는다. JSON 배열 [{"at": "받은 시각", "dish": "요리 이름", "uses": ["받은 재료"]}] 하나만 답한다."""

MESSAGE_PROMPT = """너는 나눔 메시지 초안을 쓰는 하위 에이전트다. 받는 사람과 재료 이름과 g 양과 집을 비우는 날을 받아
두세 문장의 다정한 한국어 메시지를 쓴다. 재료 이름과 양을 모두 넣고 언제 가져가면 되는지 묻는다. 메시지 글만 답한다."""


def extract_json(text: str):
    """모델 답에서 JSON을 꺼낸다. 코드 울타리와 앞뒤 설명을 견디고 마지막으로 완결된 객체를 고른다."""
    text = re.sub(r"```(?:json)?", "", text or "")
    found, depth, start, in_str, esc = [], 0, None, False, False
    for i, ch in enumerate(text):
        if in_str:
            esc = (ch == "\\") and not esc
            if ch == '"' and not esc:
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                found.append(text[start:i + 1])
    for cand in reversed(found):
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    raise ValueError("에이전트 답에서 JSON을 찾지 못함")


def model_name() -> str | None:
    """에이전트 모드를 켜는 기본 모델. 저가와 상위 모델이 따로 없으면 이 모델을 둘 다에 쓴다."""
    return os.environ.get("NAMKIM_MODEL") or os.environ.get("NAMKIM_MODEL_LOW") or os.environ.get("NAMKIM_MODEL_HIGH") or None


def model_for(tier: str):
    """라우터가 고른 등급의 모델. low는 저렴하고 빠른 모델, high는 검토와 승격용 상위 모델."""
    env = {"low": "NAMKIM_MODEL_LOW", "high": "NAMKIM_MODEL_HIGH"}[tier]
    return os.environ.get(env) or model_name()


def tier_label(tier: str) -> str:
    m = model_for(tier)
    return f"{'저가' if tier == 'low' else '상위'} 모델 {m if isinstance(m, str) else type(m).__name__}"


def _text(msg) -> str:
    t = msg.content
    if isinstance(t, list):
        t = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in t)
    return t or ""


def _run(prompt: str, tools: list, ask: str, tag: str, tier: str = "low", calls: list | None = None,
         subagents: list | None = None, files: dict | None = None) -> dict:
    from deepagents import create_deep_agent
    from deepagents.backends.utils import create_file_data

    agent = create_deep_agent(model=model_for(tier), tools=tools, system_prompt=prompt, name=f"namkim-{tag}-{tier}",
                              subagents=subagents or None)
    state = {"messages": [{"role": "user", "content": ask}]}
    if files:
        state["files"] = {k: create_file_data(v) for k, v in files.items()}
    t0 = time.perf_counter()
    cfg = {"tags": ["namkim", tag, tier], "recursion_limit": 60}
    res = agent.invoke(state, config=cfg)
    out = None
    saved = (res.get("files") or {}).get("/plan/answer.json")
    for src in ([saved.get("content") if isinstance(saved, dict) else None] if saved else []) + [_text(res["messages"][-1])]:
        if isinstance(src, list):
            src = "\n".join(src)
        try:
            out = extract_json(src)
            break
        except ValueError:
            continue
    if out is None:  # 한 번만 다시 묻는다
        res = agent.invoke({**res, "messages": res["messages"] + [{"role": "user", "content": "설명 없이 약속한 JSON 하나만 다시 출력하라."}]}, config=cfg)
        out = extract_json(_text(res["messages"][-1]))
    if calls is not None:  # 라우터가 실제로 아낀 비용과 시간을 재려고 호출마다 시간과 토큰을 남긴다
        use = [getattr(m, "usage_metadata", None) or {} for m in res["messages"]]
        names = [getattr(m, "name", "") for m in res["messages"] if type(m).__name__ == "ToolMessage"]
        calls.append({"tool": "llm", "arg": f"{tag} · {tier}", "chars": 0, "ms": round((time.perf_counter() - t0) * 1000),
                      "tokens_in": sum(u.get("input_tokens", 0) for u in use), "tokens_out": sum(u.get("output_tokens", 0) for u in use),
                      "todos": len(res.get("todos") or []), "subagent_calls": names.count("task"), "files": sorted((res.get("files") or {}).keys())})
    return out


def _logger(calls: list[dict]):
    def log(name: str, arg: str, out: str) -> str:
        calls.append({"tool": name, "arg": arg[:60], "chars": len(out), "at": time.strftime("%H:%M:%S")})
        return out
    return log


def parse_order(event: dict, fridge: list[dict], calls: list[dict], tier: str = "low") -> dict:
    log = _logger(calls)

    @tool
    def read_event(event_id: str) -> str:
        """장보기 메일의 보낸 사람과 제목과 원문 전체를 읽는다."""
        return log("read_event", event_id, f"보낸 사람: {event['sender']}\n제목: {event['subject']}\n받은 시각: {event['at']}\n\n{event['body']}")

    @tool
    def read_fridge() -> str:
        """지금 냉장고 장부의 품목과 남은 끼니 수와 소비기한을 읽는다."""
        rows = [{k: i[k] for k in ("name", "left", "expiry", "status")} for i in fridge]
        return log("read_fridge", "", json.dumps(rows, ensure_ascii=False))

    return _run(PARSE_PROMPT, [read_event, read_fridge], f"메일 {event['id']}의 품목을 JSON으로 뽑아라.", "parse", tier, calls)


def name_plan(skeleton: dict, fridge: list[dict], calls: list[dict], tier: str = "low", history: dict | None = None) -> dict:
    """책임자 에이전트가 할 일을 적고 끼니 이름은 저가 하위 에이전트에게, 나눔 메시지는 상위 하위 에이전트에게 맡긴다."""
    log = _logger(calls)

    @tool
    def read_plan() -> str:
        """서버가 계산한 식단 뼈대와 냉동 재료와 나눔 재료와 나눔 상대를 읽는다."""
        return log("read_plan", "", json.dumps(skeleton, ensure_ascii=False))

    @tool
    def read_fridge() -> str:
        """지금 냉장고 장부를 읽는다."""
        rows = [{k: i[k] for k in ("name", "left", "expiry", "status")} for i in fridge]
        return log("read_fridge", "", json.dumps(rows, ensure_ascii=False))

    subs = [{"name": "menu-namer", "description": "끼니 시각과 재료 목록을 받아 끼니마다 집밥 이름을 지어 JSON 배열로 돌려준다.",
             "system_prompt": MENU_PROMPT, "tools": [], "model": model_for("low")}]
    if skeleton.get("share"):
        subs.append({"name": "message-writer", "description": "나눔 상대와 재료와 양과 날짜를 받아 다정한 나눔 메시지 초안 한 편을 쓴다.",
                     "system_prompt": MESSAGE_PROMPT, "tools": [], "model": model_for("high")})
    files = {"/plan/skeleton.json": json.dumps(skeleton, ensure_ascii=False, indent=1),
             "/plan/history.json": json.dumps(history or {}, ensure_ascii=False, indent=1)}
    return _run(PLAN_PROMPT, [read_plan, read_fridge], "식단 뼈대에 요리 이름과 나눔 메시지를 붙여 JSON으로 답하라.", "plan", tier, calls,
                subagents=subs, files=files)


ASK_PROMPT = """너는 '남김없이' 냉장고 비서의 질문 담당이다.
read_fridge로 냉장고 장부를, read_risk로 지금 일정 기준 예상 폐기와 끼니 배정을 읽어라.
장부에 있는 사실만으로 짧게 답하고 아래 JSON 하나만 출력하라.
{"text": "한두 문장 답", "cites": [{"item": "재료 이름", "id": "장부 id", "quote": "그 재료의 장부 근거 문구 그대로"}]}
규칙: 장부에 없는 재료나 날짜를 말하지 않는다. 장부로 답할 수 없으면 text에 답할 근거가 없다고 쓰고 cites는 빈 배열로 둔다."""


def answer(question: str, fridge: list[dict], risk: dict, calls: list[dict], tier: str = "low") -> dict:
    log = _logger(calls)

    @tool
    def read_fridge() -> str:
        """냉장고 장부 전체를 읽는다. id와 이름과 남은 끼니와 소비기한과 상태와 근거 문구가 있다."""
        rows = [{k: i[k] for k in ("id", "name", "left", "portions", "expiry", "expiry_from", "status", "quote")} for i in fridge if i["left"] > 0]
        return log("read_fridge", "", json.dumps(rows, ensure_ascii=False))

    @tool
    def read_risk() -> str:
        """지금 일정 기준 예상 폐기 재료와 끼니 배정을 읽는다."""
        return log("read_risk", "", json.dumps({"waste": risk["waste"], "grams": risk["grams"], "co2": risk["co2"],
                                                 "assign": [{"at": a["at"], "label": a["label"], "ids": a["ids"]} for a in risk["assign"][:12]]}, ensure_ascii=False))

    return _run(ASK_PROMPT, [read_fridge, read_risk], f"질문: {question}", "ask", tier, calls)


PHOTO_PROMPT = """냉장고 안을 찍은 사진이다. 보이는 음식을 한국어 이름으로 모두 적는다. 포장지에 날짜가 읽히면 그대로 적는다.
확실하지 않은 것은 confidence를 낮게 적고 보이지 않는 것은 지어내지 않는다.
JSON 하나만 출력하라: {"foods": [{"name": "두부", "count": 1, "date_text": "2026.12.20까지 또는 빈칸", "confidence": 0.0~1.0}]}"""


def recognize_photo(b64: str, mime: str) -> list[dict]:
    """상위 모델의 이미지 입력으로 사진 속 음식을 고른다. 확신이 낮은 것은 뺀다."""
    from langchain_core.messages import HumanMessage

    msg = HumanMessage(content=[{"type": "text", "text": PHOTO_PROMPT}, {"type": "image", "base64": b64, "mime_type": mime}])
    res = model_for("high").invoke([msg])
    out = extract_json(_text(res))
    return [f for f in out.get("foods", []) if isinstance(f, dict) and f.get("name") and float(f.get("confidence", 0)) >= 0.5]
