"""사람이 매긴 라벨로 비서와 정답 계산기를 다시 채점한다.

친구들이 eval/label_sheet.csv를 복사해 '사람 라벨' 칸을 채운 뒤 eval/human/이름.csv로 저장하고 실행한다.
  python eval/score_human.py
라벨은 말한다 · 참는다 · 보류 · 답한다 가운데 하나. 비워 둔 칸은 세지 않는다.
- 사람끼리 얼마나 일치하는지 (Fleiss kappa)
- 다수결 사람 라벨과 비서의 일치율
- 다수결 사람 라벨과 정답 계산기(최적 배정 라벨)의 일치율: 내가 정한 '정답'이 사람 직관과 맞는지
"""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
MAP = {"말한다": "speak", "참는다": "quiet", "보류": "hold", "답한다": "answer"}


def fleiss(table: list[Counter], cats: list[str]) -> float | None:
    rows = [t for t in table if sum(t.values()) >= 2]
    if not rows:
        return None
    n_items = len(rows)
    p_i = []
    tot = Counter()
    for t in rows:
        n = sum(t.values())
        p_i.append((sum(v * v for v in t.values()) - n) / (n * (n - 1)))
        for k, v in t.items():
            tot[k] += v / n
    pbar = sum(p_i) / n_items
    pe = sum((tot[c] / n_items) ** 2 for c in cats)
    return round((pbar - pe) / (1 - pe), 3) if pe < 1 else 1.0


def main() -> None:
    files = sorted((HERE / "human").glob("*.csv"))
    if not files:
        raise SystemExit("eval/human/ 폴더에 라벨을 채운 csv가 없습니다")
    votes: dict[str, Counter] = {}
    for f in files:
        with f.open(encoding="utf-8-sig") as fp:
            for row in csv.reader(fp):
                if not row or row[0] == "id" or len(row) < 3:
                    continue
                lab = MAP.get(row[2].strip())
                if lab:
                    votes.setdefault(row[0], Counter())[lab] += 1
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text(encoding="utf-8"))}
    maj = {k: v.most_common(1)[0][0] for k, v in votes.items() if v and (len(v) == 1 or v.most_common(2)[0][1] > v.most_common(2)[1][1])}
    agree = lambda who: round(sum(cases[k][who] == m for k, m in maj.items()) / len(maj), 3) if maj else None
    out = {"labelers": len(files), "labeled_cases": len(votes), "majority_cases": len(maj),
           "fleiss_kappa": fleiss(list(votes.values()), list(MAP.values())),
           "agent_vs_human": agree("agent"), "oracle_label_vs_human": agree("label"),
           "알림형_vs_human": agree("알림형"), "소비기한형_vs_human": agree("소비기한형"),
           "disagreements": [{"id": k, "human": m, "agent": cases[k]["agent"], "oracle": cases[k]["label"], "desc": cases[k]["desc"]}
                             for k, m in maj.items() if cases[k]["agent"] != m or cases[k]["label"] != m]}
    (HERE / "human_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
