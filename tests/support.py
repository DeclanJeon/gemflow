"""Test helpers. Account names here are arbitrary: gemflow ships with no accounts configured."""

from gemflow.config import Settings

ACCOUNTS = ["alice", "bob"]


def S(**kw) -> Settings:  # noqa: N802 - short on purpose
    kw.setdefault("accounts", list(ACCOUNTS))
    # Router unit tests use fake providers named after the old routes ("flow" stands in for "any second route").
    kw.setdefault("order", {"music": ["flow_music", "gemini_web"], "image": ["gemini_web", "flow"], "video": ["flow"]})
    return Settings(**kw)
