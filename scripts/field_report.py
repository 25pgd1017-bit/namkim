"""실사용 기록을 집계한다. 사람이 실제로 버린 음식과 비서의 알림을 맞대어 본다.

  python scripts/field_report.py field/민지
폴더 구성
  outcomes.csv  날짜,재료,g,결과(먹음|버림|냉동|나눔),기간(기준선|비서),메모
  feedback.csv  기록ID,쓸모(1|0),따름(1|0),메모        ← 알림을 받을 때마다 한 줄
  out/trace.jsonl                                       ← scripts/replay.py가 남긴 기록
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path


def rows(p: Path) -> list[list[str]]:
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig") as fp:
        return [r for r in csv.reader(fp) if r and not r[0].startswith(("날짜", "기록ID", "#"))]


def main(folder: Path) -> dict:
    out = rows(folder / "outcomes.csv")
    fb = rows(folder / "feedback.csv")
    tr = [json.loads(l) for l in (folder / "out/trace.jsonl").read_text(encoding="utf-8").splitlines()] if (folder / "out/trace.jsonl").exists() else []
    days, waste = defaultdict(set), defaultdict(float)
    thrown = []
    for d, item, g, what, period, *_ in out:
        days[period].add(d)
        if what == "버림":
            waste[period] += float(g or 0)
            if period == "비서":
                thrown.append((d, item, float(g or 0)))
    alerts = [t for t in tr if t.get("action") in ("propose", "remind")]
    warned = {w["name"] for t in alerts for w in (t.get("risk") or {}).get("waste", [])}
    missed = [x for x in thrown if not any(w in x[1] or x[1] in w for w in warned)]
    per_day = {p: round(waste[p] / max(1, len(days[p])), 1) for p in days}
    rep = {
        "기준선 하루 평균 폐기 g": per_day.get("기준선"), "비서 기간 하루 평균 폐기 g": per_day.get("비서"),
        "기록 일수": {p: len(v) for p, v in days.items()},
        "알림 수": len(alerts), "침묵한 사건 수": sum(1 for t in tr if t.get("action") == "silent"),
        "사용자가 쓸모 있다고 한 알림 비율": round(sum(r[1] == "1" for r in fb) / len(fb), 3) if fb else None,
        "알림을 따른 비율": round(sum(len(r) > 2 and r[2] == "1" for r in fb) / len(fb), 3) if fb else None,
        "비서 기간에 버렸는데 미리 경고하지 못한 재료": [f"{d} {i} {g:g}g" for d, i, g in missed],
        "주의": "참여자와 일수가 적어 효과의 증거가 아니라 사례 보고다. 기준선과 비서 기간은 장보기 양과 일정이 달라 직접 비교하기 어렵다.",
    }
    (folder / "field_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1] if len(sys.argv) > 1 else "field/sample")), ensure_ascii=False, indent=1))
