"""사이트의 평가 · 실행 기록 페이지가 읽는 결과 파일을 모은다. 없는 파일은 None으로 둔다."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def load_all() -> dict:
    ev = ROOT / "eval"
    field = []
    for f in sorted((ROOT / "field").glob("*/field_report.json")):
        if f.parent.name != "sample":
            field.append({"who": f.parent.name, **_load(f)})
    return {"report": _load(ev / "report.json"), "router": _load(ev / "router_report.json"), "real": _load(ev / "real_run.json"),
            "human": _load(ev / "human_report.json"), "sim": _load(ev / "sim_report.json"), "field": field or None,
            "label_cases": len(_load(ev / "cases.json") or [])}
