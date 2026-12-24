import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]


def test_about_and_licences(monkeypatch):
    from apps.api import about
    from apps.api.main import create_app

    c = TestClient(create_app())
    a = c.get("/api/about").json()
    assert a["version"] == tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    assert a["copyright"].startswith("Copyright (C)") and a["source_url"].startswith("https://github.com/")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in c.get("/api/licenses/program").text
    assert "PyMuPDF" in c.get("/api/licenses/libraries").text
    opened = []
    monkeypatch.setattr(about.webbrowser, "open", lambda u: opened.append(u) or True)
    assert about.open_source_page() and opened == [about.SOURCE_URL]
