"""올려 둔 앱에 AI 열쇠를 넣는다: python deploy/ai_key.py 프로젝트이름

열쇠는 화면에 보이지 않고, 이 컴퓨터에 남기지 않고 바로 Google Cloud의 금고(Secret Manager)로 간다.
"""
import getpass
import shutil
import subprocess
import sys
import time


def main():
    if len(sys.argv) != 2:
        raise SystemExit("프로젝트 이름을 같이 적어 주세요: python deploy/ai_key.py 프로젝트이름")
    gcloud = [shutil.which("gcloud") or "gcloud", f"--project={sys.argv[1]}", "--quiet"]
    key = getpass.getpass("AI 열쇠를 붙여 넣고 Enter (화면에는 보이지 않아요): ").strip()
    if not key.startswith("sk-ant-"):
        raise SystemExit("열쇠는 sk-ant- 로 시작해요. 다시 복사해서 넣어 주세요.")
    print("넣는 중이에요. 2~3분 걸려요.")
    subprocess.run([*gcloud, "secrets", "versions", "add", "ticket-ai-key", "--data-file=-"], input=key.encode(), check=True, capture_output=True)
    # 서버를 새로 켜야 새 열쇠를 읽는다
    for name in ("ticket-maker", "ticket"):
        subprocess.run([*gcloud, "run", "services", "update", name, "--region=us-central1", f"--update-labels=key={int(time.time())}"], check=True, capture_output=True)
    print("다 됐어요. 앱 주소를 새로 열면 AI가 문장을 써요.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        raise SystemExit("넣지 못했어요: " + e.stderr.decode("utf-8", "replace")[-600:])
