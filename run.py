"""앱을 켠다: python run.py  (--open을 붙이면 준비가 끝난 뒤 브라우저를 연다)

python run.py --public 은 누구나 들어올 수 있는 임시 인터넷 주소로 켠다. 기록은 data-public에 따로 두고, 창을 닫으면 주소도 사라진다.
"""
import ctypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def free_port(first=8765):
    """다른 프로그램이 8765를 쓰고 있으면 다음 빈자리를 찾는다."""
    for n in range(first, first + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", n)):
                return n
    raise SystemExit("앱을 켤 빈자리가 없어요. 다른 프로그램을 끄고 다시 해 주세요.")


port = int(os.environ.get("PORT") or free_port())
url = f"http://127.0.0.1:{port}"


def open_when_ready():
    for _ in range(240):
        try:
            urllib.request.urlopen(url + "/api/status", timeout=2)
            webbrowser.open(url)
            return
        except OSError:
            time.sleep(0.5)


def stay_awake():
    """이 앱이 켜져 있는 동안 컴퓨터와 화면이 저절로 꺼지지 않게 한다. 앱을 끄면 원래대로 돌아간다. 덮개를 닫으면 막지 못한다."""
    if os.name != "nt":
        return False
    # 계속(0x80000000) + 절전 막기(1) + 화면 켜 두기(2). 요즘 노트북은 화면이 꺼지면 바로 절전으로 들어가서 화면도 켜 둔다
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000003)))


def share():
    """공개 주소를 만들어 이 앱과 잇고, 이어 주는 프로그램을 돌려준다."""
    tool = Path(__file__).parent / "bin" / "cloudflared.exe"
    if not tool.exists():
        raise SystemExit("공개 주소를 만드는 프로그램(bin/cloudflared.exe)이 없어요.")
    p = subprocess.Popen([str(tool), "tunnel", "--no-autoupdate", "--url", url], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")

    def read():
        shown = False
        for line in p.stderr:
            found = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if found and not shown:
                shown = True
                print(f"\n공개 주소: {found[0]}\n주소를 아는 사람은 누구나 들어올 수 있어요. 이 창을 닫으면 주소도 닫혀요.\n", flush=True)
        print("공개 주소가 닫혔어요." if shown else "공개 주소를 만들지 못했어요. 인터넷 연결을 확인해 주세요.", flush=True)
    threading.Thread(target=read, daemon=True).start()
    return p


if __name__ == "__main__":
    public = "--public" in sys.argv
    if public:
        os.environ.update(TICKET_PUBLIC="1", TICKET_HOSTS="*.trycloudflare.com")
        os.environ.setdefault("TICKET_DATA", str(Path(__file__).parent / "data-public"))
    print("앱을 켜고 있어요. 10초쯤 걸릴 수 있어요.", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=open_when_ready, daemon=True).start()
    from app import config  # noqa: F401  (lib 폴더를 먼저 찾게 한다)
    import uvicorn

    from app.main import app
    print(f"준비됐어요: {url}  (끄려면 이 창을 닫으세요)", flush=True)
    tunnel = share() if public else None
    if public:
        print("켜 둔 동안 절전을 막아요. 노트북 덮개는 닫지 마세요." if stay_awake() else "절전을 막지 못했어요. 윈도우 설정에서 절전을 꺼 주세요.", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        if tunnel:
            tunnel.terminate()
