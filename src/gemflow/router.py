"""Route a job across subscription paths, then gate the metered fallback on approval.

Rules (spec 6.2-6.4):
- fall through only on QuotaExhausted / Unsupported -- plus one exception: an image that Flow could not make
  (blocked / auth / UI drift / transient) continues on the Gemini web subscription route if one is queued.
  Content refusals never fall through, and the metered API is not reached by that exception;
- every other outcome stops the job; a Blocked (Flow "unusual activity") stops it with a wait hint and is
  never persisted as an account ban: the next job simply tries again;
- a metered call needs a consumed approval, happens exactly once, and is never retried.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from gemflow import artifacts, paths, pricing
from gemflow.gate import GateBusy, job_gate
from gemflow.config import Settings
from gemflow.domain import (
    AuthRequired,
    Blocked,
    ContentRefused,
    GenRequest,
    Outcome,
    Provider,
    QuotaExhausted,
    Route,
    Success,
    Transient,
    UiDrift,
    Unsupported,
)
from gemflow.store import Store


def update_hint(store: Store) -> str | None:
    from gemflow.updater import recent_update_hint

    return recent_update_hint(store)

API = "aistudio"
Approver = Callable[[dict], bool]

EXIT = {"ok": 0, "usage": 2, "auth": 3, "blocked": 10, "needs_approval": 20, "held": 21,
        "drift": 23, "refused": 30, "transient": 40}


@dataclass
class JobResult:
    job_id: str
    status: str  # succeeded | failed | needs_approval | held | running | rejected
    exit_code: int
    files: list[str] = field(default_factory=list)
    text: str | None = None
    route: str | None = None
    detail: str = ""
    approval: dict | None = None
    attempts: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


BLOCKED_HINT = ("Google이 비정상 활동으로 이번 제출을 거절함(과금 없음). 보통 수십 분~몇 시간 뒤 풀리니 "
                "그동안 이 계정으로 연속 제출하지 말고 기다릴 것")


class Router:
    def __init__(self, settings: Settings, store: Store, providers: dict[str, Provider]) -> None:
        self.settings = settings
        self.store = store
        self.providers = providers

    # ---- planning ---------------------------------------------------------
    def plan(self, req: GenRequest, via: str | None, account: str | None) -> list[Route]:
        """Routes in **provider priority** order, as written in config.toml.

        ``order`` is the authority: the first provider listed is tried first on every account before the
        next provider gets a turn. That is what "이미지·영상은 Flow, 음악은 Flow Music, 안 되면 Gemini 웹" means
        operationally. A metered provider (Lyria API) may appear in ``order``; it carries no account and
        the router still gates it behind approval. ``metered`` is the last-resort API for kinds that do
        not name one themselves.
        """
        accounts = [account] if account else list(self.settings.accounts)
        order = list(self.settings.order.get(req.kind, []))
        routes: list[Route] = []
        if via != "api":
            for name in order:
                if via not in (None, name):
                    continue
                prov = self.providers.get(name)
                if prov is None:
                    continue
                if prov.billing == "metered":
                    routes.append(Route(name))
                else:
                    routes.extend(Route(name, acct) for acct in accounts)
        fallback = self.settings.metered.get(req.kind)
        if fallback and via in (None, "api") and fallback not in order and fallback in self.providers:
            routes.append(Route(fallback))
        return routes

    # ---- execution --------------------------------------------------------
    def _quota_key(self, route: Route, kind: str) -> str:
        # Per kind for both surfaces: Flow meters video (credits) and images (daily quota) separately, and
        # Gemini web may cap video apart from music/images. If a limit is in fact shared, the worst case is
        # one cheap extra attempt that returns QuotaExhausted (no spend) and is then remembered for that kind.
        return f"{route.key}:{kind}"

    def _gated(self, job_id: str, fn):
        try:
            with job_gate(self.settings.gate_wait_s):
                return fn()
        except GateBusy as e:
            return self._finish(job_id, "failed", "transient", None, detail=f"{e} — 잠시 후 다시 시도")

    def run(self, job_id: str, approver: Approver | None = None) -> JobResult:
        try:
            return self._gated(job_id, lambda: self._run(job_id, approver))
        except BaseException as e:
            if (self.store.get_job(job_id) or {}).get("status") in ("running", "queued"):
                self.store.set_job(job_id, status="failed", exit_code=1,
                                   detail=f"중단됨: {type(e).__name__}: {e}"[:300])
            raise

    def _run(self, job_id: str, approver: Approver | None) -> JobResult:
        job = self.store.get_job(job_id)
        req = GenRequest.from_json(job["request"])
        self.store.set_job(job_id, status="running")
        notes: list[str] = []
        routes = self.plan(req, job["via"], job["account"])
        deferred: tuple[Route, str, str] | None = None  # Flow image failure, reported if the fallback also fails
        for i, route in enumerate(routes):
            last = i == len(routes) - 1
            prov = self.providers.get(route.provider)
            if prov is None:
                continue
            if deferred and (prov.billing == "metered" or route.provider == deferred[0].provider):
                continue
            if prov.billing == "metered":
                # A metered route that the user listed *before* a subscription route (Lyria -> Gemini web)
                # must be able to fall through: unusable API is not a reason to stop when a free path
                # is queued behind it. A refusal of the cost approval still stops the job by design.
                if reason := prov.unsupported_reason(req):
                    self.store.add_attempt(job_id, route.key, "Unsupported", reason)
                    notes.append(f"{route.key}: {reason}")
                    if last:
                        return self._finish(job_id, "held", "held", None,
                                            detail="API 경로 사용 불가: " + reason + " | " + "; ".join(notes))
                    continue
                return self._metered_gate(job_id, req, route, prov, approver, notes)
            self.store.set_job(job_id, status="running")  # heartbeat: keeps a long multi-route run from looking stale
            qkey = self._quota_key(route, req.kind)
            if until := self.store.quota_blocked_until(qkey):
                self.store.add_attempt(job_id, route.key, "skipped", f"한도 소진(회복 예상 {until.isoformat()})")
                notes.append(f"{route.key}: 한도 소진")
                continue
            if reason := prov.unsupported_reason(req):
                self.store.add_attempt(job_id, route.key, "Unsupported", reason)
                notes.append(f"{route.key}: {reason}")
                continue
            out = self._call(job_id, prov, req, route, retries=1)
            match out:
                case Success():
                    return self._succeed(job_id, req, route, prov, out, None, None)
                case QuotaExhausted():
                    until = out.reset_at or self._now() + timedelta(hours=self.settings.quota_retry_hours)
                    self.store.set_quota_exhausted(qkey, until, out.detail)
                    notes.append(f"{route.key}: 한도 소진")
                case Unsupported():
                    notes.append(f"{route.key}: {out.reason}")
                case Blocked() | AuthRequired() | UiDrift() | Transient() if self._image_fallback_ahead(req, route, routes[i + 1:]):
                    kind, detail = self._soft_failure(route, out, job_id)
                    deferred = deferred or (route, kind, detail)
                    notes.append(f"{route.key}: {detail}")
                case Blocked():
                    # A rate/behaviour refusal, not a ban: nothing is stored, so the next job tries again.
                    return self._fail(job_id, route, "blocked", f"{route.key}: {BLOCKED_HINT} ({out.reason})"
                                      f" — 준비되면 `gemflow retry {job_id}`")
                case AuthRequired():
                    return self._fail(job_id, route, "auth",
                                      f"{route.key}: 로그인 필요 — `gemflow auth login --account {route.account}`"
                                      f" {out.detail}".strip())
                case UiDrift():
                    detail = f"{route.key}: {out.detail}"
                    if route.provider == "flow" and (hint := update_hint(self.store)):
                        detail += f" | {hint}"
                    return self._fail(job_id, route, "drift", detail)
                case ContentRefused():
                    return self._fail(job_id, route, "refused", f"{route.key}: {out.reason}")
                case Transient():
                    return self._fail(job_id, route, "transient", f"{route.key}: {out.detail}")
        if deferred:
            return self._fail(job_id, deferred[0], deferred[1], deferred[2])
        detail = "사용 가능한 경로 없음: " + "; ".join(notes)
        return self._finish(job_id, "held", "held", None, detail=detail)

    def _image_fallback_ahead(self, req: GenRequest, route: Route, rest: list[Route]) -> bool:
        """True when a failed Flow image may continue on a queued Gemini web subscription route."""
        if req.kind != "image" or route.provider != "flow":
            return False
        for nxt in rest:
            prov = self.providers.get(nxt.provider)
            if (prov is not None and nxt.provider != "flow" and prov.billing != "metered"
                    and not prov.unsupported_reason(req)):
                return True
        return False

    def _soft_failure(self, route: Route, out: Outcome, job_id: str) -> tuple[str, str]:
        match out:
            case Blocked():
                return "blocked", f"{route.key}: {BLOCKED_HINT} ({out.reason}) — 준비되면 `gemflow retry {job_id}`"
            case AuthRequired():
                return "auth", (f"{route.key}: 로그인 필요 — `gemflow auth login --account {route.account}`"
                                f" {out.detail}".strip())
            case UiDrift():
                detail = f"{route.key}: {out.detail}"
                if hint := update_hint(self.store):
                    detail += f" | {hint}"
                return "drift", detail
            case _:
                return "transient", f"{route.key}: {_detail(out)}"

    def approve(self, approval_id: str, method: str) -> JobResult:
        a = self.store.get_approval(approval_id)
        if a is None:
            return JobResult("", "rejected", EXIT["usage"], detail=f"승인 ID 없음: {approval_id}")
        job = self.store.get_job(a["job_id"])
        jid = job["id"]
        if a["used_at"]:
            return JobResult(jid, "rejected", EXIT["usage"], detail="이미 사용된 승인")
        if self.store.approval_expired(a):
            if job["status"] == "needs_approval":
                self.store.set_job(jid, status="held", detail="승인 만료")
            return JobResult(jid, "rejected", EXIT["usage"], detail="승인 만료 (15분). `gemflow retry`로 다시 시도")
        req = GenRequest.from_json(job["request"])
        if job["status"] != "needs_approval" or req.digest() != a["digest"]:
            return JobResult(jid, "rejected", EXIT["usage"], detail="요청 내용이 승인 당시와 다름 (참조 파일 변경 등)")
        if not self.store.claim_approval(approval_id, method, jid, "needs_approval"):
            return JobResult(jid, "rejected", EXIT["usage"], detail="승인을 사용할 수 없음 (이미 처리 중이거나 대체됨)")
        route = Route(a["route"])
        try:
            # No update gate here: the AI Studio call does not depend on the installed gflow.
            return self._metered_call(jid, req, route, self.providers[route.provider],
                                      self.store.get_approval(approval_id))
        except BaseException as e:
            self.store.set_job(jid, status="failed", exit_code=1, detail=f"중단됨: {type(e).__name__}"[:300])
            raise

    # ---- internals ----------------------------------------------------------
    def _now(self) -> datetime:
        return self.store.clock()

    def _tmp(self, job_id: str) -> Path:
        return paths.state_dir() / "tmp" / job_id

    def _call(self, job_id: str, prov: Provider, req: GenRequest, route: Route, retries: int) -> Outcome:
        out_dir = self._tmp(job_id)
        for attempt in range(retries + 1):
            try:
                out = prov.generate(req, route.account, out_dir)
            except Exception as e:  # noqa: BLE001 - providers should not raise; treat as drift
                out = UiDrift(f"공급자 예외: {type(e).__name__}: {e}")
            self.store.add_attempt(job_id, route.key, type(out).__name__, _detail(out))
            if not isinstance(out, Transient) or attempt == retries or not out.retryable:
                return out
        return out

    def _metered_gate(self, job_id, req, route, prov, approver, notes) -> JobResult:
        if reason := prov.unsupported_reason(req):
            self.store.add_attempt(job_id, route.key, "Unsupported", reason)
            return self._finish(job_id, "held", "held", None,
                                detail="구독 경로 소진, API 사용 불가: " + reason + " | " + "; ".join(notes))
        est = prov.estimate(req)
        self.store.supersede_approvals(job_id)
        aid = self.store.create_approval(job_id, req.digest(), route.key, est.model, est,
                                         self.settings.approval_ttl_s)
        a = self.store.get_approval(aid)
        info = _approval_info(a, est, notes)
        if approver is None:
            self.store.set_job(job_id, status="needs_approval", detail=info["reason"])
            return JobResult(job_id, "needs_approval", EXIT["needs_approval"], approval=info,
                             detail=info["reason"], attempts=self.store.attempts(job_id))
        if not approver(info):
            return self._finish(job_id, "held", "held", None, detail="사용자가 API 비용 승인을 거절함")
        if not self.store.claim_approval(aid, "cli-tty", job_id, "running"):
            return self._finish(job_id, "held", "held", None, detail="승인 만료")
        return self._metered_call(job_id, req, route, prov, self.store.get_approval(aid))

    def _metered_call(self, job_id: str, req: GenRequest, route: Route, prov: Provider, a: dict) -> JobResult:
        try:
            out = self._call(job_id, prov, req, route, retries=0)
        except BaseException:
            self.store.add_spend(job_id, a["id"], a["model"], a["usd_high"], "unknown")
            raise
        if isinstance(out, Success):
            actual = pricing.actual_cost(out.meta.get("model") or a["model"], out.meta.get("usage"))
            return self._succeed(job_id, req, route, prov, out, a, actual if actual is not None else a["usd_high"],
                                 actual is not None)  # unknown price (usd_high == 0) is flagged inside _succeed
        if not isinstance(out, Unsupported):
            # the call was made under a consumed approval; we cannot prove it was not billed
            self.store.add_spend(job_id, a["id"], a["model"], a["usd_high"], "unknown")
        if isinstance(out, Transient):
            return self._fail(job_id, route, "transient",
                              f"API 호출 실패({out.detail}). 과금 여부 불명 — 재시도하려면 새 승인 필요")
        kind = {QuotaExhausted: "held", ContentRefused: "refused", AuthRequired: "auth"}.get(type(out), "drift")
        if kind == "held":
            return self._finish(job_id, "held", "held", route, detail=f"API 한도: {_detail(out)}")
        return self._fail(job_id, route, kind, f"API: {_detail(out)}")

    def _succeed(self, job_id, req, route, prov, out: Success, approval, usd, is_actual=False) -> JobResult:
        out_dir = self.settings.output_dir / req.kind / self._now().astimezone().strftime("%Y-%m-%d")
        sidecar = {
            "job_id": job_id, "kind": req.kind, "prompt": req.prompt, "refs": list(req.refs),
            "provider": route.provider, "account": route.account, "route": route.key,
            "billing": prov.billing, "model": out.meta.get("model"),
            "cost_usd": usd,
            "cost_status": ("actual" if is_actual else "estimated") if usd is not None else "subscription",
            "approval_id": approval["id"] if approval else None,
            "approval_method": approval["method"] if approval else None,
            "flow_credits": out.meta.get("quoted_credits"),
            "text": out.text, "meta": out.meta, "created_at": self._now().isoformat(),
            "versions": _versions(),
        }
        saved = artifacts.save(out_dir, job_id, route.provider, out.files, sidecar)
        if usd is not None:
            # a $0 "estimate" means we have no price for this model: say so instead of recording a free call
            status = "actual" if is_actual else ("estimated" if usd > 0 else "unknown")
            self.store.add_spend(job_id, approval["id"], approval["model"], usd, status)
        self.store.add_usage(job_id, route.key, req.kind, prov.billing, "succeeded", usd or 0.0,
                             out.meta.get("quoted_credits"))
        shutil.rmtree(self._tmp(job_id), ignore_errors=True)
        files = [str(p) for p in saved]
        self.store.set_job(job_id, status="succeeded", route=route.key, files=json.dumps(files),
                           text=out.text, exit_code=0, detail="")
        return JobResult(job_id, "succeeded", 0, files=files, text=out.text, route=route.key,
                         attempts=self.store.attempts(job_id))

    def _fail(self, job_id, route, kind, detail) -> JobResult:
        return self._finish(job_id, "failed", kind, route, detail)

    def _finish(self, job_id, status, kind, route, detail="") -> JobResult:
        code = EXIT[kind]
        if status in ("failed", "held"):
            job = self.store.get_job(job_id) or {}
            self.store.add_usage(job_id, route.key if route else None, job.get("kind", "?"), None, status)
        self.store.set_job(job_id, status=status, route=route.key if route else None, exit_code=code,
                           detail=detail)
        return JobResult(job_id, status, code, route=route.key if route else None, detail=detail,
                         attempts=self.store.attempts(job_id))


def _detail(out: Outcome) -> str:
    for attr in ("detail", "reason"):
        if v := getattr(out, attr, None):
            return str(v)
    return ""


def _approval_info(a: dict, est, notes: list[str]) -> dict:
    reason = "구독 경로 소진" + (f" ({'; '.join(notes)})" if notes else "")
    return {
        "approval_id": a["id"], "job_id": a["job_id"], "provider": a["route"], "model": a["model"],
        "estimate_usd": [a["usd_low"], a["usd_high"]], "estimate_label": est.label(),
        "estimate_note": est.note, "reason": reason, "expires_at": a["expires_at"],
        "how_to_approve": f"gemflow approve {a['id']}",
    }


def _versions() -> dict:
    from importlib.metadata import PackageNotFoundError, version

    out = {}
    for pkg in ("gemflow",):
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = None
    return out
