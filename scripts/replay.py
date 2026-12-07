"""사건 파일을 처음부터 끝까지 흘려 보내고 비서의 판단을 출력한다.

  NAMKIM_EVENTS=field/events.json NAMKIM_PROFILE=field/profile.json python scripts/replay.py --decide ask
  --decide ask   승인 요청이 나오면 터미널에서 직접 승인 여부를 고른다 (기본)
  --decide yes   모두 승인        --decide no   모두 거절
기록은 NAMKIM_OUT 폴더(기본 field/out)의 trace.jsonl에 남는다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("NAMKIM_OUT", str(ROOT / "field/out"))
sys.path.insert(0, str(ROOT))
from app.pipeline import Namkim  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--decide", choices=["ask", "yes", "no"], default="ask")
    a = ap.parse_args()
    bot = Namkim()
    bot.reset()
    for ev in bot.base:
        tr = bot.run(ev["id"])
        print(f"{ev['at']}  {tr['title'][:34]:<34}  {tr['action']:<9} {tr['reason']}")
        p = bot.state["pending"]
        if tr["action"] == "propose" and p:
            print("   식단:", " / ".join(f"{m['at'][5:16]} {m['dish']}" for m in p["meals"]) or "없음")
            print("   냉동:", ", ".join(f["name"] for f in p["freeze"]) or "없음",
                  "· 나눔:", ", ".join(f"{s['name']} {s['grams']}g" for s in p["share"]) or "없음")
            ok = a.decide == "yes" or (a.decide == "ask" and input("   승인할까요? [y/N] ").strip().lower() == "y")
            d = bot.decide(p["id"], ok)
            print(f"   → {d['action']} {d['reason']}")
    out = Path(os.environ["NAMKIM_OUT"])
    print(f"\n남은 예상 폐기 {bot.view()['risk']['grams']}g · 줄인 양 {bot.state['saved']['g']}g · 기록 {out / 'trace.jsonl'}")
    print(json.dumps({"notices": [n["text"] for n in bot.state["notices"]][-5:]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
