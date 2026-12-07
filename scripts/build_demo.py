"""서버 없이 열 수 있는 시연 페이지(dist/index.html)를 만든다.

브라우저 엔진(app/static/engine.js)과 카탈로그와 예제 사건을 페이지 안에 넣는다.
이 페이지의 판단은 LLM 없이 규칙으로만 한다. 실행: python scripts/build_demo.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.core import catalog_rows  # noqa: E402

D = ROOT / "app/data"
data = {k: json.loads((D / f"{k}.json").read_text(encoding="utf-8")) for k in ("catalog", "events", "profile")}
blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
rows = json.dumps(catalog_rows(), ensure_ascii=False).replace("</", "<\\/")
from app.evaldata import load_all  # noqa: E402
ev = load_all()
evb = json.dumps(ev, ensure_ascii=False).replace("</", "<\\/")
engine = (ROOT / "app/static/engine.js").read_text(encoding="utf-8")
html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
marker = "<script>\n{\nconst $=id"
assert marker in html
html = html.replace(marker, f"<script>\n{engine}\nwindow.ENGINE.init({blob});\nwindow.CATALOG_VIEW={rows};\nwindow.EVAL={evb};\n</script>\n{marker}", 1)
(ROOT / "dist").mkdir(exist_ok=True)
(ROOT / "dist/index.html").write_text(html, encoding="utf-8")
print("dist/index.html", len(html), "bytes")
