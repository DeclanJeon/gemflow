from datetime import UTC, datetime, timedelta

import pytest

from tests.support import S
from gemflow.domain import (AuthRequired, Blocked, GenRequest, QuotaExhausted, Transient,
                            UiDrift)
from gemflow.router import Router
from gemflow.store import Store
from tests.fakes import FakeProvider


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 2, tzinfo=UTC)

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    s = S(output_dir=tmp_path / "out")
    s.metered["music"] = "lyria"  # explicit legacy config: approval tests still exercise the metered gate
    store = Store(tmp_path / "db", clock=clock)
    provs = {"gemini_web": FakeProvider("gemini_web"), "flow": FakeProvider("flow"),
             "flow_music": FakeProvider("flow_music", unsupported="Flow Music 로그인 필요"),
             "aistudio": FakeProvider("aistudio", billing="metered"),
             "lyria": FakeProvider("lyria", billing="metered", unsupported="GEMINI_API_KEY 없음")}  # no key = falls through to the Gemini app
    return Router(s, store, provs), store, provs, clock


def job(store, kind="music", prompt="p", via=None, account=None):
    return store.create_job(GenRequest(kind=kind, prompt=prompt), via, account)


def test_plan_provider_major_order(env):
    """config.toml `order` is the authority: one provider on every account before the next provider."""
    r, *_ = env
    music = [x.key for x in r.plan(GenRequest(kind="music", prompt="p"), None, None)]
    assert music == ["flow_music:alice", "flow_music:bob", "gemini_web:alice", "gemini_web:bob", "lyria"]
    image = [x.key for x in r.plan(GenRequest(kind="image", prompt="p"), None, None)]
    assert image == ["gemini_web:alice", "gemini_web:bob", "flow:alice", "flow:bob", "aistudio"]  # Gemini web first, Flow fallback
    assert [x.key for x in r.plan(GenRequest(kind="video", prompt="p"), None, None)][:2] == ["flow:alice", "flow:bob"]
    assert not any(x.provider == "gemini_web" for x in r.plan(GenRequest(kind="video", prompt="p"), None, None))
    assert [x.key for x in r.plan(GenRequest(kind="image", prompt="p"), "gemini_web", "bob")] == ["gemini_web:bob"]
    assert [x.key for x in r.plan(GenRequest(kind="image", prompt="p"), "flow", "bob")] == ["flow:bob"]
    assert [x.key for x in r.plan(GenRequest(kind="image", prompt="p"), "api", None)] == ["aistudio"]
    assert [x.key for x in r.plan(GenRequest(kind="music", prompt="p"), "flow_music", None)] == ["flow_music:alice", "flow_music:bob"]


def test_success_saves_artifacts(env):
    r, store, provs, _ = env
    res = r.run(job(store))
    assert res.status == "succeeded" and res.exit_code == 0 and res.route == "gemini_web:alice"
    assert res.files and res.files[0].endswith(".bin")
    assert store.get_job(res.job_id)["status"] == "succeeded"


def test_quota_falls_through_and_is_remembered(env):
    r, store, provs, clock = env
    provs["gemini_web"].outcomes = {"alice": [QuotaExhausted("limit")]}
    res = r.run(job(store))
    assert res.route == "gemini_web:bob"
    assert store.quota_blocked_until("gemini_web:alice:music") == clock.t + timedelta(hours=5)
    provs["gemini_web"].calls.clear()
    r.run(job(store, prompt="second"))
    assert provs["gemini_web"].calls == [("bob", "second")]


def test_drift_stops_no_fallthrough(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [UiDrift("selector")]}
    res = r.run(job(store))
    assert res.status == "failed" and res.exit_code == 23
    assert provs["gemini_web"].calls == [("alice", "p")] and provs["aistudio"].calls == []


def test_auth_required_exit3(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [AuthRequired("login")]}
    assert r.run(job(store)).exit_code == 3


def test_blocked_stops_with_wait_hint_and_is_not_persisted(env):
    r, store, provs, _ = env
    provs["flow"].outcomes = {"alice": [Blocked("waf")]}
    res = r.run(job(store, kind="video"))
    # Flow refused once: the job stops with a wait hint. No account ban is stored, no other account is tried.
    assert res.status == "failed" and res.exit_code == 10 and res.route == "flow:alice"
    assert "기다릴 것" in res.detail and "gemflow retry" in res.detail and provs["aistudio"].calls == []
    provs["flow"].calls.clear()
    again = r.run(job(store, kind="video", prompt="again"))
    assert provs["flow"].calls[0] == ("alice", "again")  # next job tries flow:alice again, nothing was skipped
    assert again.status == "succeeded"


@pytest.mark.parametrize("failure", [Blocked("waf"), UiDrift("selector"), Transient("net", retryable=False),
                                     AuthRequired("login"), QuotaExhausted("limit")])
def test_image_gemini_failure_falls_back_to_flow(env, failure):
    r, store, provs, _ = env
    r.settings.order["image"] = ["gemini_web", "flow"]  # independent of the defaults being migrated
    provs["gemini_web"].outcomes = {"alice": [failure], "bob": [failure]}
    res = r.run(job(store, kind="image"))
    assert res.status == "succeeded" and res.route == "flow:alice"
    assert provs["aistudio"].calls == []  # the metered API is never reached while a subscription route works


def test_image_flow_failure_still_falls_back_to_gemini_with_legacy_order(env):
    r, store, provs, _ = env
    r.settings.order["image"] = ["flow", "gemini_web"]
    provs["flow"].outcomes = {"alice": [UiDrift("selector")], "bob": [UiDrift("selector")]}
    res = r.run(job(store, kind="image"))
    assert res.status == "succeeded" and res.route == "gemini_web:alice"
    assert provs["aistudio"].calls == []


def test_image_soft_failure_tries_remaining_gemini_accounts_before_flow(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [AuthRequired("login")]}  # bob still succeeds
    res = r.run(job(store, kind="image"))
    assert res.status == "succeeded" and res.route == "gemini_web:bob"
    assert provs["flow"].calls == []


def test_flow_only_image_options_skip_gemini_and_start_on_flow(env):
    r, store, provs, _ = env
    provs["gemini_web"].unsupported_reason = lambda req: "Flow 전용 옵션" if req.transparent else None
    jid = store.create_job(GenRequest(kind="image", prompt="p", transparent=True), None, None)
    res = r.run(jid)
    assert res.status == "succeeded" and res.route == "flow:alice"
    assert provs["gemini_web"].calls == []


def test_image_fallback_skips_gemini_web_for_flow_only_options(env):
    r, store, provs, _ = env
    provs["gemini_web"].unsupported = "Gemini 웹은 투명 배경을 지원하지 않음"
    provs["flow"].outcomes = {"alice": [UiDrift("selector")]}
    res = r.run(job(store, kind="image"))
    assert provs["gemini_web"].calls == []
    assert res.exit_code == 23  # the original Flow failure is reported, not a vague "no route"


def test_video_flow_failure_never_falls_back(env):
    r, store, provs, _ = env
    provs["flow"].outcomes = {"alice": [UiDrift("selector")]}
    res = r.run(job(store, kind="video"))
    assert res.exit_code == 23 and provs["gemini_web"].calls == []


def test_content_refusal_does_not_fall_back(env):
    from gemflow.domain import ContentRefused
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [ContentRefused("policy")]}
    res = r.run(job(store, kind="image"))
    assert res.exit_code == 30 and provs["flow"].calls == []


def test_subscription_transient_retried_once(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [Transient("net"), "ok"]}
    assert r.run(job(store)).status == "succeeded"
    assert len(provs["gemini_web"].calls) == 2


def _exhaust(provs):
    provs["gemini_web"].outcomes = {"alice": [QuotaExhausted()], "bob": [QuotaExhausted()]}


def test_noninteractive_never_calls_metered(env):
    r, store, provs, _ = env
    provs["lyria"].unsupported = None  # API key present: Lyria is the first music route
    _exhaust(provs)
    res = r.run(job(store))
    assert res.status == "needs_approval" and res.exit_code == 20
    assert res.approval["estimate_usd"] == [0.08, 0.08] and res.approval["approval_id"]
    assert provs["lyria"].calls == []
    assert store.get_job(res.job_id)["status"] == "needs_approval"


def test_tty_approver_yes_calls_once_and_records_spend(env):
    r, store, provs, _ = env
    provs["lyria"].unsupported = None  # API key present: Lyria is the first music route
    _exhaust(provs)
    seen = []
    res = r.run(job(store), approver=lambda a: seen.append(a) or True)
    assert res.status == "succeeded" and res.route == "lyria"
    assert len(provs["lyria"].calls) == 1 and seen[0]["model"] == "lyria-model"
    assert abs(store.month_spend() - 0.08) < 1e-9
    assert store.get_approval(seen[0]["approval_id"])["method"] == "cli-tty"


def test_tty_approver_no_holds(env):
    r, store, provs, _ = env
    provs["lyria"].unsupported = None  # API key present: Lyria is the first music route
    _exhaust(provs)
    res = r.run(job(store), approver=lambda a: False)
    assert res.status == "held" and res.exit_code == 21 and provs["lyria"].calls == []


def test_approve_flow(env):
    r, store, provs, _ = env
    provs["lyria"].unsupported = None  # API key present: Lyria is the first music route
    _exhaust(provs)
    res = r.run(job(store))
    ok = r.approve(res.approval["approval_id"], "mcp")
    assert ok.status == "succeeded" and len(provs["lyria"].calls) == 1
    again = r.approve(res.approval["approval_id"], "mcp")
    assert again.status == "rejected" and len(provs["lyria"].calls) == 1


def test_approve_rejects_expired_and_mismatched(env, tmp_path):
    r, store, provs, clock = env
    provs["lyria"].unsupported = None  # API key present: Lyria is the first music route
    _exhaust(provs)
    res = r.run(job(store))
    clock.t += timedelta(minutes=16)
    exp = r.approve(res.approval["approval_id"], "mcp")
    assert exp.status == "rejected" and "만료" in exp.detail
    assert store.get_job(res.job_id)["status"] == "held"
    # mismatched: ref file content changes after approval
    ref = tmp_path / "r.png"
    ref.write_bytes(b"a")
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    store.clear_quota()
    jid = store.create_job(GenRequest(kind="music", prompt="q", refs=(str(ref),)), None, None)
    res2 = r.run(jid)
    ref.write_bytes(b"b")
    mm = r.approve(res2.approval["approval_id"], "mcp")
    assert mm.status == "rejected" and provs["lyria"].calls == []
    assert r.approve("nope", "mcp").status == "rejected"


def test_metered_transient_not_retried(env):
    r, store, provs, _ = env
    provs["lyria"].unsupported = None  # API key present: Lyria is the first music route
    _exhaust(provs)
    provs["lyria"].outcomes = {None: [Transient("timeout"), "ok"]}
    res = r.run(job(store), approver=lambda a: True)
    assert res.status == "failed" and res.exit_code == 40
    assert len(provs["lyria"].calls) == 1
    rows = store.spend_rows()
    assert rows[0]["status"] == "unknown"


def test_image_gemini_quota_goes_to_flow_before_api(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [QuotaExhausted()], "bob": [QuotaExhausted()]}
    res = r.run(job(store, kind="image"))
    assert res.status == "succeeded" and res.route == "flow:alice"
    assert provs["gemini_web"].calls == [("alice", "p"), ("bob", "p")]
    assert provs["aistudio"].calls == []


def test_image_all_subscription_exhausted_goes_to_api_approval(env):
    r, store, provs, _ = env
    provs["flow"].outcomes = {"alice": [QuotaExhausted()], "bob": [QuotaExhausted()]}
    provs["gemini_web"].outcomes = {"alice": [QuotaExhausted()], "bob": [QuotaExhausted()]}
    res = r.run(job(store, kind="image"))
    assert res.status == "needs_approval"
    assert provs["aistudio"].calls == []  # not called until the user approves


def test_via_without_metered_ends_held(env):
    r, store, provs, _ = env
    provs["flow"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    res = r.run(job(store, kind="image", via="flow"))
    assert res.status == "held" and res.exit_code == 21


def test_metered_unsupported_without_key(env):
    r, store, provs, _ = env
    _exhaust(provs)
    res = r.run(job(store))  # lyria is unsupported without a key by default in these fixtures
    assert res.status == "held" and res.exit_code == 21 and "GEMINI_API_KEY" in res.detail




def test_video_stops_on_a_flow_block_instead_of_leaving_flow(env):
    r, store, provs, _ = env
    r.settings.order["video"] = ["flow", "gemini_web"]
    provs["flow"].outcomes = {"alice": [Blocked("unusual activity")]}
    res = r.run(job(store, kind="video"))
    assert res.status == "failed" and provs["gemini_web"].calls == []


def test_video_is_flow_only_whatever_config_or_via_says(tmp_path):
    router = Router(S(accounts=["a"], order={"video": ["gemini_web", "aistudio", "flow"]}, metered={"video": "aistudio"}),
                    Store(tmp_path / "s.db"), {n: FakeProvider(n) for n in ("gemini_web", "flow", "aistudio")})
    req = GenRequest(kind="video", prompt="x")
    assert [r.provider for r in router.plan(req, None, None)] == ["flow"]
    assert [r.provider for r in router.plan(req, "flow", None)] == ["flow"]
    assert router.plan(req, "gemini_web", None) == [] and router.plan(req, "api", None) == []


def test_video_timeout_is_never_resubmitted(env):
    r, store, provs, _ = env
    provs["flow"].outcomes = {"alice": [Transient("timeout", retryable=False)]}
    res = r.run(job(store, kind="video"))
    assert res.status == "failed" and [c[0] for c in provs["flow"].calls] == ["alice"] and provs["gemini_web"].calls == []


def test_plain_multi_image_jobs_are_gemini_only_while_the_flow_agent_fallback_is_off(tmp_path):
    def routes(via=None, on=False, **kw):
        router = Router(S(accounts=["a"], order={"image": ["gemini_web", "flow"]}, flow_agent_fallback=on),
                        Store(tmp_path / "s.db"), {n: FakeProvider(n) for n in ("gemini_web", "flow")})
        return [r.provider for r in router.plan(GenRequest(kind="image", prompt="x", **kw), via, None)]

    assert routes(count=2) == routes(count=8) == ["gemini_web"]
    assert routes(count=2, on=True) == ["gemini_web", "flow"]
    assert routes(count=1) == ["gemini_web", "flow"]
    assert routes(count=2, model="nano2") == ["gemini_web", "flow"]  # direct /image, not the agent
    assert routes(via="flow", count=2) == ["flow"]  # asked for by name
