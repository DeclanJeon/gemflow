import pytest


@pytest.fixture(autouse=True)
def gemflow_home(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path / "home"
