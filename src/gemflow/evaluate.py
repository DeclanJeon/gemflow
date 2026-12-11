"""Deterministic generation regression evaluation."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from gemflow.alpha import report as alpha_report
from gemflow.artifacts import copy_sidecar, load_sidecar, sidecar_path
from gemflow.domain import KINDS, GenRequest
from gemflow.judge import JudgeConfig

_SAFE = re.compile(r"^[A-Za-z0-9_-]+$")
REQUEST_FIELDS = {
    "refs", "aspect", "count", "duration", "clip", "pro", "model", "ref_mode", "thinking", "project", "characters",
    "transparent",
}
MEDIA_EXPECT_KEYS = {"min_duration", "max_duration", "width", "height", "min_width", "min_height", "min_fps",
                     "sample_rate", "min_sample_rate"}
EXPECT_COMMON = {"min_files", "min_bytes", "extensions", "sidecar_required", "sidecar_keys"}
EXPECT_IMAGE = EXPECT_COMMON | {"width", "height", "min_width", "min_height", "aspect", "alpha_required", "min_transparent_pct"}
EXPECT_VIDEO = EXPECT_COMMON | MEDIA_EXPECT_KEYS
EXPECT_MUSIC = EXPECT_COMMON | {"min_duration", "max_duration", "sample_rate", "min_sample_rate"}



@runtime_checkable
class Judge(Protocol):
    def evaluate(self, *, kind: str, files: list[Path], prompt: str, expect: dict) -> dict: ...


class NotConfiguredJudge:
    def evaluate(self, *, kind: str, files: list[Path], prompt: str, expect: dict) -> dict:
        return {"status": "not_configured", "detail": "LLM judge는 아직 설정되지 않음"}


@dataclass(frozen=True)
class EvalCase:
    id: str
    kind: str
    prompt: str
    request: dict = field(default_factory=dict)
    expect: dict = field(default_factory=dict)


@dataclass(frozen=True)
class EvalVariant:
    name: str
    request: dict = field(default_factory=dict)


@dataclass(frozen=True)
class EvalSuite:
    name: str
    cases: list[EvalCase]
    variants: list[EvalVariant]
    judge: JudgeConfig = field(default_factory=JudgeConfig)

    @classmethod
    def from_dict(cls, d: dict) -> EvalSuite:
        if not isinstance(d, dict):
            raise ValueError("eval suite는 JSON object여야 함")
        name = str(d.get("name") or "").strip()
        if not name:
            raise ValueError("eval suite name이 비어 있음")
        cases = [_case(x) for x in d.get("cases") or []]
        variants = [_variant(x) for x in (d.get("variants") or [{"name": "base", "request": {}}])]
        if not cases:
            raise ValueError("cases가 하나도 없음")
        if len({c.id for c in cases}) != len(cases):
            raise ValueError("case id가 중복됨")
        if len({v.name for v in variants}) != len(variants):
            raise ValueError("variant name이 중복됨")
        for c in cases:
            merged = {**c.request}
            for v in variants:
                merged = {**c.request, **v.request}
                _check_request_keys(merged)
                GenRequest(kind=c.kind, prompt=c.prompt, **merged).validate()
        return cls(name=name, cases=cases, variants=variants, judge=JudgeConfig.from_mapping(d.get("judge")))

    def to_dict(self) -> dict:
        return {"name": self.name, "cases": [asdict(c) for c in self.cases], "variants": [asdict(v) for v in self.variants],
                "judge": self.judge.to_dict()}


def _safe_id(value: object, label: str) -> str:
    text = str(value or "")
    if not _SAFE.match(text):
        raise ValueError(f"{label} id/name은 영문/숫자/_/-만 가능: {text!r}")
    return text


def _check_request_keys(request: dict) -> None:
    unknown = sorted(set(request) - REQUEST_FIELDS)
    if unknown:
        raise ValueError("알 수 없는 request 필드: " + ", ".join(unknown))
    for key in ("refs", "characters"):
        if key in request:
            value = request[key]
            if not isinstance(value, (list, tuple)) or any(not isinstance(x, str) for x in value):
                raise ValueError(f"request.{key}는 문자열 배열이어야 함")
    for key in ("clip", "pro", "transparent"):
        if key in request and not isinstance(request[key], bool):
            raise ValueError(f"request.{key}는 boolean이어야 함")
    for key in ("count", "duration"):
        if key in request and (not isinstance(request[key], int) or isinstance(request[key], bool)):
            raise ValueError(f"request.{key}는 정수여야 함")
    for key in ("aspect", "model", "ref_mode", "thinking", "project"):
        if key in request and request[key] is not None and not isinstance(request[key], str):
            raise ValueError(f"request.{key}는 문자열이어야 함")


def _check_expect_keys(kind: str, expect: dict) -> None:
    allowed = {"image": EXPECT_IMAGE, "video": EXPECT_VIDEO, "music": EXPECT_MUSIC}[kind]
    unknown = sorted(set(expect) - allowed)
    if unknown:
        raise ValueError(f"알 수 없는 expect 필드({kind}): " + ", ".join(unknown))


def _case(d: dict) -> EvalCase:
    if not isinstance(d, dict):
        raise ValueError("case는 object여야 함")
    cid = _safe_id(d.get("id"), "case")
    kind = str(d.get("kind") or "")
    if kind not in KINDS:
        raise ValueError(f"지원하지 않는 case kind: {kind!r}")
    prompt = str(d.get("prompt") or "").strip()
    if not prompt:
        raise ValueError(f"case {cid}: prompt가 비어 있음")
    request = dict(d.get("request") or {})
    expect = dict(d.get("expect") or {})
    _check_request_keys(request)
    _check_expect_keys(kind, expect)
    return EvalCase(cid, kind, prompt, request, expect)


def _variant(d: dict) -> EvalVariant:
    if not isinstance(d, dict):
        raise ValueError("variant는 object여야 함")
    name = _safe_id(d.get("name"), "variant")
    request = dict(d.get("request") or {})
    _check_request_keys(request)
    return EvalVariant(name, request)


def load_suite(path: Path) -> EvalSuite:
    try:
        return EvalSuite.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"eval suite를 읽지 못함: {path}: {e}") from e


def merged_request(case: EvalCase, variant: EvalVariant) -> dict:
    return {**case.request, **variant.request}


def gen_request(case: EvalCase, variant: EvalVariant) -> GenRequest:
    request = dict(merged_request(case, variant))
    if "refs" in request:
        request["refs"] = tuple(request["refs"])
    if "characters" in request:
        request["characters"] = tuple(request["characters"])
    return GenRequest(kind=case.kind, prompt=case.prompt, **request)


def plan_matrix(suite: EvalSuite) -> list[dict]:
    rows = []
    for case in suite.cases:
        for variant in suite.variants:
            rows.append({"case_id": case.id, "variant": variant.name, "kind": case.kind, "prompt": case.prompt,
                         "request": merged_request(case, variant), "expect": dict(case.expect)})
    return rows


def _check(name: str, status: str, detail: str = "", **evidence) -> dict:
    return {"name": name, "status": status, "detail": detail, **({"evidence": evidence} if evidence else {})}


def _common_checks(files: list[Path], expect: dict, sidecar: dict | None) -> tuple[list[dict], list[Path]]:
    checks: list[dict] = []
    existing = [Path(f) for f in files if Path(f).is_file()]
    min_files = int(expect.get("min_files", 1))
    if len(existing) < min_files:
        checks.append(_check("files", "fail", f"파일 {len(existing)}개 — 최소 {min_files}개 필요", count=len(existing)))
    else:
        checks.append(_check("files", "pass", count=len(existing)))
    missing = [str(f) for f in files if not Path(f).is_file()]
    if missing:
        checks.append(_check("file_exists", "fail", "없는 파일: " + ", ".join(missing)))
    elif existing:
        sizes = [Path(f).stat().st_size for f in existing]
        min_bytes = int(expect.get("min_bytes", 1))
        bad = [str(f) for f, size in zip(existing, sizes, strict=True) if size < min_bytes]
        checks.append(_check("file_bytes", "fail" if bad else "pass", "크기 부족: " + ", ".join(bad) if bad else "",
                             sizes=sizes, min_bytes=min_bytes))
    if exts := expect.get("extensions"):
        allowed = {str(x).lower() for x in exts}
        bad = [str(f) for f in existing if Path(f).suffix.lower() not in allowed]
        checks.append(_check("extensions", "fail" if bad else "pass", "확장자 불일치: " + ", ".join(bad) if bad else "",
                             allowed=sorted(allowed)))
    if expect.get("sidecar_required") and sidecar is None:
        checks.append(_check("sidecar", "fail", "sidecar metadata 없음"))
    for key in expect.get("sidecar_keys") or []:
        ok = bool(sidecar and sidecar.get(key) not in (None, ""))
        checks.append(_check(f"sidecar.{key}", "pass" if ok else "fail", "" if ok else f"sidecar.{key} 없음",
                             value=(sidecar or {}).get(key)))
    return checks, existing


def _image_checks(path: Path, expect: dict) -> tuple[list[dict], dict]:
    checks: list[dict] = []
    evidence: dict = {}
    try:
        from PIL import Image

        with Image.open(path) as im:
            width, height = im.size
            evidence["width"], evidence["height"] = width, height
            for key, actual in (("width", width), ("height", height), ("min_width", width), ("min_height", height)):
                if key not in expect:
                    continue
                wanted = int(expect[key])
                ok = actual == wanted if key in {"width", "height"} else actual >= wanted
                checks.append(_check(key, "pass" if ok else "fail", f"actual={actual}, expected={wanted}"))
            if aspect := expect.get("aspect"):
                aw, ah = [float(x) for x in str(aspect).split(":", 1)]
                actual = width / max(1, height)
                wanted = aw / ah
                ok = abs(actual - wanted) / wanted <= 0.03
                checks.append(_check("aspect", "pass" if ok else "fail", f"actual={actual:.4f}, expected={wanted:.4f}"))
        if expect.get("alpha_required") or "min_transparent_pct" in expect:
            rep = alpha_report(path)
            evidence["alpha"] = {k: rep[k] for k in ("has_alpha", "transparent_pct", "semi_pct", "size")}
            if expect.get("alpha_required") and not rep["has_alpha"]:
                checks.append(_check("alpha_required", "fail", "알파 채널 없음"))
            elif expect.get("alpha_required"):
                checks.append(_check("alpha_required", "pass"))
            if "min_transparent_pct" in expect:
                wanted = float(expect["min_transparent_pct"])
                ok = rep["transparent_pct"] >= wanted
                checks.append(_check("min_transparent_pct", "pass" if ok else "fail",
                                     f"transparent={rep['transparent_pct']}%, min={wanted}%"))
    except Exception as e:  # noqa: BLE001
        checks.append(_check("image_metadata", "fail", f"이미지를 읽지 못함: {e}"))
    return checks, evidence


def _ffprobe(path: Path) -> dict | None:
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    proc = subprocess.run([exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                          capture_output=True, text=True, timeout=20, check=False)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "ffprobe failed")
    return json.loads(proc.stdout or "{}")


def _av_checks(kind: str, path: Path, expect: dict) -> tuple[list[dict], dict]:
    checks: list[dict] = []
    evidence: dict = {}
    if not any(k in expect for k in MEDIA_EXPECT_KEYS):
        return checks, evidence
    try:
        meta = _ffprobe(path)
    except Exception as e:  # noqa: BLE001
        checks.append(_check("media_metadata", "fail", str(e)))
        return checks, evidence
    if meta is None:
        checks.append(_check("ffprobe", "skipped", "ffprobe가 없어 길이/해상도 판정을 건너뜀"))
        return checks, evidence
    duration = float((meta.get("format") or {}).get("duration") or 0)
    evidence["duration"] = duration
    streams = meta.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    if video:
        evidence["width"], evidence["height"] = video.get("width"), video.get("height")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    try:
        if audio.get("sample_rate"):
            evidence["sample_rate"] = int(audio["sample_rate"])
    except (TypeError, ValueError):
        pass
    for key in ("sample_rate", "min_sample_rate"):
        if key not in expect:
            continue
        wanted = int(expect[key])
        actual = evidence.get("sample_rate")
        ok = actual == wanted if key == "sample_rate" else actual is not None and actual >= wanted
        checks.append(_check(key, "pass" if ok else "fail", f"sample_rate={actual}, expected={wanted}"))
    for key in ("min_duration", "max_duration"):
        if key not in expect:
            continue
        wanted = float(expect[key])
        ok = duration >= wanted if key == "min_duration" else duration <= wanted
        checks.append(_check(key, "pass" if ok else "fail", f"duration={duration:.3f}, expected={wanted}"))
    if kind == "video":
        for key, actual in (("width", video.get("width")), ("height", video.get("height")),
                            ("min_width", video.get("width") or 0), ("min_height", video.get("height") or 0)):
            if key not in expect:
                continue
            wanted = int(expect[key])
            ok = actual == wanted if key in {"width", "height"} else actual >= wanted
            checks.append(_check(key, "pass" if ok else "fail", f"actual={actual}, expected={wanted}"))
        fps = _fps(video)
        if fps is not None:
            evidence["fps"] = fps
        if "min_fps" in expect:
            wanted = float(expect["min_fps"])
            ok = fps is not None and fps >= wanted
            checks.append(_check("min_fps", "pass" if ok else "fail", f"fps={fps}, min={wanted}"))
    return checks, evidence


def evaluate_artifact(kind: str, files: list[Path], expect: dict, sidecar: dict | None = None) -> dict:
    expect = dict(expect or {})
    checks, existing = _common_checks([Path(f) for f in files], expect, sidecar)
    evidence: dict = {}
    if existing:
        first = existing[0]
        if kind == "image":
            media_checks, media_evidence = _image_checks(first, expect)
        elif kind in {"music", "video"}:
            media_checks, media_evidence = _av_checks(kind, first, expect)
        else:
            media_checks, media_evidence = [], {}
        checks.extend(media_checks)
        evidence.update(media_evidence)
    if any(c["status"] == "fail" for c in checks):
        status = "fail"
    elif any(c["status"] == "skipped" for c in checks):
        status = "skipped"
    else:
        status = "pass"
    return {"status": status, "checks": checks, "evidence": evidence}


def _fps(stream: dict) -> float | None:
    raw = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
    if not raw:
        return None
    try:
        num, den = str(raw).split("/", 1)
        return float(num) / float(den) if float(den) else None
    except (ValueError, ZeroDivisionError):
        try:
            return float(raw)
        except ValueError:
            return None


def _artifact_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() not in {".json", ".md"})


def _copy_outputs(files: list[str], dest_dir: Path) -> list[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for i, raw in enumerate(files):
        src = Path(raw)
        if not src.is_file():
            continue
        dest = dest_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve():
            dest = dest_dir / f"{i}-{src.name}"
        if dest.resolve() != src.resolve():
            shutil.copy2(src, dest)
        copy_sidecar(src, dest)
        copied.append(str(dest))
    return copied


def _write_reports(out_dir: Path, data: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"# eval report: {data['suite']}", "", "| case | variant | status | detail |", "|---|---|---|---|"]
    for row in data["rows"]:
        detail = str(row.get("detail") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {row['case_id']} | {row['variant']} | {row['status']} | {detail} |")
    lines += ["", "summary: " + ", ".join(f"{k}={v}" for k, v in sorted(data["summary"].items()))]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _apply_judge(res: dict, judge, *, kind: str, files: list[Path], prompt: str, expect: dict) -> dict:
    if judge is None or not files or res.get("status") in {"fail", "held", "planned"}:
        return res
    judged = judge.evaluate(kind=kind, files=files, prompt=prompt, expect=expect)
    out = dict(res)
    out["judge"] = judged
    checks = list(out.get("checks") or [])
    if judged.get("status") in {"pass", "fail"}:
        detail = judged.get("rationale") or judged.get("detail") or ""
        checks.append(_check("judge", judged["status"], detail, score=judged.get("score"),
                             passed=judged.get("passed"), model=judged.get("model")))
        if judged["status"] == "fail":
            out["status"] = "fail"
    elif judged.get("status") in {"error", "skipped", "not_configured"}:
        checks.append(_check("judge", "skipped", judged.get("detail") or judged.get("status"),
                             model=judged.get("model")))
    out["checks"] = checks
    return out


def run_suite(suite: EvalSuite, out_dir: Path, submitter=None, execute: bool = False,
              artifacts: Path | None = None, judge=None) -> dict:
    out_dir = Path(out_dir)
    rows: list[dict] = []
    mode = "artifacts" if artifacts is not None else "execute" if execute else "dry-run"
    if mode == "execute" and submitter is None:
        raise ValueError("execute=True에는 submitter가 필요")
    for plan in plan_matrix(suite):
        case = next(c for c in suite.cases if c.id == plan["case_id"])
        variant = next(v for v in suite.variants if v.name == plan["variant"])
        base = {"case_id": case.id, "variant": variant.name, "kind": case.kind, "prompt": case.prompt,
                "request": plan["request"]}
        if mode == "dry-run":
            rows.append({**base, "status": "planned", "detail": "생성하지 않음"})
            continue
        if mode == "artifacts":
            root = Path(artifacts) / case.id / variant.name
            files = _artifact_files(root)
            res = evaluate_artifact(case.kind, files, case.expect, load_sidecar(files))
            res = _apply_judge(res, judge, kind=case.kind, files=files, prompt=case.prompt, expect=case.expect)
            rows.append({**base, **res, "files": [str(f) for f in files],
                         "detail": _first_detail(res), "source": str(root)})
            continue
        result = submitter(gen_request(case, variant), case, variant)
        if result.get("status") != "succeeded":
            rows.append({**base, "status": "held", "detail": result.get("detail") or result.get("status"),
                         "job_id": result.get("job_id"), "route": result.get("route"), "files": []})
            continue
        files = _copy_outputs([str(f) for f in result.get("files") or []], out_dir / "cases" / case.id / variant.name)
        copied_paths = [Path(f) for f in files]
        res = evaluate_artifact(case.kind, copied_paths, case.expect, result.get("sidecar") or load_sidecar(copied_paths))
        res = _apply_judge(res, judge, kind=case.kind, files=copied_paths, prompt=case.prompt, expect=case.expect)
        rows.append({**base, **res, "files": files, "detail": _first_detail(res),
                     "job_id": result.get("job_id"), "route": result.get("route")})
    summary: dict[str, int] = {"pass": 0, "fail": 0, "held": 0, "skipped": 0, "planned": 0}
    for row in rows:
        summary[row["status"]] = summary.get(row["status"], 0) + 1
    state = "done" if mode != "dry-run" else "dry-run"
    judge_meta = {"status": "enabled", "model": getattr(getattr(judge, "config", None), "model", getattr(judge, "model", "custom"))} if judge is not None else {"status": "not_configured"}
    data = {"suite": suite.name, "state": state, "mode": mode, "judge": judge_meta,
            "created_at": datetime.now(UTC).isoformat(), "summary": summary, "rows": rows}
    _write_reports(out_dir, data)
    return data



def configured_judge(suite: EvalSuite, enabled: bool = False, model: str | None = None):
    """Construct the opt-in judge. Returns None unless the CLI/MCP or suite explicitly enables it."""
    if not enabled and not suite.judge.enabled:
        return None
    data = suite.judge.to_dict()
    data["enabled"] = True
    if model:
        data["model"] = model
    from gemflow.judge import GeminiJudge

    return GeminiJudge(JudgeConfig.from_mapping(data))


def service_submitter(svc, account: str | None = None):
    def submit(req: GenRequest, case: EvalCase, variant: EvalVariant) -> dict:
        res = svc.submit(req, account=account)
        return {"status": res.status, "files": list(res.files or []), "detail": res.detail,
                "route": res.route, "job_id": res.job_id,
                "sidecar": load_sidecar([Path(f) for f in res.files or []])}

    return submit

def _first_detail(res: dict) -> str:
    for check in res.get("checks") or []:
        if check["status"] in {"fail", "skipped"} and check.get("detail"):
            return check["detail"]
    return ""
