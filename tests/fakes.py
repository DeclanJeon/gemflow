from pathlib import Path

from gemflow.domain import Estimate, Success


class FakeProvider:
    def __init__(self, name, billing="subscription", outcomes=None, est=0.08, unsupported=None):
        self.name, self.billing = name, billing
        self.outcomes = dict(outcomes or {})  # account -> list of outcomes (popped)
        self.calls: list[tuple[str | None, str]] = []
        self.est, self.unsupported = est, unsupported

    def unsupported_reason(self, req):
        return self.unsupported

    def estimate(self, req):
        return Estimate(self.est, self.est, f"{self.name}-model")

    def generate(self, req, account, out_dir: Path):
        self.calls.append((account, req.prompt))
        seq = self.outcomes.get(account) or self.outcomes.get("*") or []
        out = seq.pop(0) if seq else "ok"
        if out == "ok":
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / f"{self.name}.bin"
            f.write_bytes(b"x")
            return Success(files=[f], text="lyrics", meta={"model": f"{self.name}-model"})
        return out
