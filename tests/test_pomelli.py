import json
from pathlib import Path

import pytest

from gemflow.pomelli import (
    PomelliCampaignRequest,
    PomelliError,
    browser_contract,
    plan_campaign,
    run_campaign,
    validate_aspect,
)


def test_request_validation_rejects_empty_brief_and_bad_aspect():
    with pytest.raises(ValueError, match="brief"):
        PomelliCampaignRequest("  ").validate()
    with pytest.raises(ValueError, match="aspect"):
        PomelliCampaignRequest("AI music launch", aspect="bad").validate()
    assert validate_aspect("9:16") == "9:16"


def test_browser_contract_is_fail_closed_and_has_no_publish_or_share_actions():
    contract = browser_contract()
    assert contract["surface"] == "pomelli"
    assert contract["controls"]["brief_input"]["placeholder"] == "Describe the campaign you want to create"
    assert contract["controls"]["generate_brief"]["aria_label"] == "Generate Brief"
    forbidden = json.dumps(contract["controls"]).lower()
    for word in ["publish", "share", "instagram", "google ads"]:
        assert word not in forbidden


def test_plan_campaign_is_dry_run_and_does_not_execute():
    req = PomelliCampaignRequest("AI music app launch", aspect="1:1")
    plan = plan_campaign(req)
    assert plan["status"] == "dry-run"
    assert plan["surface"] == "pomelli"
    assert plan["execute_required"] is True
    assert plan["brief"] == "AI music app launch"


def test_run_campaign_without_execute_never_calls_runner(tmp_path):
    calls = []
    req = PomelliCampaignRequest("AI music app launch")
    result = run_campaign(req, tmp_path, runner=lambda *args: calls.append(args))
    assert result["status"] == "dry-run" and calls == []
    assert not (tmp_path / "pomelli-report.json").exists()


def test_run_campaign_execute_uses_runner_and_writes_report(tmp_path):
    req = PomelliCampaignRequest("AI music app launch", aspect="9:16", execute=True)

    def runner(request, out_dir):
        assert request.aspect == "9:16"
        return {"status": "succeeded", "campaign_title": "Launch", "detail": "brief captured"}

    result = run_campaign(req, tmp_path, runner=runner)
    assert result["status"] == "succeeded"
    report = json.loads((tmp_path / "pomelli-report.json").read_text())
    assert report["campaign_title"] == "Launch" and report["surface"] == "pomelli"


def test_run_campaign_runner_error_is_reported_not_raised(tmp_path):
    req = PomelliCampaignRequest("AI music app launch", execute=True)

    def runner(request, out_dir):
        raise PomelliError("UI contract mismatch")

    result = run_campaign(req, tmp_path, runner=runner)
    assert result["status"] == "error" and "UI contract" in result["detail"]


def test_browser_contract_uses_live_aspect_ratio_labels():
    actions = browser_contract()["actions"]
    assert actions["aspect_1_1"] == "Square (1:1)"
    assert actions["aspect_4_5"] == "Feed (4:5)"
    assert actions["aspect_9_16"] == "Story (9:16)"


def test_network_event_redacts_query_and_keeps_only_post_shape():
    from gemflow.pomelli import network_event

    assert network_event("POST", "https://labs.google.com/u/0/pomelli/api/generate?authuser=0&key=secret") == {
        "method": "POST", "host": "labs.google.com", "path": "/u/0/pomelli/api/generate",
    }
    assert network_event("GET", "https://labs.google.com/u/0/pomelli/?authuser=0") is None
    assert network_event("POST", "https://example.com/post?x=1") is None


def test_request_validation_rejects_aspect_not_present_in_live_campaign_menu():
    # Live recon 2026-12-11: the campaign composer exposes Story (9:16), Square (1:1),
    # and Feed (4:5); no Landscape/16:9 item exists. Fail fast instead of opening the browser.
    with pytest.raises(ValueError, match="aspect"):
        PomelliCampaignRequest("AI music launch", aspect="16:9").validate()


def test_network_response_event_adds_status_without_query_or_body():
    from gemflow.pomelli import network_response_event

    assert network_response_event("POST", "https://labs.google.com/u/0/pomelli/api/generate?authuser=0&key=secret", 500) == {
        "method": "POST", "host": "labs.google.com", "path": "/u/0/pomelli/api/generate", "status": 500,
    }
    assert network_response_event("GET", "https://labs.google.com/u/0/pomelli/?authuser=0", 200) is None


def test_campaign_phase_requires_visible_confirm_for_brief_review():
    from gemflow.pomelli import campaign_phase

    assert campaign_phase("Describe the campaign", "https://labs.google.com/u/0/pomelli/", "https://labs.google.com/u/0/pomelli/",
                          card_count=0, baseline_cards=0, confirm_visible=0, download_controls=0) == "generating_brief"
    assert campaign_phase("Campaign brief Confirm", "https://labs.google.com/u/0/pomelli/", "https://labs.google.com/u/0/pomelli/",
                          card_count=0, baseline_cards=0, confirm_visible=1, download_controls=0) == "brief_ready"
    assert campaign_phase("Creative", "https://labs.google.com/u/0/pomelli/", "https://labs.google.com/u/0/pomelli/",
                          card_count=0, baseline_cards=0, confirm_visible=0, download_controls=0) == "generating_brief"


def test_pomelli_pending_copy_detection_covers_live_progress_strings():
    from gemflow.pomelli import pomelli_pending_copy

    assert pomelli_pending_copy("This may take a few minutes")
    assert pomelli_pending_copy("Less than a minute left")
    assert pomelli_pending_copy("Almost there...")
    assert not pomelli_pending_copy("Here is a series of creatives to post for this campaign")


def test_campaign_phase_detects_post_confirm_creative_assets_conservatively():
    from gemflow.pomelli import campaign_phase

    base = "https://labs.google.com/u/0/pomelli/"
    campaign = "https://labs.google.com/u/0/pomelli/campaign/1"
    assert campaign_phase("Campaign Download", campaign, base,
                          card_count=2, baseline_cards=0, confirm_visible=0, download_controls=2,
                          confirm_clicked=True) == "creative_ready"
    assert campaign_phase("Campaign assets", campaign, base,
                          card_count=2, baseline_cards=0, confirm_visible=0, download_controls=0,
                          confirm_clicked=True, enabled_share_controls=1) == "creative_ready"
    assert campaign_phase("Campaign brief Add creative Almost there...", campaign, base,
                          card_count=2, baseline_cards=0, confirm_visible=0, download_controls=0,
                          confirm_clicked=True, enabled_share_controls=0, pending_copy=True) == "creative_pending"
    assert campaign_phase("Campaign brief Add creative", base, base,
                          card_count=0, baseline_cards=0, confirm_visible=1, download_controls=0,
                          confirm_clicked=True) == "creative_pending"
    assert campaign_phase("Campaign brief Add creative", base, base,
                          card_count=0, baseline_cards=0, confirm_visible=1, download_controls=0) == "brief_ready"


def test_timeout_after_submitted_post_is_pending_not_safely_retryable_error():
    from gemflow.pomelli import timeout_result_status

    assert timeout_result_status(submitted=True) == "pending"
    assert timeout_result_status(submitted=False) == "error"


def test_run_campaign_preserves_pending_runner_result_in_report(tmp_path):
    req = PomelliCampaignRequest("AI music app launch", execute=True)

    def runner(request, out_dir):
        return {"status": "pending", "url": "https://labs.google.com/u/0/pomelli/campaigns/test", "phase": "creative_pending"}

    result = run_campaign(req, tmp_path, runner=runner)
    report = json.loads((tmp_path / "pomelli-report.json").read_text())
    assert result["status"] == "pending"
    assert report["url"].endswith("/campaigns/test")


def test_generation_submission_detection_ignores_passive_log_posts():
    from gemflow.pomelli import generation_request_submitted

    passive = [{"path": "/log"}, {"path": "/csp/proto/abc"}]
    generated = passive + [{"path": "/$rpc/google.internal.labs.sage.v1.LabsSageService/GenerateCampaignIdeas"}]
    assert not generation_request_submitted(passive, baseline_count=0)
    assert generation_request_submitted(generated, baseline_count=0)
    assert not generation_request_submitted(generated, baseline_count=len(generated))
