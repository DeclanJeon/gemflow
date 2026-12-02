"""Test helpers. Account names here are arbitrary: gemflow ships with no accounts configured."""

from gemflow.config import Settings

ACCOUNTS = ["alice", "bob"]


def S(**kw) -> Settings:  # noqa: N802 - short on purpose
    kw.setdefault("accounts", list(ACCOUNTS))
    return Settings(**kw)
