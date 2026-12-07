"""한 번에 시작하기: 키를 물어 .env를 만들고 패키지를 설치한 뒤 실제 모델로 시나리오를 돌린다.

키는 이 컴퓨터의 .env 파일에만 저장된다. 입력할 때 화면에 보이지 않는다.
"""
from __future__ import annotations

import getpass
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"


def ask_keys() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    have = {}
    if ENV.exists():
        for l in ENV.read_text(encoding="utf-8").splitlines():
            if "=" in l and not l.startswith("#"):
                k, v = l.split("=", 1)
                have[k.strip()] = v.strip()
    print("\n키를 붙여 넣고 Enter를 누르세요. 입력한 글자는 화면에 보이지 않습니다.")
    for key, where in (("ANTHROPIC_API_KEY", "console.anthropic.com"), ("LANGSMITH_API_KEY", "smith.langchain.com")):
        if have.get(key):
            print(f"  {key}: 이미 있음")
            continue
        have[key] = getpass.getpass(f"  {key} ({where}에서 발급): ").strip()
    out = []
    for l in lines:
        k = l.split("=", 1)[0].strip() if "=" in l and not l.startswith("#") else None
        out.append(f"{k}={have[k]}" if k and have.get(k) else l)
    ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"  저장함: {ENV}\n")


def main() -> None:
    if sys.version_info < (3, 11):
        sys.exit("파이썬 3.11 이상이 필요합니다. python.org에서 설치해 주세요.")
    print("1/3 패키지 설치 중")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], check=True)
    print("2/3 키 확인")
    ask_keys()
    print("3/3 실제 모델로 시나리오 실행 중 (몇 분 걸릴 수 있습니다)")
    r = subprocess.run([sys.executable, str(ROOT / "scripts/run_real.py")], cwd=ROOT)
    if r.returncode == 0:
        print("\n끝났습니다. 결과 요약: out/real_run_report.md · LangSmith의 namkim 프로젝트에 실행 기록이 쌓였습니다.")
        print("이 창에 나온 내용이나 오류를 복사해서 Claude에게 보내면 다음 단계를 이어 갑니다.")
    else:
        print("\n실행 중 오류가 났습니다. 위의 오류 메시지를 복사해서 Claude에게 보내 주세요.")


if __name__ == "__main__":
    main()
