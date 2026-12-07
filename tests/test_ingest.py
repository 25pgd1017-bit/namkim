"""실제 메일과 캘린더 형식을 사건으로 바꾸는 어댑터."""
import json
from pathlib import Path

from scripts.ingest import from_eml, from_ics

S = Path(__file__).parent.parent / "field/sample"


def test_eml_keeps_only_grocery_and_reads_html():
    evs = from_eml(S / "mail")
    assert [e["subject"][:6] for e in evs] == ["[초록마켓]", "[GS25]"]  # 세미나 메일은 본문째 버림
    assert "유기농 시금치(200g) 2봉" in evs[0]["body"] and evs[0]["at"] == "2026-12-07T18:20"


def test_ics_classifies_away_meal_and_skips_rest():
    evs = from_ics((S / "calendar.ics").read_text(encoding="utf-8"))
    got = [(e["event"]["title"], e["event"]["kind"], e["event"]["status"]) for e in evs]
    assert got == [("학과 MT", "away", "confirmed"), ("친구 생일 저녁", "meal_out", "confirmed"), ("가족 여행", "away", "tentative")]
    assert evs[0]["event"]["start"] == "2026-12-08T17:00"
