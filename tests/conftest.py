"""시험은 진짜 기록을 건드리지 않게 임시 폴더에서, AI를 끈 채로 돌린다."""
import os
import tempfile
from collections import Counter

import pytest

os.environ["TICKET_DATA"] = tempfile.mkdtemp(prefix="tk")
os.environ["TICKET_AI"] = "off"
os.environ["TICKET_CUTOUT"] = "off"


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    """Each flow owns its records; child workers share only that flow's folder."""
    from app import config, store

    data = tmp_path / "records"
    monkeypatch.setenv("TICKET_DATA", str(data))
    monkeypatch.setattr(config, "DATA", data)
    monkeypatch.setattr(config, "MEDIA", data / "media")
    monkeypatch.setattr(config, "DB", data / "app.db")
    monkeypatch.setattr(store, "_used", {"day": None, "n": Counter()})
    token = store.me.set("")
    yield
    store.me.reset(token)
