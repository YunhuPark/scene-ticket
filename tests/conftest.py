"""시험은 진짜 기록을 건드리지 않게 임시 폴더에서, AI를 끈 채로 돌린다."""
import os
import tempfile

os.environ["TICKET_DATA"] = tempfile.mkdtemp(prefix="tk")
os.environ["TICKET_AI"] = "off"
os.environ["TICKET_CUTOUT"] = "off"
