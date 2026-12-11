from gemflow.surface_adapters import available_adapters, pomelli_adapter, stitch_adapter


def test_pomelli_and_stitch_adapters_are_explicitly_fail_closed():
    for make, name in ((pomelli_adapter, "pomelli"), (stitch_adapter, "stitch")):
        adapter = make()
        assert adapter.name == name
        caps = adapter.capabilities()
        assert caps["automation"] == "unsupported"
        assert "공식 API" in caps["reason"] or "UI 계약" in caps["reason"]
        result = adapter.plan("AI 음악 앱 캠페인")
        assert result["status"] == "unsupported" and result["adapter"] == name
        assert "recon" in result["detail"] or "계약" in result["detail"]


def test_available_adapters_lists_only_declared_external_surfaces():
    assert sorted(available_adapters()) == ["pomelli", "stitch"]
