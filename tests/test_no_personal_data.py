"""Guard: nothing user-specific may be hard-coded in what gets published (source, docs, scripts, tests)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN = ["src", "docs", "scripts", "skills", "tests", "README.md", "pyproject.toml"]
SKIP = {"test_no_personal_data.py", "uv.lock"}
TEXT = {".py", ".md", ".toml", ".txt", ".json", ".svg", ".html", ""}
FORBIDDEN = [
    (re.compile(r"(?<![A-Za-z])" + "decl" + "an(?![A-Za-z])"), "personal account/user name"),
    (re.compile("pons" + "link"), "personal account name"),
    (re.compile("syas" + r"\d+"), "google account id"),
    (re.compile(r"[\w.+-]+@(?:gmail|naver|daum|kakao|hanmail|outlook|icloud)\.[a-z.]+"), "e-mail address"),
    (re.compile(r"/home/(?!<user>|<you>|user\b|you\b)[a-z][\w-]*"), "absolute home path"),
    (re.compile(r"/Users/(?!<user>|user\b)[A-Za-z][\w-]*"), "absolute home path"),
]


def _files():
    for entry in SCAN:
        p = ROOT / entry
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in p.rglob("*"):
                if f.is_file() and f.suffix in TEXT and "__pycache__" not in f.parts and f.name not in SKIP:
                    yield f


def test_no_personal_identifiers_in_published_files():
    hits = []
    for f in _files():
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for rx, what in FORBIDDEN:
            for m in rx.finditer(text):
                hits.append(f"{f.relative_to(ROOT)}: {what}: {m.group(0)!r}")
    assert hits == [], "\n" + "\n".join(hits[:25])


def test_license_present():
    assert (ROOT / "LICENSE").is_file()
    assert 'license = "MIT"' in (ROOT / "pyproject.toml").read_text()
