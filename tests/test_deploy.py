import importlib.util
import tarfile

from app import config

spec = importlib.util.spec_from_file_location("pack", config.ROOT / "deploy" / "pack.py")
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


def test_bundle_has_the_app_but_nothing_private(tmp_path):
    with tarfile.open(pack.pack(tmp_path / "t.tar.gz")) as tar:
        names, owners = tar.getnames(), {m.uname for m in tar.getmembers()}
    assert {"ticket/run.py", "ticket/app/main.py", "ticket/static/app.js", "ticket/data/concerts.csv", "ticket/deploy/Dockerfile"} <= set(names)
    assert not [n for n in names if any(x in n for x in ("app.db", "media/", "data-public", ".env", "bin/", "lib", "tests", "pycache"))]
    assert owners == {""}


def test_server_scripts_have_linux_line_ends():
    for name in ("google.sh", "Dockerfile", "requirements.txt", "requirements-heavy.txt"):
        assert b"\r" not in (config.ROOT / "deploy" / name).read_bytes()
