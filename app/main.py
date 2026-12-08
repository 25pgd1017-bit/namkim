"""웹 서버: 화면 하나와 API."""
from __future__ import annotations

import json
import re

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent as A
from . import core
from .pipeline import OUT, WHATIF_NIGHTS, Namkim, whatif

app = FastAPI(title="남김없이")
bot = Namkim()
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Decision(BaseModel):
    approve: bool
    parts: list[Literal["meals", "freeze", "share"]] | None = None
    reason: Literal["no_share", "will_eat", "not_needed"] | None = None


class CalEvent(BaseModel):
    id: str | None = None
    title: str = Field(min_length=1)
    kind: Literal["away", "meal_out"]
    status: Literal["confirmed", "tentative"] = "confirmed"
    start: str
    end: str


class NewEvent(BaseModel):
    type: Literal["mail", "calendar", "consume"]
    at: str
    sender: str = ""
    subject: str = ""
    body: str = ""
    op: Literal["add", "remove"] = "add"
    event: CalEvent | None = None
    item: str = ""
    amount: int | Literal["all"] = "all"
    text: str = ""


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/catalog")
def catalog() -> list:
    from .core import catalog_rows
    return catalog_rows()


@app.get("/api/state")
def state() -> dict:
    return bot.view()


@app.post("/api/run/{event_id}")
def run(event_id: str) -> dict:
    if not any(e["id"] == event_id for e in bot.events):
        raise HTTPException(404, "없는 이벤트")
    return {"trace": bot.run(event_id), "state": bot.view()}


@app.post("/api/events")
def add(ev: NewEvent) -> dict:
    data = ev.model_dump(exclude_none=True)
    if ev.type == "mail" and not (ev.subject.strip() and ev.body.strip()):
        raise HTTPException(422, "제목과 본문을 모두 적어 주세요")
    if ev.type == "calendar" and (not ev.event or ev.event.end <= ev.event.start):
        raise HTTPException(422, "일정의 끝이 시작보다 뒤여야 해요")
    if ev.type == "consume" and not ev.item.strip():
        raise HTTPException(422, "먹은 재료를 골라 주세요")
    if ev.type == "consume":
        data["text"] = ev.text or f"{ev.item} {'다' if ev.amount == 'all' else str(ev.amount) + '끼 분량'} 먹음"
    e = bot.add_custom(data)
    return {"trace": bot.run(e["id"]), "state": bot.view()}


class Lab(BaseModel):
    expiry: dict[str, str] = Field(default_factory=dict, max_length=200)


@app.post("/api/lab")
def lab(l: Lab) -> dict:
    """온도 실험실: 예측한 기한으로 두 배정 방식을 비교한다. 장부는 바꾸지 않는다."""
    ids = {i["id"] for i in bot.state["fridge"]}
    for k, v in l.expiry.items():
        if k not in ids or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise HTTPException(422, "재료 id나 날짜 형식이 맞지 않습니다")
    return core.compare(bot.state, core.dt(bot.state["clock"]), l.expiry)


class WhatIf(BaseModel):
    start: str
    nights: int = Field(ge=0, le=WHATIF_NIGHTS)


@app.post("/api/whatif")
def what_if(w: WhatIf) -> dict:
    return whatif(bot.state, w.start, w.nights)


class Prefs(BaseModel):
    breakfast: bool | None = None
    share: bool | None = None
    min_alert_g: int | None = Field(default=None, ge=0, le=5000)
    per_meal: int | None = Field(default=None, ge=1, le=5)
    auto_eat: bool | None = None


@app.api_route("/api/profile", methods=["PUT", "POST"])
def prefs(p: Prefs) -> dict:
    bot.state["profile"].update({k: v for k, v in p.model_dump().items() if v is not None})
    bot.save()
    return bot.view()


class Ask(BaseModel):
    q: str = Field(min_length=1, max_length=200)


@app.get("/api/eval")
def eval_report() -> dict:
    from .evaldata import load_all
    return load_all()


@app.post("/api/ask")
def ask(a: Ask) -> dict:
    return {"trace": bot.ask(a.q), "state": bot.view()}


@app.post("/api/decide/{plan_id}")
def decide(plan_id: str, d: Decision) -> dict:
    try:
        return {"trace": bot.decide(plan_id, d.approve, d.parts, d.reason), "state": bot.view()}
    except KeyError:
        raise HTTPException(404, "없는 승인 요청")


class Names(BaseModel):
    names: list[str] = Field(default_factory=list, max_length=60)


@app.post("/api/dates")
def dates(n: Names) -> dict:
    return core.dates_view(n.names)


class Photo(BaseModel):
    image: str = Field(max_length=12_000_000)  # data URL


@app.post("/api/photo")
def photo(p: Photo) -> dict:
    """냉장고 사진 속 음식을 실제 모델로 알아본다. 모델이 없으면 직접 고르게 안내한다."""
    if bot.mode != "agent":
        raise HTTPException(409, "사진 인식은 실제 모델 모드에서만 됩니다. 사진 속 음식을 직접 골라 주세요")
    m = re.match(r"data:(image/[a-z+.-]+);base64,(.+)", p.image, re.S)
    if not m:
        raise HTTPException(422, "이미지 형식을 읽지 못했습니다")
    found = A.recognize_photo(m.group(2), m.group(1))
    view = core.dates_view([f["name"] for f in found])
    return {**view, "seen": found}


@app.post("/api/undo")
def undo() -> dict:
    try:
        return {"trace": bot.undo(), "state": bot.view()}
    except KeyError:
        raise HTTPException(409, "되돌릴 실행이 없거나 이미 다음 사건이 지났어요")


@app.post("/api/reset")
def reset() -> dict:
    bot.reset()
    return bot.view()


@app.get("/api/trace.jsonl", response_class=PlainTextResponse)
def trace() -> str:
    f = OUT / "trace.jsonl"
    return f.read_text(encoding="utf-8") if f.exists() else ""
