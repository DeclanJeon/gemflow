"""Test helpers. Account names here are arbitrary: gemflow ships with no accounts configured."""

from gemflow.config import Settings

ACCOUNTS = ["alice", "bob"]


def S(**kw) -> Settings:  # noqa: N802 - short on purpose
    kw.setdefault("accounts", list(ACCOUNTS))
    kw.setdefault("gflow_bin", "gflow")  # tests never depend on which gflow the machine has
    return Settings(**kw)
