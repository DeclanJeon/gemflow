from gemflow.surface_adapters import available_adapters, pomelli_adapter, stitch_adapter


def test_pomelli_adapter_is_explicitly_fail_closed():
    for make, name in ((pomelli_adapter, "pomelli"),):
        adapter = make()
        assert adapter.name == name
        caps = adapter.capabilities()
        assert caps["automation"] == "browser-contract"
        assert "공식 API" in caps["reason"] or "UI 계약" in caps["reason"]
        result = adapter.plan("AI 음악 앱 캠페인")
        assert result["status"] == "ready" and result["adapter"] == name
        assert "execute" in result["detail"] or "계약" in result["detail"]


def test_available_adapters_lists_only_declared_external_surfaces():
    assert sorted(available_adapters()) == ["pomelli", "stitch"]


def test_stitch_adapter_reports_official_api_surface():
    adapter = stitch_adapter()
    caps = adapter.capabilities()
    assert caps["automation"] == "official-api"
    assert "STITCH_API_KEY" in caps["reason"] or "MCP" in caps["reason"]
    planned = adapter.plan("AI music app")
    assert planned["status"] == "ready"
