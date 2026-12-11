"""Resumable marketing asset campaign pipeline."""

from __future__ import annotations

import html
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from gemflow.domain import GenRequest
from gemflow.artifacts import copy_sidecar, load_sidecar
from gemflow.evaluate import REQUEST_FIELDS

Generator = Callable[[GenRequest], list[Path]]
_ID = re.compile(r"^[A-Za-z0-9_-]+$")


class CampaignError(RuntimeError):
    pass


class CampaignHeld(CampaignError):
    pass


@dataclass(frozen=True)
class Brand:
    name: str = ""
    tone: str = ""
    audience: str = ""
    colors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CampaignAsset:
    id: str
    type: str
    channel: str
    prompt: str
    copy: str = ""
    aspect: str | None = None
    duration: int | None = None
    clip: bool = False
    transparent: bool = False
    request: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CampaignSpec:
    title: str
    brand: Brand
    assets: list[CampaignAsset]
    lang: str = "ko"

    @classmethod
    def from_dict(cls, d: dict) -> CampaignSpec:
        if not isinstance(d, dict):
            raise ValueError("campaign spec은 JSON object여야 함")
        title = str(d.get("title") or "").strip()
        if not title:
            raise ValueError("campaign title이 비어 있음")
        raw_brand = d.get("brand") or {}
        brand = Brand(name=str(raw_brand.get("name") or ""), tone=str(raw_brand.get("tone") or ""),
                      audience=str(raw_brand.get("audience") or ""), colors=[str(x) for x in raw_brand.get("colors") or []])
        assets = [_asset(x) for x in d.get("assets") or []]
        if not assets:
            raise ValueError("campaign asset이 하나도 없음")
        if len({a.id for a in assets}) != len(assets):
            raise ValueError("asset id가 중복됨")
        spec = cls(title=title, brand=brand, assets=assets, lang=str(d.get("lang") or "ko"))
        for asset in assets:
            asset_request(spec, asset).validate()
        return spec

    def to_dict(self) -> dict:
        return asdict(self)


def _asset(d: dict) -> CampaignAsset:
    if not isinstance(d, dict):
        raise ValueError("asset은 object여야 함")
    aid = str(d.get("id") or "")
    if not _ID.match(aid):
        raise ValueError(f"asset id는 영문/숫자/_/-만 가능: {aid!r}")
    typ = str(d.get("type") or "")
    if typ not in {"image", "video", "music"}:
        raise ValueError(f"asset type은 image/video/music 중 하나: {typ!r}")
    prompt = str(d.get("prompt") or "").strip()
    if not prompt:
        raise ValueError(f"asset {aid}: prompt가 비어 있음")
    request = dict(d.get("request") or {})
    unknown = sorted(set(request) - REQUEST_FIELDS)
    if unknown:
        raise ValueError("알 수 없는 request 필드: " + ", ".join(unknown))
    return CampaignAsset(id=aid, type=typ, channel=str(d.get("channel") or "general"), prompt=prompt,
                         copy=str(d.get("copy") or ""), aspect=d.get("aspect"), duration=d.get("duration"),
                         clip=bool(d.get("clip", False)), transparent=bool(d.get("transparent", False)), request=request)


def plan_campaign(brief: str, channels: list[str] | None = None) -> CampaignSpec:
    brief = brief.strip()
    if not brief:
        raise ValueError("브리프가 비어 있음")
    ch = channels or ["instagram-feed", "instagram-reel", "background-music"]
    image_ch = next((x for x in ch if "feed" in x or "image" in x), ch[0])
    video_ch = next((x for x in ch if "reel" in x or "short" in x or "video" in x), ch[min(1, len(ch) - 1)])
    assets = [
        CampaignAsset("feed-1", "image", image_ch, f"{brief} — 핵심 제품/메시지를 보여 주는 영웅 이미지",
                      copy="핵심 카피를 여기에 쓰세요.", aspect="1:1"),
        CampaignAsset("reel-1", "video", video_ch, f"{brief} — 첫 2초에 시선을 잡는 짧은 세로 영상",
                      copy="릴스/쇼츠 카피를 여기에 쓰세요.", aspect="9:16", duration=8),
        CampaignAsset("bgm-1", "music", "background", f"{brief} — 브랜드 무드에 맞는 짧은 배경음악",
                      copy="", clip=True),
    ]
    return CampaignSpec(title=brief, brand=Brand(name="", tone="", audience="", colors=[]), assets=assets,
                        lang="ko" if re.search(r"[가-힣]", brief) else "en")


def asset_request(spec: CampaignSpec, asset: CampaignAsset) -> GenRequest:
    brand_bits = []
    if spec.brand.name:
        brand_bits.append(f"brand: {spec.brand.name}")
    if spec.brand.tone:
        brand_bits.append(f"tone: {spec.brand.tone}")
    if spec.brand.audience:
        brand_bits.append(f"audience: {spec.brand.audience}")
    if spec.brand.colors:
        brand_bits.append("palette: " + ", ".join(spec.brand.colors))
    context = "; ".join(brand_bits)
    prompt = asset.prompt.strip() + (f". {context}" if context else "") + f". Channel/format: {asset.channel}."
    kwargs = dict(asset.request)
    if asset.type == "image":
        kwargs.update({"aspect": asset.aspect or kwargs.get("aspect") or "1:1", "transparent": asset.transparent or bool(kwargs.get("transparent", False))})
    elif asset.type == "video":
        kwargs.update({"aspect": asset.aspect or kwargs.get("aspect") or "9:16", "duration": asset.duration or kwargs.get("duration") or 8})
    else:
        kwargs.update({"clip": asset.clip or bool(kwargs.get("clip", False))})
        kwargs.pop("aspect", None)
    if "refs" in kwargs:
        kwargs["refs"] = tuple(kwargs["refs"])
    if "characters" in kwargs:
        kwargs["characters"] = tuple(kwargs["characters"])
    return GenRequest(kind=asset.type, prompt=prompt, **kwargs)


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _copy_files(files: list[Path], dest_dir: Path) -> list[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for i, src in enumerate(files):
        src = Path(src)
        if not src.is_file():
            continue
        dest = dest_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve():
            dest = dest_dir / f"{i}-{src.name}"
        if dest.resolve() != src.resolve():
            shutil.copy2(src, dest)
        copy_sidecar(src, dest)
        copied.append(dest.name)
    return copied


def _provenance(files: list[str]) -> dict:
    sidecar = load_sidecar([Path(f) for f in files]) or {}
    return {k: sidecar[k] for k in ("route", "provider", "billing", "model", "cost_status") if sidecar.get(k) not in (None, "")}


def build_campaign(spec: CampaignSpec, out_dir: Path, generate: Generator, dry_run: bool = False) -> dict:
    if dry_run:
        return {"state": "dry-run", "total": len(spec.assets),
                "calls": [{"asset": a.id, "type": a.type, "channel": a.channel,
                           "request": asset_request(spec, a).to_json()} for a in spec.assets]}

    out_dir = Path(out_dir)
    assets_root = out_dir / "assets"
    assets_root.mkdir(parents=True, exist_ok=True)
    progress = {"state": "running", "total": len(spec.assets), "done": 0, "generated": 0, "skipped": 0,
                "detail": "", "assets": {}}
    records: dict[str, dict] = {}

    def tick(**kw) -> None:
        progress.update(kw)
        _write(out_dir / "progress.json", progress)

    tick()
    try:
        for asset in spec.assets:
            asset_dir = assets_root / asset.id
            done_file = asset_dir / ".done.json"
            media_files = sorted(p for p in asset_dir.iterdir()
                                 if p.is_file() and p.name != ".done.json" and p.suffix.lower() != ".json") if asset_dir.is_dir() else []
            if done_file.is_file() and media_files:
                files = [f"assets/{asset.id}/{p.name}" for p in media_files]
                records[asset.id] = {"asset": asset, "files": files, "skipped": True,
                                     "provenance": _provenance([asset_dir / p.name for p in media_files])}
                progress["assets"][asset.id] = {"status": "done", "skipped": True, "files": files}
                tick(done=progress["done"] + 1, skipped=progress["skipped"] + 1, detail=f"건너뜀(완료됨): {asset.id}")
                continue
            tick(detail=f"생성 중: {asset.id} ({asset.type})")
            try:
                generated = generate(asset_request(spec, asset))
            except CampaignHeld:
                progress["assets"][asset.id] = {"status": "held", "detail": "승인 또는 후속 확인 필요"}
                tick(state="held")
                raise
            except CampaignError as e:
                progress["assets"][asset.id] = {"status": "failed", "detail": str(e)}
                tick(state="failed")
                raise
            except Exception as e:  # noqa: BLE001
                err = CampaignError(f"{asset.id}: {e}")
                progress["assets"][asset.id] = {"status": "failed", "detail": str(err)}
                tick(state="failed")
                raise err from e
            if not generated:
                err = CampaignError(f"{asset.id}: 결과 파일 없음")
                progress["assets"][asset.id] = {"status": "failed", "detail": str(err)}
                tick(state="failed")
                raise err
            names = _copy_files([Path(f) for f in generated], asset_dir)
            if not names:
                err = CampaignError(f"{asset.id}: 결과 파일을 찾지 못함")
                progress["assets"][asset.id] = {"status": "failed", "detail": str(err)}
                tick(state="failed")
                raise err
            files = [f"assets/{asset.id}/{name}" for name in names]
            _write(done_file, {"id": asset.id, "type": asset.type, "files": files})
            records[asset.id] = {"asset": asset, "files": files,
                                 "provenance": _provenance([asset_dir / name for name in names])}
            progress["assets"][asset.id] = {"status": "done", "files": files}
            progress["generated"] += 1
            tick(done=progress["done"] + 1)
    except CampaignError:
        raise

    _write(out_dir / "spec.json", spec.to_dict())
    (out_dir / "index.html").write_text(render_contact_sheet(spec, records), encoding="utf-8")
    report = {"state": "done", "total": len(spec.assets), "generated": progress["generated"],
              "skipped": progress["skipped"],
              "assets": {k: {"type": v["asset"].type, "files": v["files"], "prompt": v["asset"].prompt,
                             "copy": v["asset"].copy, **v.get("provenance", {})}
                         for k, v in records.items()},
              "entry": "index.html"}
    _write(out_dir / "campaign-report.json", report)
    tick(state="done", detail="완료")
    return report


def render_contact_sheet(spec: CampaignSpec, records: dict[str, dict]) -> str:
    e = html.escape
    cards = []
    for asset in spec.assets:
        rec = records.get(asset.id)
        if not rec:
            continue
        media = []
        for f in rec["files"]:
            src = e(f)
            if asset.type == "image":
                media.append(f'<img src="{src}" alt="{e(asset.prompt)}" loading="lazy">')
            elif asset.type == "video":
                media.append(f'<video src="{src}" controls playsinline preload="metadata"></video>')
            else:
                media.append(f'<audio src="{src}" controls preload="metadata"></audio>')
        copy = f'<p class="copy">{e(asset.copy)}</p>' if asset.copy else ""
        cards.append(f'<section class="card"><div class="media">{"".join(media)}</div>'
                     f'<div class="meta"><b>{e(asset.id)}</b><span>{e(asset.type)} · {e(asset.channel)}</span>{copy}</div></section>')
    css = """
:root{color-scheme:light dark;--bg:#0d1117;--ink:#f2f4f8;--muted:#9aa4b2;--card:#171d27}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,'Noto Sans KR',sans-serif}
main{width:min(1120px,94vw);margin:0 auto;padding:4rem 0}h1{font-size:clamp(2rem,6vw,4rem);line-height:1.05;margin:0 0 2rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:1rem}.card{background:var(--card);border-radius:1.2rem;overflow:hidden}.media img,.media video{width:100%;display:block;aspect-ratio:1/1;object-fit:cover;background:#000}.media audio{width:100%;margin:2rem 0}.meta{padding:1rem}.meta span{display:block;color:var(--muted);font-size:.9rem;margin-top:.2rem}.copy{line-height:1.5}
@media (prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
"""
    return (f'<!doctype html><html lang="{e(spec.lang)}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(spec.title)}</title><style>{css}</style></head><body><main><h1>{e(spec.title)}</h1>'
            f'<div class="grid">{"".join(cards)}</div></main></body></html>\n')


def service_generator(svc, account: str | None = None) -> Generator:
    def gen(req: GenRequest) -> list[Path]:
        res = svc.submit(req, account=account)
        if res.status == "succeeded" and res.files:
            return [Path(f) for f in res.files]
        if res.status in {"needs_approval", "held", "running", "queued"}:
            raise CampaignHeld(res.detail or f"생성 보류: {res.status}")
        raise CampaignError(f"{res.status}: {res.detail}")

    return gen
