"""Scroll-driven multi-plane (2.5D) parallax microsite on transparent image layers (needs a generator that returns real RGBA; the Gemini web agent returns JPEG, so builds report unsupported).

Follows Google's ``nano-banana-parallax`` workflow (plan the whole frame → scene plate → transparent mid/near layers
referencing the plate → alpha QA → site) but generates through Flow only: Nano Banana 3 makes true RGBA images from a
prompt, so no API key or per-call approval is involved.

    spec.json ──► scene plate (16:9, opaque) ──► mid layer + near layer (transparent, --ref = plate)
              ──► alpha QA (retry) ──► WebP ──► index.html (+ assets/, spec.json, build-report.json)

Builds are resumable: layers that already exist under ``assets/`` are skipped.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from gemflow import alpha
from gemflow.domain import GenRequest

PLANES = ("scene", "mid", "near")
_ID = re.compile(r"^[A-Za-z0-9_-]+$")
MIN_LAYER_TRANSPARENT_PCT = 25.0  # a mid/near layer is a cut-out: most of the frame must be empty

Generator = Callable[[GenRequest], list[Path]]


class ParallaxError(RuntimeError):
    pass


class ParallaxBlocked(ParallaxError):
    """Flow refused the submit (unusual activity). Wait, then run the same build again: it resumes."""


# ---- spec -----------------------------------------------------------------------------------
@dataclass
class Scene:
    id: str
    heading: str = ""
    copy: str = ""
    scene: str = ""
    mid: str = ""
    near: str = ""
    position: str = "left"  # where the copy sits: left | right | center | bottom


@dataclass
class Spec:
    title: str
    scenes: list[Scene]
    style_anchor: str = ""
    lang: str = "ko"

    @classmethod
    def from_dict(cls, d: dict) -> Spec:
        scenes = []
        for raw in d.get("scenes") or []:
            sc = Scene(id=str(raw.get("id", "")), heading=str(raw.get("heading", "")), copy=str(raw.get("copy", "")),
                       scene=str(raw.get("scene", "")), mid=str(raw.get("mid", "")), near=str(raw.get("near", "")),
                       position=str(raw.get("position") or "left"))
            if not _ID.match(sc.id or ""):
                raise ValueError(f"장면 id는 영문/숫자/_/-만 가능(파일 이름이 됨): {sc.id!r}")
            if not sc.scene.strip():
                raise ValueError(f"장면 {sc.id}: scene(배경 장면 설명)이 비어 있음")
            scenes.append(sc)
        if not scenes:
            raise ValueError("장면이 하나도 없음")
        if len({s.id for s in scenes}) != len(scenes):
            raise ValueError("장면 id가 중복됨")
        return cls(title=str(d.get("title") or "").strip() or "Parallax", scenes=scenes,
                   style_anchor=str(d.get("style_anchor") or "").strip(), lang=str(d.get("lang") or "ko"))

    def to_dict(self) -> dict:
        return asdict(self)

    def total_generations(self) -> int:
        return sum(1 + bool(s.mid.strip()) + bool(s.near.strip()) for s in self.scenes)


# ---- plan -----------------------------------------------------------------------------------
_FRAMINGS = ("centered symmetrical composition with an open sky or wall above", "diagonal counter-balance, subject low-left",
             "asymmetric right-weighted framing with open space on the left", "bottom-third cinema framing, wide horizon",
             "overhead aperture view looking through a frame", "macro study, shallow depth of field",
             "left-weighted framing with a leading line toward the right", "wide establishing shot with layered depth")
_POSITIONS = ("left", "right", "center", "bottom")


def plan(brief: str, scenes: int = 5, style: str = "") -> Spec:
    """A starting spec from a brief: cover + middle chapters + finale, three depth planes where it fits.

    The scene/mid/near sentences are deliberately generic scaffolding built around the brief: edit spec.json (or let a
    coding agent rewrite it) before spending generations.
    """
    brief = brief.strip()
    n = max(3, min(int(scenes), 8))
    style_anchor = style.strip() or "cohesive cinematic photographic look, one consistent palette and light direction"
    out: list[Scene] = []
    for i in range(n):
        role = "opening cover" if i == 0 else "closing finale" if i == n - 1 else f"story chapter {i}"
        framing = _FRAMINGS[i % len(_FRAMINGS)]
        two_planes = i not in (0,) and i % 3 == 0  # most chapters get three planes; a few intimate beats get two
        out.append(Scene(
            id=f"s{i + 1}",
            heading=brief if i == 0 else f"Chapter {i}" if i < n - 1 else "Finale",
            copy="" if i == 0 else f"장면 {i + 1} 문구를 여기에 쓰세요.",
            scene=f"{role} of: {brief}. {framing}. The main focal subject sits in the background; keep the foreground empty.",
            mid="" if two_planes else (f"a closer grounded object that belongs to '{brief}', bleeding off the bottom or side "
                                       "edge in an open counter-balance zone"),
            near=("overhanging foreground framing elements (leaves, eaves, architecture or props) along one or two outer "
                  "borders, close to the lens"),
            position=_POSITIONS[i % len(_POSITIONS)]))
    return Spec(title=brief, scenes=out, style_anchor=style_anchor, lang="ko" if re.search(r"[가-힣]", brief) else "en")


# ---- requests -------------------------------------------------------------------------------
_PLANE_DESC = {
    "mid": "mid-ground subject plane: a grounded closer element bled off the bottom or a side edge, placed in an open "
           "counter-balance zone",
    "near": "near-lens foreground frame: close framing elements 0.5-2 m from the lens along one or two outer borders (an "
            "aperture shell), partly out of focus",
}


def scene_request(spec: Spec, scene: Scene) -> GenRequest:
    separate = ", ".join(x for x in (scene.mid.strip(), scene.near.strip()) if x)
    prompt = (f"{spec.style_anchor} {scene.scene.strip()}. Wide 16:9 cinematic plate with a calm, low-detail open area "
              f"reserved for headline text ({scene.position}). No text, letters, logos or watermarks.")
    if separate:
        prompt += f" Leave these out of the plate; they are separate layers: {separate}."
    return GenRequest(kind="image", prompt=prompt, aspect="16:9", count=1)


def layer_request(spec: Spec, scene: Scene, plane: str, ref: Path) -> GenRequest:
    text = (scene.mid if plane == "mid" else scene.near).strip()
    prompt = (f"{spec.style_anchor} Using the reference image as the exact scene (same perspective, lighting, palette and "
              f"art style), generate ONLY this {_PLANE_DESC[plane]}: {text}. Everything else must be fully transparent. "
              "No text, letters or watermarks.")
    return GenRequest(kind="image", prompt=prompt, refs=(str(ref),), aspect="16:9", count=1, transparent=True)


# ---- build ----------------------------------------------------------------------------------
def _steps(spec: Spec) -> list[tuple[Scene, str]]:
    steps: list[tuple[Scene, str]] = []
    for sc in spec.scenes:
        steps.append((sc, "scene"))
        if sc.mid.strip():
            steps.append((sc, "mid"))
        if sc.near.strip():
            steps.append((sc, "near"))
    return steps


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def _to_webp(src: Path, dest: Path, has_alpha: bool) -> None:
    from PIL import Image

    with Image.open(src) as im:
        if has_alpha:
            im.convert("RGBA").save(dest, "WEBP", quality=90, method=4, alpha_quality=100)
        else:
            im.convert("RGB").save(dest, "WEBP", quality=85, method=4)


def build(spec: Spec, out_dir: Path, generate: Generator, *, retries: int = 2,
          min_transparent_pct: float = MIN_LAYER_TRANSPARENT_PCT, dry_run: bool = False,
          on_progress: Callable[[dict], None] | None = None) -> dict:
    steps = _steps(spec)
    if dry_run:
        calls = []
        for sc, plane in steps:
            req = scene_request(spec, sc) if plane == "scene" else layer_request(spec, sc, plane, Path(f".work/{sc.id}_scene.png"))
            calls.append({"scene": sc.id, "plane": plane, "transparent": req.transparent, "prompt": req.prompt})
        return {"state": "dry-run", "total": len(steps), "calls": calls}

    out_dir = Path(out_dir)
    assets, work = out_dir / "assets", out_dir / ".work"
    assets.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    progress = {"state": "running", "total": len(steps), "done": 0, "generated": 0, "skipped": 0, "detail": ""}
    layers: dict[str, dict] = {}
    warnings: list[str] = []

    def tick(**kw) -> None:
        progress.update(kw)
        _write(out_dir / "progress.json", progress)
        if on_progress:
            on_progress(dict(progress))

    tick()
    try:
        for sc, plane in steps:
            key = f"{sc.id}_{plane}"
            dest = assets / f"{key}.webp"
            plate_png = work / f"{sc.id}_scene.png"
            if dest.is_file():
                if plane == "scene" and not plate_png.is_file():
                    from PIL import Image

                    with Image.open(dest) as im:
                        im.convert("RGB").save(plate_png)
                layers[key] = {"file": f"assets/{key}.webp", "skipped": True}
                tick(done=progress["done"] + 1, skipped=progress["skipped"] + 1, detail=f"건너뜀(이미 있음): {key}")
                continue
            req = scene_request(spec, sc) if plane == "scene" else layer_request(spec, sc, plane, plate_png)
            last = ""
            for attempt in range(retries + 1):
                tick(detail=f"생성 중: {key} (시도 {attempt + 1}/{retries + 1})")
                try:
                    files = generate(req)
                except ParallaxBlocked:
                    raise
                except ParallaxError as e:
                    progress["generated"] += 1
                    last = str(e)
                    continue
                progress["generated"] += 1
                if not files:
                    last = "결과 파일 없음"
                    continue
                src = Path(files[0])
                if plane == "scene":
                    shutil.copy2(src, plate_png)
                    _to_webp(src, dest, has_alpha=False)
                    layers[key] = {"file": f"assets/{key}.webp"}
                    break
                rep = alpha.report(src)
                if rep["has_alpha"] and rep["transparent_pct"] >= min_transparent_pct:
                    _to_webp(src, dest, has_alpha=True)
                    layers[key] = {"file": f"assets/{key}.webp", "alpha": rep}
                    if rep["transparent_pct"] > 97:
                        warnings.append(f"{key}: 거의 비어 있음(투명 {rep['transparent_pct']}%)")
                    break
                last = (f"투명 영역 부족/알파 없음 (투명 {rep['transparent_pct']}%, 알파 {rep['has_alpha']}) — "
                        f"최소 {min_transparent_pct:g}% 필요")
            else:
                raise ParallaxError(f"{key}: {retries + 1}번 시도해도 통과하지 못함: {last}")
            tick(done=progress["done"] + 1)
    except ParallaxError as e:
        tick(state="failed", detail=str(e))
        raise

    _write(out_dir / "spec.json", spec.to_dict())
    (out_dir / "index.html").write_text(render_html(spec, _asset_map(spec, layers)), encoding="utf-8")
    report = {"state": "done", "total": len(steps), "generated": progress["generated"], "skipped": progress["skipped"],
              "layers": layers, "warnings": warnings, "entry": "index.html"}
    _write(out_dir / "build-report.json", report)
    tick(state="done", done=len(steps), detail="완료")
    return report


def _asset_map(spec: Spec, layers: dict[str, dict]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for sc in spec.scenes:
        out[sc.id] = {p: layers[f"{sc.id}_{p}"]["file"] for p in PLANES if f"{sc.id}_{p}" in layers}
    return out


# ---- html -----------------------------------------------------------------------------------
_CSS = """
:root{--ink:#fff;--bg:#05070a}
*{box-sizing:border-box;margin:0}
html{background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,"Noto Sans KR",sans-serif}
.chapter{position:relative;height:320vh}
.stage{position:sticky;top:0;height:100vh;overflow:hidden;background:#000}
.layer{position:absolute;inset:-8% 0;width:100%;height:116%;object-fit:cover;will-change:transform;pointer-events:none}
.copy{position:absolute;z-index:5;max-width:min(34rem,86vw);padding:0 clamp(1.2rem,5vw,4rem);opacity:0;transform:translateY(24px);transition:opacity .5s,transform .5s}
.copy.on{opacity:1;transform:none}
.copy h2{font-size:clamp(1.8rem,4.6vw,3.6rem);line-height:1.1;margin-bottom:.6rem;text-wrap:balance}
.copy p{font-size:clamp(1rem,1.7vw,1.25rem);line-height:1.6}
.pos-left{left:0;top:50%;translate:0 -50%}.pos-right{right:0;top:50%;translate:0 -50%;text-align:right}
.pos-center{left:50%;top:50%;translate:-50% -50%;text-align:center}.pos-bottom{left:50%;bottom:9vh;translate:-50% 0;text-align:center}
.copy::before{content:"";position:absolute;inset:-18% -10%;z-index:-1;background:radial-gradient(closest-side,rgba(0,0,0,.45),transparent)}
.cover-title{position:absolute;z-index:2;left:50%;top:44%;translate:-50% -50%;width:92vw;text-align:center;font-weight:800;
 font-size:clamp(3.2rem,min(11vw,18vh),11rem);line-height:.95;letter-spacing:-.02em;text-wrap:balance;pointer-events:none}
.hint{position:fixed;z-index:20;left:50%;bottom:2vh;translate:-50% 0;font-size:.85rem;opacity:.8;transition:opacity .4s}
.hint.off{opacity:0}
@media (prefers-reduced-motion:reduce){.chapter{height:auto}.stage{position:relative;height:100vh}.layer{inset:0;height:100%;transform:none!important}
 .copy{opacity:1;transform:none}.hint{display:none}}
"""

_JS = """
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const chapters = [...document.querySelectorAll('.chapter')];
const hint = document.querySelector('.hint');
let px = 0, py = 0, ticking = false;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
function frame() {
  ticking = false;
  const vh = innerHeight;
  for (const ch of chapters) {
    const r = ch.getBoundingClientRect();
    const p = clamp(-r.top / Math.max(1, r.height - vh), 0, 1);
    if (r.bottom < -vh || r.top > vh * 2) continue;
    for (const el of ch.querySelectorAll('[data-speed]')) {
      const s = parseFloat(el.dataset.speed);
      el.style.transform = `translate3d(${px * s * 24}px, ${-p * s * 22 + py * s * 14}vh, 0) scale(${1 + p * s * 0.05})`;
    }
    const t = ch.querySelector('.cover-title');
    if (t) { t.style.opacity = String(clamp(1 - p * 2.4, 0, 1)); t.style.transform = `translateY(${-p * 30}vh)`; }
    ch.querySelector('.copy')?.classList.toggle('on', p > 0.12 && p < 0.9);
  }
  if (hint) hint.classList.toggle('off', scrollY > 40);
}
function request() { if (!ticking) { ticking = true; requestAnimationFrame(frame); } }
if (!reduce) {
  addEventListener('scroll', request, { passive: true });
  addEventListener('resize', request);
  addEventListener('pointermove', e => { px = e.clientX / innerWidth - .5; py = e.clientY / innerHeight - .5; request(); });
  frame();
} else {
  document.querySelectorAll('.copy').forEach(c => c.classList.add('on'));
}
"""

_SPEED = {"scene": 0.4, "mid": 0.8, "near": 1.2}  # near drifts ~3x faster than the plate


def render_html(spec: Spec, assets: dict[str, dict[str, str]]) -> str:
    e = html.escape
    chapters = []
    for i, sc in enumerate(spec.scenes):
        layers = assets.get(sc.id, {})
        parts = []
        lazy = "" if i == 0 else 'loading="lazy" '
        if layers.get("scene"):
            parts.append(f'<img class="layer" data-speed="{_SPEED["scene"]}" src="{e(layers["scene"])}" alt="{e(sc.scene)}" '
                         f'{lazy}decoding="sync">')
        if i == 0:  # the giant title sits between the plate and the foreground layers: depth on frame one
            parts.append(f'<div class="cover-title" aria-hidden="true">{e(sc.heading or spec.title)}</div>')
        for plane in ("mid", "near"):
            if layers.get(plane):
                parts.append(f'<img class="layer" data-speed="{_SPEED[plane]}" src="{e(layers[plane])}" alt="" '
                             f'{lazy}decoding="sync">')
        if sc.copy.strip() or (i != 0 and sc.heading.strip()):
            h = f"<h2>{e(sc.heading)}</h2>" if sc.heading.strip() and i != 0 else ""
            p = f"<p>{e(sc.copy)}</p>" if sc.copy.strip() else ""
            parts.append(f'<div class="copy pos-{e(sc.position)}">{h}{p}</div>')
        h1 = f'<h1 class="sr" style="position:absolute;left:-9999px">{e(spec.title)}</h1>' if i == 0 else ""
        chapters.append(f'<section class="chapter" id="{e(sc.id)}" aria-label="{e(sc.heading or sc.id)}">{h1}'
                        f'<div class="stage">{"".join(parts)}</div></section>')
    return (f'<!doctype html>\n<html lang="{e(spec.lang)}">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            f'<title>{e(spec.title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n'
            f'<main>{"".join(chapters)}</main>\n<div class="hint" aria-hidden="true">scroll ↓</div>\n'
            f'<script>{_JS}</script>\n</body>\n</html>\n')


# ---- integration ------------------------------------------------------------------------------
def service_generator(svc, account: str | None = None) -> Generator:
    """Generate through gemflow's Gemini web route (job store, pacing). Never approves a paid API call."""
    from gemflow.router import EXIT

    def gen(req: GenRequest) -> list[Path]:
        res = svc.submit(req, via="gemini_web", account=account)
        if res.status == "succeeded" and res.files:
            return [Path(f) for f in res.files]
        if res.exit_code == EXIT["blocked"]:
            raise ParallaxBlocked(res.detail or "Gemini가 비정상 활동으로 거절")
        raise ParallaxError(f"{res.status}: {res.detail}")

    return gen


def start_background(spec: Spec, out_dir: Path, generate: Generator, **kw) -> threading.Thread:
    """Run a build in a daemon thread; poll ``progress.json`` in ``out_dir`` for state."""
    def run() -> None:
        try:
            build(spec, out_dir, generate, **kw)
        except ParallaxError:
            pass  # progress.json already holds state=failed and the reason

    t = threading.Thread(target=run, name=f"parallax-{Path(out_dir).name}", daemon=True)
    t.start()
    return t
