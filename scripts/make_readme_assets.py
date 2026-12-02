#!/usr/bin/env python3
"""Regenerate README artwork: logo, banner, social preview and terminal screenshots.

Inputs : docs/assets/src/*.txt (real command output, home paths replaced by ~) and docs/assets/samples/*
Outputs: docs/assets/{logo.svg,logo.png,banner.png,social-preview.png} and docs/assets/screens/*.png
Run    : uv run python scripts/make_readme_assets.py     (needs system Chrome, like gemflow itself)
"""

from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs" / "assets"
SRC, SAMPLES, SCREENS = ASSETS / "src", ASSETS / "samples", ASSETS / "screens"

GRAD = ("#7c5cff", "#d946ef", "#ff8a3d")

LOGO_SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{GRAD[0]}"/><stop offset=".55" stop-color="{GRAD[1]}"/><stop offset="1" stop-color="{GRAD[2]}"/>
    </linearGradient>
  </defs>
  <rect width="128" height="128" rx="30" fill="url(#g)"/>
  <!-- sound bars flowing into a play head: music + video, one pipeline -->
  <g fill="#fff" opacity=".92">
    <rect x="22" y="58" width="8" height="26" rx="4"/>
    <rect x="35" y="46" width="8" height="50" rx="4"/>
    <rect x="48" y="38" width="8" height="66" rx="4"/>
  </g>
  <path d="M66 36 L106 64 L66 92 Z" fill="#fff"/>
  <!-- four-point spark: the Gemini subscription -->
  <path d="M100 18 l3.2 9.3 9.3 3.2-9.3 3.2-3.2 9.3-3.2-9.3-9.3-3.2 9.3-3.2z" fill="#fff"/>
</svg>"""

ICONS = {
    "music": '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/>',
    "video": '<rect x="2" y="5" width="15" height="14" rx="2"/><path d="M22 8l-5 3.5v1L22 16z"/>',
    "cli": '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
    "mcp": '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M8 7l3 9M16 7l-3 9M8.5 6h7"/>',
    "shield": '<path d="M12 2l8 3v6c0 5-3.5 9-8 11-4.5-2-8-6-8-11V5z"/><path d="M9 12l2 2 4-4"/>',
}


def icon(name: str, size: int = 18, color: str = "currentColor") -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')


def data_uri(p: Path) -> str:
    mime = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif"}[p.suffix[1:]]
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"


FONTS = "'NanumSquare Neo','Nanum Gothic','Noto Sans CJK KR',sans-serif"
MONO = "'JetBrains Mono','Nanum Gothic Coding','NanumGothicCoding','DejaVu Sans Mono',monospace"


def banner_html(width: int, height: int) -> str:
    duck, cloud, balloon = (data_uri(SAMPLES / n) for n in ("duck.jpg", "cloud.jpg", "balloon_frame.jpg"))
    wave = data_uri(SAMPLES / "waveform.png")
    chip = lambda ic, text: (f'<span class="chip">{icon(ic, 17)}{text}</span>')  # noqa: E731
    return f"""<!doctype html><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0}}
body{{width:{width}px;height:{height}px;overflow:hidden;font-family:{FONTS};color:#fff;
  background:radial-gradient(900px 500px at 88% 8%,rgba(217,70,239,.38),transparent 60%),
             radial-gradient(700px 480px at 6% 100%,rgba(56,189,248,.28),transparent 60%),
             linear-gradient(120deg,#090d1c 0%,#150f38 55%,#25104d 100%);position:relative}}
.grid{{position:absolute;inset:0;background-image:linear-gradient(rgba(255,255,255,.045) 1px,transparent 1px),
  linear-gradient(90deg,rgba(255,255,255,.045) 1px,transparent 1px);background-size:44px 44px;
  mask-image:radial-gradient(ellipse at 30% 50%,#000 20%,transparent 75%)}}
.left{{position:absolute;left:68px;top:0;bottom:0;display:flex;flex-direction:column;justify-content:center;width:690px}}
.brand{{display:flex;align-items:center;gap:22px}}
.logo{{width:96px;height:96px;border-radius:24px;box-shadow:0 14px 40px rgba(124,92,255,.5)}}
h1{{font-family:{MONO};font-weight:800;font-size:84px;letter-spacing:-2px;line-height:1;
  background:linear-gradient(90deg,#fff 0%,#e9d5ff 55%,#fdba74 100%);-webkit-background-clip:text;color:transparent}}
.tag{{margin-top:26px;font-size:27px;font-weight:700;line-height:1.35}}
.sub{{margin-top:10px;font-size:17px;color:#c4b5fd;font-family:{MONO}}}
.chips{{margin-top:26px;display:flex;gap:8px;flex-wrap:nowrap}}
.chip{{display:inline-flex;align-items:center;gap:7px;padding:7px 12px;border-radius:999px;font-size:14px;font-weight:700;white-space:nowrap;
  background:rgba(255,255,255,.09);border:1px solid rgba(255,255,255,.16);backdrop-filter:blur(6px)}}
.cards{{position:absolute;right:56px;top:0;bottom:0;width:470px}}
.card{{position:absolute;border-radius:18px;overflow:hidden;border:1px solid rgba(255,255,255,.22);
  box-shadow:0 22px 50px rgba(0,0,0,.5);background:#111}}
.card img{{width:100%;height:100%;object-fit:cover;display:block}}
.card .lbl{{position:absolute;left:10px;bottom:10px;display:flex;gap:6px;align-items:center;font-size:13px;font-weight:800;
  padding:5px 10px;border-radius:999px;background:rgba(0,0,0,.55);backdrop-filter:blur(6px)}}
.wave{{background:linear-gradient(135deg,#1e1b4b,#3b0764);display:flex;align-items:center;justify-content:center}}
.wave img{{width:92%;height:auto;object-fit:contain;opacity:.95}}
</style>
<div class="grid"></div>
<div class="left">
  <div class="brand"><img class="logo" src="data:image/svg+xml;base64,{base64.b64encode(LOGO_SVG.encode()).decode()}">
    <h1>gemflow</h1></div>
  <div class="tag">Gemini 구독 한도를 먼저 쓰는<br>음악 · 이미지 · 영상 생성기</div>
  <div class="sub">Gemini 웹 → Google Flow → AI Studio API <span style="color:#fdba74">(승인 후)</span></div>
  <div class="chips">{chip("music", "Music")}{chip("image", "Image")}{chip("video", "Video")}{chip("cli", "CLI")}{chip("mcp", "MCP")}{chip("shield", "승인 게이트")}</div>
</div>
<div class="cards">
  <div class="card" style="left:6px;top:{int(height*0.10)}px;width:200px;height:200px;transform:rotate(-6deg)"><img src="{duck}"><span class="lbl">{icon("image",14)}Image</span></div>
  <div class="card" style="left:226px;top:{int(height*0.06)}px;width:230px;height:150px;transform:rotate(4deg)"><img src="{balloon}"><span class="lbl">{icon("video",14)}Video</span></div>
  <div class="card wave" style="left:236px;top:{int(height*0.06)+176}px;width:220px;height:92px;transform:rotate(-2deg)"><img src="{wave}"><span class="lbl">{icon("music",14)}Music</span></div>
  <div class="card" style="left:66px;top:{int(height*0.10)+222}px;width:130px;height:130px;transform:rotate(7deg)"><img src="{cloud}"></div>
</div>"""


# ---------------------------------------------------------------- terminal screenshots
def highlight(line: str) -> str:
    s = html.escape(line)
    s = re.sub(r"^(\$) (gemflow)", r'<span class="p">\1</span> <span class="c">\2</span>', s)
    s = re.sub(r'(&quot;[^&]*?&quot;)(\s*:)', r'<span class="k">\1</span>\2', s)          # json keys
    s = re.sub(r':\s(&quot;.*?&quot;)', lambda m: ': <span class="s">' + m.group(1) + "</span>", s)
    s = re.sub(r"\[(succeeded)\]", r'<span class="ok">[\1]</span>', s)
    s = re.sub(r"\[(failed|held)\]", r'<span class="bad">[\1]</span>', s)
    s = re.sub(r'(&quot;(?:needs_approval)&quot;)', r'<span class="warn">\1</span>', s)
    s = re.sub(r"^(OK )", r'<span class="ok">\1</span>', s)
    s = re.sub(r"^(FAIL)", r'<span class="bad">\1</span>', s)
    s = re.sub(r"^(INFO)", r'<span class="info">\1</span>', s)
    s = re.sub(r"^(차단|소진)", r'<span class="warn">\1</span>', s)
    s = re.sub(r"(~/[^\s<]+)", r'<span class="path">\1</span>', s)
    return s


def terminal_html(title: str, body: str, width: int = 980) -> str:
    lines = body.rstrip("\n").split("\n")
    rows = "".join(f'<div class="l">{highlight(l) or "&nbsp;"}</div>' for l in lines)
    return f"""<!doctype html><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0}}
body{{background:transparent;padding:22px;width:{width + 44}px;font-family:{MONO}}}
.win{{width:{width}px;border-radius:14px;overflow:hidden;background:#0d1117;border:1px solid #30363d;
  box-shadow:0 18px 50px rgba(1,4,9,.55),0 0 0 1px rgba(124,92,255,.18)}}
.bar{{height:40px;background:linear-gradient(#1b2230,#151b26);display:flex;align-items:center;padding:0 16px;gap:8px;
  border-bottom:1px solid #30363d}}
.d{{width:12px;height:12px;border-radius:50%}}
.t{{margin-left:12px;color:#8b949e;font-size:13px;font-family:{FONTS}}}
.body{{padding:18px 22px 20px;font-size:14.5px;line-height:1.62;color:#e6edf3;white-space:pre-wrap;overflow-wrap:anywhere}}
.p{{color:#3fb950;font-weight:700}} .c{{color:#d2a8ff;font-weight:700}} .k{{color:#79c0ff}} .s{{color:#a5d6ff}}
.ok{{color:#3fb950;font-weight:700}} .bad{{color:#ff7b72;font-weight:700}} .warn{{color:#ffa657;font-weight:700}}
.info{{color:#58a6ff;font-weight:700}} .path{{color:#8b949e}}
</style><div class="win"><div class="bar"><span class="d" style="background:#ff5f56"></span><span class="d" style="background:#ffbd2e"></span>
<span class="d" style="background:#27c93f"></span><span class="t">{html.escape(title)}</span></div>
<div class="body">{rows}</div></div>"""


def read(name: str) -> str:
    return (SRC / f"{name}.txt").read_text()


def with_cmd(name: str, cmd: str) -> str:
    """Replace the recorded first line ('$ ...' without quotes) by a readable command line."""
    lines = read(name).split("\n")
    return "\n".join([f"$ {cmd}", *lines[1:]])


def screens() -> dict[str, tuple[str, str]]:
    approval = read("approval")
    return {
        "01-image": ("gemflow — 이미지", with_cmd("image", 'gemflow image "노란 고무 오리, 흰 배경의 미니멀 일러스트" --aspect 1:1')),
        "02-music": ("gemflow — 음악", with_cmd("music", 'gemflow music "비 오는 밤의 잔잔한 로파이 피아노, 가사 없음" --clip')),
        "03-flow-video": ("gemflow — Flow 영상", "$ gemflow video \"하늘색 배경에서 빨간 풍선이 천천히 떠오르는 애니메이션\" --duration 4 --aspect 16:9\n"
                          + read("show")),
        "04-approval": ("구독 한도 소진 → 비용 승인 요청 (호출·과금 없음)",
                        '$ gemflow music "비 오는 밤의 잔잔한 로파이 피아노" --via api --json\n' + approval),
        "05-status": ("gemflow — 사용량·한도·작업", "\n\n".join([read("usage"), read("quota"), read("jobs").replace("$ gemflow jobs -n 6", "$ gemflow jobs -n 6")])),
        "06-doctor": ("gemflow — 점검과 gflow 자동 업데이트", "\n\n".join([read("doctor").replace("\n", "\n", 1) if read("doctor").startswith("$") else "$ gemflow doctor\n" + read("doctor"),
                                                                    read("updater")])),
        "07-mcp": ("gemflow mcp — 에이전트가 쓰는 도구 9개", "$ gemflow mcp   # stdio MCP 서버, tools/list\n" + read("mcp")),
    }


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    SCREENS.mkdir(parents=True, exist_ok=True)
    (ASSETS / "logo.svg").write_text(LOGO_SVG)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)

        def shot(html_text: str, out: Path, w: int, h: int | None = None, scale: float = 2, transparent=False):
            page = browser.new_page(viewport={"width": w, "height": h or 800}, device_scale_factor=scale)
            page.set_content(html_text, wait_until="load")
            page.wait_for_timeout(250)
            if h is None:  # terminal window: crop to the window (+ room for its shadow), no empty canvas below
                box = page.locator(".win").bounding_box()
                pad = 22
                clip = {"x": max(0, box["x"] - pad), "y": max(0, box["y"] - pad),
                        "width": box["width"] + 2 * pad, "height": box["height"] + 2 * pad}
                page.screenshot(path=out, clip=clip, full_page=True, omit_background=transparent)
            else:
                page.screenshot(path=out, omit_background=transparent)
            page.close()

        shot(f'<body style="margin:0;background:transparent"><img src="data:image/svg+xml;base64,'
             f'{base64.b64encode(LOGO_SVG.encode()).decode()}" width="256" height="256">', ASSETS / "logo.png", 256, 256,
             transparent=True)
        shot(banner_html(1280, 420), ASSETS / "banner.png", 1280, 420)
        shot(banner_html(1280, 640), ASSETS / "social-preview.png", 1280, 640, scale=1)
        for name, (title, body) in screens().items():
            shot(terminal_html(title, body), SCREENS / f"{name}.png", 1024, None, transparent=True)
        browser.close()
    print(json.dumps(sorted(p.name for p in ASSETS.rglob("*.png")), ensure_ascii=False))


if __name__ == "__main__":
    main()
