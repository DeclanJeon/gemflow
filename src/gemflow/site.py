"""Static landing-page orchestration pipeline."""

from __future__ import annotations

import html
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from gemflow.artifacts import copy_sidecar, load_sidecar
from gemflow.domain import GenRequest

Generator = Callable[[GenRequest], list[Path]]
_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
KINDS = {"hero", "cards", "cta", "text", "image"}


class SiteError(RuntimeError):
    pass


class SiteHeld(SiteError):
    pass


@dataclass(frozen=True)
class Theme:
    mode: str = "dark"
    accent: str = "#7c5cff"
    font: str = "system"


@dataclass(frozen=True)
class SiteSection:
    id: str
    kind: str
    heading: str = ""
    copy: str = ""
    image_prompt: str = ""
    cta: str = ""
    items: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class SiteSpec:
    title: str
    theme: Theme
    sections: list[SiteSection]
    lang: str = "ko"

    @classmethod
    def from_dict(cls, d: dict) -> SiteSpec:
        if not isinstance(d, dict):
            raise ValueError("site spec은 JSON object여야 함")
        title = str(d.get("title") or "").strip()
        if not title:
            raise ValueError("site title이 비어 있음")
        raw_theme = d.get("theme") or {}
        theme = Theme(mode=str(raw_theme.get("mode") or "dark"), accent=str(raw_theme.get("accent") or "#7c5cff"),
                      font=str(raw_theme.get("font") or "system"))
        if theme.mode not in {"dark", "light"}:
            raise ValueError("theme.mode는 dark/light만 가능")
        if not _COLOR.match(theme.accent):
            raise ValueError("theme.accent는 #RRGGBB 형식이어야 함")
        if theme.font not in {"system", "serif", "mono"}:
            raise ValueError("theme.font는 system/serif/mono만 가능")
        sections = [_section(x) for x in d.get("sections") or []]
        if not sections:
            raise ValueError("site section이 하나도 없음")
        if len({s.id for s in sections}) != len(sections):
            raise ValueError("section id가 중복됨")
        return cls(title=title, theme=theme, sections=sections, lang=str(d.get("lang") or "ko"))

    def to_dict(self) -> dict:
        return asdict(self)


def _section(d: dict) -> SiteSection:
    if not isinstance(d, dict):
        raise ValueError("section은 object여야 함")
    sid = str(d.get("id") or "")
    if not _ID.match(sid):
        raise ValueError(f"section id는 영문/숫자/_/-만 가능: {sid!r}")
    kind = str(d.get("kind") or "")
    if kind not in KINDS:
        raise ValueError(f"section kind는 {', '.join(sorted(KINDS))} 중 하나: {kind!r}")
    items = []
    for item in d.get("items") or []:
        if not isinstance(item, dict):
            raise ValueError(f"section {sid}: cards item은 object여야 함")
        items.append({"title": str(item.get("title") or ""), "body": str(item.get("body") or "")})
    return SiteSection(id=sid, kind=kind, heading=str(d.get("heading") or ""), copy=str(d.get("copy") or ""),
                       image_prompt=str(d.get("image_prompt") or ""), cta=str(d.get("cta") or ""), items=items)


def plan_site(brief: str, sections: int = 4) -> SiteSpec:
    brief = brief.strip()
    if not brief:
        raise ValueError("브리프가 비어 있음")
    n = max(3, min(int(sections), 6))
    middle_count = n - 2
    middle: list[SiteSection] = []
    for i in range(middle_count):
        if i == 0:
            middle.append(SiteSection("features", "cards", heading="핵심 기능", copy="",
                                      items=[{"title": "생성", "body": "핵심 에셋을 만듭니다."},
                                             {"title": "검수", "body": "품질과 비용을 확인합니다."},
                                             {"title": "조합", "body": "캠페인과 페이지로 묶습니다."}]))
        else:
            middle.append(SiteSection(f"story-{i + 1}", "text", heading=f"섹션 {i + 1}",
                                      copy="이 섹션의 설명을 여기에 쓰세요."))
    out = [SiteSection("hero", "hero", heading=brief, copy="히어로 카피를 여기에 쓰세요.",
                       image_prompt=f"{brief} — product/service hero visual, cinematic, uncluttered", cta="시작하기"),
           *middle,
           SiteSection("cta", "cta", heading="지금 시작", copy="행동 유도 문구를 여기에 쓰세요.", cta="시작하기")]
    return SiteSpec(title=brief, theme=Theme(), sections=out, lang="ko" if re.search(r"[가-힣]", brief) else "en")


def section_request(spec: SiteSpec, section: SiteSection) -> GenRequest | None:
    if not section.image_prompt.strip():
        return None
    prompt = (f"{section.image_prompt.strip()}. Visual style: {spec.theme.mode} interface-age editorial visual, "
              f"accent color {spec.theme.accent}, consistent premium lighting. Wide 16:9 composition. "
              "No text, letters, logos or watermarks.")
    return GenRequest(kind="image", prompt=prompt, aspect="16:9", count=1)


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build_site(spec: SiteSpec, out_dir: Path, generate: Generator, dry_run: bool = False) -> dict:
    image_sections = [s for s in spec.sections if s.image_prompt.strip()]
    if dry_run:
        calls = []
        for sec in image_sections:
            req = section_request(spec, sec)
            calls.append({"section": sec.id, "kind": sec.kind, "prompt": req.prompt if req else ""})
        return {"state": "dry-run", "total": len(calls), "calls": calls}

    out_dir = Path(out_dir)
    assets = out_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    progress = {"state": "running", "total": len(image_sections), "done": 0, "generated": 0, "skipped": 0,
                "detail": "", "sections": {}}
    section_assets: dict[str, str] = {}
    section_details: dict[str, dict] = {}

    def record(sec: SiteSection, rel: str) -> None:
        sidecar = load_sidecar([out_dir / rel]) or {}
        detail = {"file": rel, "prompt": sec.image_prompt}
        detail.update({k: sidecar[k] for k in ("route", "provider", "billing", "model", "cost_status")
                       if sidecar.get(k) not in (None, "")})
        section_details[sec.id] = detail

    def tick(**kw) -> None:
        progress.update(kw)
        _write(out_dir / "progress.json", progress)

    tick()
    try:
        for sec in image_sections:
            marker = assets / f"{sec.id}.done.json"
            existing = None
            if marker.is_file():
                try:
                    existing = json.loads(marker.read_text()).get("file")
                except json.JSONDecodeError:
                    existing = None
            if existing and (out_dir / existing).is_file():
                section_assets[sec.id] = existing
                record(sec, existing)
                progress["sections"][sec.id] = {"status": "done", "skipped": True, "file": existing}
                tick(done=progress["done"] + 1, skipped=progress["skipped"] + 1, detail=f"건너뜀(완료됨): {sec.id}")
                continue
            req = section_request(spec, sec)
            tick(detail=f"생성 중: {sec.id}")
            try:
                files = generate(req)
            except SiteHeld:
                progress["sections"][sec.id] = {"status": "held", "detail": "승인 또는 후속 확인 필요"}
                tick(state="held")
                raise
            except SiteError as e:
                progress["sections"][sec.id] = {"status": "failed", "detail": str(e)}
                tick(state="failed")
                raise
            except Exception as e:  # noqa: BLE001
                err = SiteError(f"{sec.id}: {e}")
                progress["sections"][sec.id] = {"status": "failed", "detail": str(err)}
                tick(state="failed")
                raise err from e
            if not files or not Path(files[0]).is_file():
                err = SiteError(f"{sec.id}: 결과 파일 없음")
                progress["sections"][sec.id] = {"status": "failed", "detail": str(err)}
                tick(state="failed")
                raise err
            src = Path(files[0])
            dest = assets / f"{sec.id}{src.suffix.lower() or '.png'}"
            if dest.resolve() != src.resolve():
                shutil.copy2(src, dest)
            copy_sidecar(src, dest)
            rel = f"assets/{dest.name}"
            _write(marker, {"id": sec.id, "file": rel})
            section_assets[sec.id] = rel
            record(sec, rel)
            progress["sections"][sec.id] = {"status": "done", "file": rel}
            progress["generated"] += 1
            tick(done=progress["done"] + 1)
    except SiteError:
        raise

    _write(out_dir / "spec.json", spec.to_dict())
    (out_dir / "index.html").write_text(render_site_html(spec, section_assets), encoding="utf-8")
    report = {"state": "done", "total": len(image_sections), "generated": progress["generated"],
              "skipped": progress["skipped"], "assets": section_assets, "sections": section_details,
              "entry": "index.html"}
    _write(out_dir / "build-report.json", report)
    tick(state="done", detail="완료")
    return report


def _font_family(font: str) -> str:
    return {"system": "system-ui,-apple-system,'Noto Sans KR',sans-serif", "serif": "Georgia,'Noto Serif KR',serif",
            "mono": "'SF Mono',monospace"}[font]


def render_site_html(spec: SiteSpec, section_assets: dict[str, str]) -> str:
    e = html.escape
    dark = spec.theme.mode == "dark"
    bg = "#090b10" if dark else "#f8fafc"
    ink = "#f7f8fb" if dark else "#101827"
    muted = "#9aa4b2" if dark else "#536074"
    card = "#121722" if dark else "#ffffff"
    css = f"""
:root{{--accent:{spec.theme.accent};--bg:{bg};--ink:{ink};--muted:{muted};--card:{card}}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:{_font_family(spec.theme.font)}}}
img{{max-width:100%;display:block}}.hero{{min-height:92vh;display:grid;place-items:center;position:relative;overflow:hidden;padding:8rem 5vw}}
.hero img{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.46}}.hero>div{{position:relative;max-width:980px;text-align:center}}
h1{{font-size:clamp(2.7rem,8vw,6.8rem);line-height:.98;margin:0 0 1rem}}h2{{font-size:clamp(1.8rem,4vw,3.2rem);margin:0 0 1rem}}p{{color:var(--muted);line-height:1.65;font-size:1.05rem}}
.button{{display:inline-block;margin-top:1.2rem;background:var(--accent);color:white;text-decoration:none;border-radius:999px;padding:.85rem 1.35rem;font-weight:700}}
section{{padding:5rem 5vw}}.wrap{{width:min(1120px,100%);margin:0 auto}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:1rem}}
.card{{background:var(--card);border:1px solid color-mix(in srgb,var(--muted),transparent 75%);border-radius:1.2rem;padding:1.2rem}}.card h3{{margin-top:0}}
.visual{{border-radius:1.4rem;box-shadow:0 20px 80px #0007}}.cta{{text-align:center;background:linear-gradient(135deg,color-mix(in srgb,var(--accent),transparent 82%),transparent)}}
@media (max-width:720px){{.hero{{min-height:78vh;padding:5rem 6vw}}section{{padding:3.5rem 6vw}}}}
@media (prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}*{{animation:none!important;transition:none!important}}}}
"""
    parts = []
    for sec in spec.sections:
        img = section_assets.get(sec.id)
        image_tag = f'<img class="visual" src="{e(img)}" alt="{e(sec.image_prompt)}" loading="lazy">' if img else ""
        cta = f'<a class="button" href="#cta">{e(sec.cta)}</a>' if sec.cta else ""
        if sec.kind == "hero":
            bgimg = f'<img src="{e(img)}" alt="" aria-hidden="true">' if img else ""
            parts.append(f'<section class="hero" id="{e(sec.id)}">{bgimg}<div><h1>{e(sec.heading or spec.title)}</h1>'
                         f'<p>{e(sec.copy)}</p>{cta}</div></section>')
        elif sec.kind == "cards":
            cards = "".join(f'<div class="card"><h3>{e(item["title"])}</h3><p>{e(item["body"])}</p></div>' for item in sec.items)
            parts.append(f'<section id="{e(sec.id)}"><div class="wrap"><h2>{e(sec.heading)}</h2><p>{e(sec.copy)}</p>'
                         f'<div class="grid">{cards}</div></div></section>')
        elif sec.kind == "cta":
            parts.append(f'<section class="cta" id="{e(sec.id)}"><div class="wrap"><h2>{e(sec.heading)}</h2><p>{e(sec.copy)}</p>{cta}</div></section>')
        else:
            parts.append(f'<section id="{e(sec.id)}"><div class="wrap"><h2>{e(sec.heading)}</h2><p>{e(sec.copy)}</p>{image_tag}</div></section>')
    return (f'<!doctype html><html lang="{e(spec.lang)}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(spec.title)}</title><style>{css}</style></head><body><main>{"".join(parts)}</main></body></html>\n')


def service_generator(svc, account: str | None = None) -> Generator:
    def gen(req: GenRequest) -> list[Path]:
        res = svc.submit(req, account=account)
        if res.status == "succeeded" and res.files:
            return [Path(f) for f in res.files]
        if res.status in {"needs_approval", "held", "running", "queued"}:
            raise SiteHeld(res.detail or f"생성 보류: {res.status}")
        raise SiteError(f"{res.status}: {res.detail}")

    return gen
