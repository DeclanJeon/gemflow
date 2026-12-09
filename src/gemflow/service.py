"""Facade shared by CLI and MCP: dedupe, background execution, job views."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from gemflow import paths
from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.router import EXIT, Approver, JobResult, Router, _approval_info
from gemflow.store import Store

class NoAccountsError(ValueError):
    pass


NO_ACCOUNTS_HINT = ("계정이 설정되지 않았습니다. `gemflow auth import --account NAME`(로그인된 gflow 프로필 복사) 또는 "
                    "`gemflow auth login --account NAME`으로 추가하세요. 유료 API만 쓰려면 --via api, 계정을 지정하려면 --account.")


class Service:
    def __init__(self, settings: Settings, store: Store, router: Router) -> None:
        self.settings = settings
        self.store = store
        self.router = router
        self._threads: dict[str, threading.Thread] = {}
        self._submit_lock = threading.RLock()

    @classmethod
    def default(cls) -> Service:
        from gemflow.providers.aistudio import AiStudioProvider
        from gemflow.providers.flow import FlowProvider, flow_pace
        from gemflow.providers.flow_music.driver import FlowMusicProvider
        from gemflow.providers.gemini_web.driver import GeminiWebProvider
        from gemflow.providers.lyria import LyriaProvider

        settings = Settings.load()
        store = Store(paths.db_path())
        providers = {"gemini_web": GeminiWebProvider(settings), "flow": FlowProvider(settings, pacer=flow_pace),
                     "flow_music": FlowMusicProvider(settings),
                     "aistudio": AiStudioProvider(settings), "lyria": LyriaProvider(settings)}
        return cls(settings, store, Router(settings, store, providers))

    # ---- submit -----------------------------------------------------------
    def _active(self, req: GenRequest) -> str | None:
        jid = self.store.find_active(req.digest())
        if jid is None:
            return None
        job = self.store.get_job(jid)
        if job["status"] == "needs_approval":
            a = self.store.latest_approval(jid)
            if a is None or a["used_at"] or self.store.approval_expired(a):
                self.store.set_job(jid, status="held", detail="승인 만료")
                return None
        if job["status"] in ("running", "queued") and jid not in self._threads and self.store.fail_stale():
            return self.store.find_active(req.digest())
        return jid

    def _create(self, req: GenRequest, via: str | None, account: str | None) -> tuple[str, bool]:
        with self._submit_lock:
            if jid := self._active(req):
                return jid, False
            return self.store.create_job_unless_active(req, via, account)

    def _require_accounts(self, via: str | None, account: str | None) -> None:
        if via != "api" and not account and not self.settings.accounts:
            raise NoAccountsError(NO_ACCOUNTS_HINT)

    def submit(self, req: GenRequest, via: str | None = None, account: str | None = None,
               approver: Approver | None = None) -> JobResult:
        self._require_accounts(via, account)
        jid, created = self._create(req, via, account)
        if not created:
            return self.job(jid, note="같은 요청이 이미 진행 중")
        return self.router.run(jid, approver)

    def submit_background(self, req: GenRequest, via: str | None, account: str | None,
                          wait_s: float | None = None) -> JobResult:
        self._require_accounts(via, account)
        with self._submit_lock:
            jid, created = self._create(req, via, account)
            if created:
                self.store.set_job(jid, status="running")
                # non-daemon: a closed MCP client does not kill an in-flight generation
                t = threading.Thread(target=self._bg, args=(jid,), daemon=False, name=f"gemflow-{jid[:8]}")
                self._threads[jid] = t
                t.start()
        if not created:
            t = self._threads.get(jid)
            if t is not None:
                t.join(wait_s if wait_s is not None else self.settings.mcp_wait_s)
            return self.job(jid, note="같은 요청이 이미 진행 중")
        t.join(wait_s if wait_s is not None else self.settings.mcp_wait_s)
        return self.job(jid)

    def _bg(self, jid: str) -> None:
        try:
            self.router.run(jid, None)
        except Exception as e:  # noqa: BLE001
            self.store.set_job(jid, status="failed", detail=f"내부 오류: {e}", exit_code=1)
        finally:
            self._threads.pop(jid, None)

    # ---- other operations -------------------------------------------------
    def approve(self, approval_id: str, method: str) -> JobResult:
        return self.router.approve(approval_id, method)

    def retry(self, jid: str, approver: Approver | None = None) -> JobResult:
        job = self.store.get_job(jid)
        if job is None:
            return JobResult(jid, "rejected", EXIT["usage"], detail="작업 없음")
        if job["status"] in ("running", "queued", "succeeded"):
            return self.job(job["id"], note=f"재시도 불가 상태: {job['status']}")
        if not self.store.requeue(job["id"]):
            return self.job(job["id"], note="이미 다른 곳에서 재시도 중이거나 상태가 바뀜")
        return self.router.run(job["id"], approver)

    def job(self, jid: str, note: str = "") -> JobResult:
        job = self.store.get_job(jid)
        if job is None:
            return JobResult(jid, "rejected", EXIT["usage"], detail="작업 없음")
        status = job["status"]
        approval = None
        if status == "needs_approval" and (a := self.store.latest_approval(job["id"])):
            from gemflow.domain import Estimate

            est = Estimate(a["usd_low"], a["usd_high"], a["model"], a["note"] or "")
            approval = _approval_info(a, est, [])
        code = job["exit_code"]
        if code is None:
            code = {"running": 4, "queued": 4, "needs_approval": 20}.get(status, 1)
        detail = " | ".join(x for x in (note, job["detail"] or "") if x)
        return JobResult(job["id"], status, code, files=json.loads(job["files"] or "[]"), text=job["text"],
                         route=job["route"], detail=detail, approval=approval,
                         attempts=self.store.attempts(job["id"]))

    def extract(self, image: str, prompt: str | None = None, layers: int | None = None, account: str | None = None,
                out_dir: str | None = None, pacer=None) -> dict:
        """Flow Image Extract: split one image into a background plate + transparent layers (Nano Banana 3)."""
        from datetime import datetime

        from gemflow import extract as ex
        from gemflow.gate import GateBusy, job_gate

        acct = account or (self.settings.accounts[0] if self.settings.accounts else None)
        if acct is None:
            raise NoAccountsError(NO_ACCOUNTS_HINT)
        folder = paths.ensure(Path(out_dir).expanduser() if out_dir else
                              self.settings.output_dir / "extract" / datetime.now().astimezone().strftime("%Y-%m-%d"))
        if pacer is None:
            from gemflow.providers.flow import flow_pace as pacer
        try:
            ex.decompose_prompt(prompt, layers)
            if not ex._UUID.match(image) and not Path(image).expanduser().is_file():
                raise ex.ExtractError(f"이미지를 찾을 수 없음: {image}")
            with job_gate(self.settings.gate_wait_s):
                pacer(acct, *self.settings.flow_submit_gap_s)
                with ex.AppletSession(self.settings, acct) as applet:
                    res = ex.extract(applet, image, folder, prompt=prompt, layers=layers, fetch=ex._fetch)
        except (ex.ExtractError, ValueError, GateBusy) as e:
            return {"status": "failed", "detail": str(e)}
        res["route"] = f"flow:{acct}"
        return res

    def upscale(self, media_id: str, scale: str = "2k", account: str | None = None,
                project: str | None = None) -> dict:
        """Flow image upscale (2k/4k) for a Flow-generated media id. Runs on the first account, under the job gate."""
        from gemflow.domain import Success
        from gemflow.gate import GateBusy, job_gate

        acct = account or (self.settings.accounts[0] if self.settings.accounts else None)
        if acct is None:
            raise NoAccountsError(NO_ACCOUNTS_HINT)
        prov = self.router.providers["flow"]
        out_dir = paths.ensure(self.settings.output_dir / "upscale")
        try:
            with job_gate(self.settings.gate_wait_s):
                out = prov.upscale(media_id, scale, acct, out_dir, project)
        except GateBusy as e:
            return {"status": "failed", "detail": f"{e} — 잠시 후 다시 시도"}
        if isinstance(out, Success):
            return {"status": "succeeded", "files": [str(f) for f in out.files], "route": f"flow:{acct}", **out.meta}
        from gemflow.router import _detail

        return {"status": "failed", "kind": type(out).__name__, "detail": _detail(out)}

    def jobs(self, limit: int = 20) -> list[dict]:
        keys = ("id", "kind", "status", "route", "created_at", "detail")
        return [{k: j[k] for k in keys} for j in self.store.list_jobs(limit)]

    def quota(self) -> dict:
        return {"exhausted_routes": self.store.quota_rows(active_only=True)}

    def spend(self) -> dict:
        return {"month_total_usd": round(self.store.month_spend(), 4), "recent": self.store.spend_rows(20)}

    def usage(self, days: int = 7) -> dict:
        from datetime import timedelta

        rows = self.store.usage_rows(self.store.clock() - timedelta(days=days))
        by: dict[str, dict] = {}
        totals = {"runs": 0, "failed": 0, "usd": 0.0, "flow_credits": 0.0}
        for r in rows:
            if r["status"] != "succeeded":
                totals["failed"] += 1
                continue
            e = by.setdefault(r["route"], {"route": r["route"], "billing": r["billing"], "runs": 0, "usd": 0.0,
                                           "flow_credits": 0.0, "kinds": {}})
            e["runs"] += 1
            e["usd"] = round(e["usd"] + (r["usd"] or 0), 6)
            e["flow_credits"] += r["flow_credits"] or 0
            e["kinds"][r["kind"]] = e["kinds"].get(r["kind"], 0) + 1
            totals["runs"] += 1
            totals["usd"] = round(totals["usd"] + (r["usd"] or 0), 6)
            totals["flow_credits"] += r["flow_credits"] or 0
        return {"days": days, "by_route": sorted(by.values(), key=lambda x: -x["runs"]), "totals": totals}

