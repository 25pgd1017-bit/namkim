"""실제 메일과 캘린더를 남김없이 사건 파일로 바꾼다.

장보기 메일이 아닌 메일은 본문을 저장하지 않고 버린다. 일정은 외박과 외식만 남긴다.

  python scripts/ingest.py --eml 받은메일폴더 --ics 내캘린더.ics -o field/events.json
  python scripts/ingest.py --imap imap.gmail.com --user me@gmail.com --days 14 --ics 내캘린더.ics -o field/events.json
    (IMAP 비밀번호는 NAMKIM_IMAP_PASSWORD 환경변수로 넣는다. Gmail은 앱 비밀번호를 쓴다.)

만든 파일로 돌리기:
  NAMKIM_EVENTS=field/events.json NAMKIM_PROFILE=field/profile.json python scripts/replay.py
"""
from __future__ import annotations

import argparse
import email
import imaplib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import core  # noqa: E402

KST = 9  # 메일 시각은 한국 시각으로 맞춘다
MEAL_WORDS = ("저녁", "점심", "식사", "회식", "외식", "생일", "약속", "모임", "밥", "술", "파티", "뒤풀이")


# ---------- 메일 ----------
def _text(part) -> str:
    try:
        return part.get_content()
    except Exception:
        return (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")


def body_of(msg: email.message.EmailMessage) -> str:
    """글 부분과 HTML 부분 가운데 식품 줄이 더 많이 읽히는 쪽을 쓴다. 글 부분이 빈 껍데기인 쇼핑몰 메일이 많다."""
    texts = [core.clean_body(_text(p)) for p in (msg.get_body(preferencelist=(k,)) for k in ("plain", "html")) if p is not None]
    return max(texts, key=lambda t: (len(core.candidates(t)), len(t)), default="")


def local_time(msg: email.message.EmailMessage) -> str:
    try:
        t = parsedate_to_datetime(msg["Date"])
        if t.tzinfo:
            t = (t - t.utcoffset()).replace(tzinfo=None) + timedelta(hours=KST)
        return t.strftime("%Y-%m-%dT%H:%M")
    except Exception:
        return datetime.now().strftime("%Y-%m-%dT%H:%M")


def mail_event(raw: bytes) -> dict | None:
    msg = email.message_from_bytes(raw, policy=policy.default)
    subject, body = str(msg["Subject"] or ""), body_of(msg)
    if not core.is_grocery(subject, body):
        return None  # 장보기 메일이 아니면 본문을 남기지 않는다
    return {"type": "mail", "at": local_time(msg), "sender": str(msg["From"] or ""), "subject": subject,
            "body": body, "source": "real", "note": "실제 메일"}


def from_eml(folder: Path) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.eml")):
        ev = mail_event(f.read_bytes())
        if ev:
            out.append(ev)
    return out


def from_imap(host: str, user: str, days: int, box: str = "INBOX") -> list[dict]:
    pw = os.environ.get("NAMKIM_IMAP_PASSWORD")
    if not pw:
        raise SystemExit("NAMKIM_IMAP_PASSWORD 환경변수에 IMAP 비밀번호를 넣어 주세요")
    since = (date.today() - timedelta(days=days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL(host) as m:
        m.login(user, pw)
        m.select(box, readonly=True)  # 읽기 전용. 메일을 읽음 처리하지 않는다
        _, ids = m.search(None, "SINCE", since)
        for i in ids[0].split():
            _, data = m.fetch(i, "(BODY.PEEK[])")
            ev = mail_event(data[0][1])
            if ev:
                out.append(ev)
    return out


# ---------- 캘린더 ----------
def unfold(text: str) -> list[str]:
    return re.sub(r"\r?\n[ \t]", "", text).splitlines()


def ics_time(v: str) -> str:
    v = v.strip()
    if re.fullmatch(r"\d{8}", v):  # 하루 종일 일정
        return f"{v[:4]}-{v[4:6]}-{v[6:8]}T00:00"
    t = datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    if v.endswith("Z"):
        t += timedelta(hours=KST)
    return t.strftime("%Y-%m-%dT%H:%M")


def classify(title: str, start: str, end: str) -> str | None:
    """집을 비우는 밤이 있으면 외박, 끼니 시간에 걸친 약속이면 외식, 아니면 냉장고와 관계없음."""
    s, e = core.dt(start), core.dt(end)
    if e.date() > s.date() and (e - s) >= timedelta(hours=12):
        return "away"
    meal_time = any(s.hour <= h < max(e.hour, s.hour + 1) for h in (7, 12, 18, 19))
    if meal_time and any(w in title for w in MEAL_WORDS):
        return "meal_out"
    return None


def from_ics(text: str, added_at: str | None = None) -> list[dict]:
    out, cur = [], None
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            if "DTSTART" in cur:
                start = ics_time(cur["DTSTART"])
                end = ics_time(cur.get("DTEND", cur["DTSTART"]))
                title = cur.get("SUMMARY", "일정")
                kind = classify(title, start, end)
                if kind:
                    st = "tentative" if cur.get("STATUS", "").upper() == "TENTATIVE" or "(미정)" in title else "confirmed"
                    made = ics_time(cur["CREATED"]) if "CREATED" in cur else (added_at or start)
                    out.append({"type": "calendar", "at": min(made, start), "op": "add", "source": "real", "note": "실제 캘린더",
                                "event": {"id": "ics-" + (cur.get("UID", title)[:24]), "title": title, "kind": kind,
                                          "status": st, "start": start, "end": end}})
            cur = None
        elif cur is not None and ":" in line:
            k, v = line.split(":", 1)
            cur[k.split(";")[0].upper()] = v.replace("\\,", ",").replace("\\n", " ")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eml", type=Path, help=".eml 파일이 든 폴더")
    ap.add_argument("--imap", help="IMAP 서버 예 imap.gmail.com")
    ap.add_argument("--user", help="IMAP 계정")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--ics", type=Path, help="캘린더에서 내보낸 .ics 파일")
    ap.add_argument("-o", "--out", type=Path, default=ROOT / "field/events.json")
    a = ap.parse_args()
    evs = []
    if a.eml:
        evs += from_eml(a.eml)
    if a.imap:
        evs += from_imap(a.imap, a.user, a.days)
    if a.ics:
        evs += from_ics(a.ics.read_text(encoding="utf-8"))
    evs.sort(key=lambda e: e["at"])
    for n, e in enumerate(evs, 1):
        e["id"] = f"r{n}"
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(evs, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds = {}
    for e in evs:
        k = e["type"] if e["type"] == "mail" else e["event"]["kind"]
        kinds[k] = kinds.get(k, 0) + 1
    print(f"{a.out} · 사건 {len(evs)}개 · {kinds}")


if __name__ == "__main__":
    main()
