from gemflow import pricing
from gemflow.domain import GenRequest


def test_estimate_lyria():
    e = pricing.estimate("lyria-3.5", GenRequest(kind="music", prompt="x"))
    assert e.usd_high == 0.08 and e.usd_low == 0.08


def test_estimate_omni_10s_high():
    e = pricing.estimate("gemini-omni-1.2-flash", GenRequest(kind="video", prompt="x"))
    assert round(e.usd_high, 2) == 0.70


def test_estimate_image_count():
    e = pricing.estimate("gemini-3-pro-image", GenRequest(kind="image", prompt="x", count=2))
    assert round(e.usd_low, 3) == 0.268 and round(e.usd_high, 2) == 0.48


def test_estimate_nano_banana_3():
    e = pricing.estimate("gemini-nano-banana-3", GenRequest(kind="image", prompt="x"))
    assert e.usd_low == 0.0336 and e.usd_high == 0.113


def test_user_override(gemflow_home):
    (gemflow_home / "config").mkdir(parents=True)
    (gemflow_home / "config" / "pricing.toml").write_text('["lyria-3.5"]\nlow = 0.1\nhigh = 0.1\n')
    assert pricing.estimate("lyria-3.5", GenRequest(kind="music", prompt="x")).usd_high == 0.1
