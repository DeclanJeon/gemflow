"""NotebookLM (Gemini Notebook) pipeline via the ``nlm`` CLI (notebooklm-mcp-cli).

``gemflow make "이 소재로 흑백만화 만들어줘"`` →  intent (comic + black-and-white focus) → notebook → sources →
studio artifact → wait → download. Every phase is persisted, so a 15-minute comic can be resumed after a crash
(``gemflow studio resume JOB``) and never re-created.

Only the ``nlm`` command-line contract is used (never its Python internals): they change release to release.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from gemflow import paths
from gemflow.config import Settings

KINDS = ("comic", "audio", "video", "slides", "infographic", "report", "quiz", "flashcards", "mindmap", "data-table")

EXT = {"comic": ".pdf", "audio": ".m4a", "video": ".mp4", "slides": ".pdf", "infographic": ".png",
       "report": ".md", "mindmap": ".json", "data-table": ".csv", "quiz": ".json", "flashcards": ".json"}
_DOWNLOAD = {"slides": "slide-deck", "mindmap": "mind-map"}  # nlm download subcommand names that differ
_PROGRESS = {"comic", "audio", "video", "slides", "infographic"}  # downloads that take --no-progress
_TIMEOUT_S = {"comic": 1500, "video": 1800, "audio": 1200, "slides": 900, "infographic": 900}
_DEFAULT_TIMEOUT_S = 600
LABELS = {"comic": "만화", "audio": "팟캐스트(오디오 개요)", "video": "영상 개요", "slides": "슬라이드",
          "infographic": "인포그래픽", "report": "보고서", "quiz": "퀴즈", "flashcards": "플래시카드",
          "mindmap": "마인드맵", "data-table": "데이터 표"}

BW_FOCUS = ("Strictly black-and-white (monochrome) manga: ink line art with screentone shading and bold panel "
            "composition, no color at all (black, white and gray only). 반드시 흑백 만화로, 색상 없이 먹선과 스크린톤만 사용.")

Runner = Callable[[list[str], float], tuple[int, str, str]]


def to_monochrome_pdf(src: Path, dest: Path, dpi: int = 150) -> Path:
    """Grayscale (high-contrast) copy of a PDF: guarantees 흑백 even when NotebookLM draws in color.

    Needs ``pdftoppm`` (poppler-utils) to rasterize the pages; Pillow writes the multi-page PDF.
    """
    import tempfile

    from PIL import Image, ImageOps

    exe = shutil.which("pdftoppm")
    if exe is None:
        raise RuntimeError("pdftoppm 없음 — `sudo apt install poppler-utils`")
    with tempfile.TemporaryDirectory(prefix="gemflow-bw-") as tmp:
        prefix = Path(tmp) / "p"
        p = subprocess.run([exe, "-r", str(dpi), "-gray", "-png", str(src), str(prefix)], capture_output=True, text=True,
                           check=False)
        pages = sorted(Path(tmp).glob("p*.png"))
        if p.returncode != 0 or not pages:
            raise RuntimeError(f"PDF 변환 실패: {p.stderr.strip()[:200]}")
        imgs = []
        for f in pages:
            with Image.open(f) as im:
                imgs.append(ImageOps.autocontrast(im.convert("L"), cutoff=1).convert("RGB"))
        imgs[0].save(dest, "PDF", save_all=True, append_images=imgs[1:], resolution=float(dpi))
    return Path(dest)


def subprocess_runner(argv: list[str], timeout: float) -> tuple[int, str, str]:
    exe = shutil.which(argv[0])
    if exe is None:
        return 127, "", "nlm 없음 — `uv tool install notebooklm-mcp-cli` 후 `nlm login`"
    try:
        p = subprocess.run([exe, *argv[1:]], capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    return p.returncode, p.stdout, p.stderr


# ---- intent ----------------------------------------------------------------------------
@dataclass
class Intent:
    kind: str
    options: dict = field(default_factory=dict)
    focus: str = ""


_RULES: list[tuple[str, re.Pattern]] = [
    ("comic", re.compile(r"만화|코믹|웹툰|manga|comic|cartoon strip", re.I)),
    ("audio", re.compile(r"팟캐스트|podcast|오디오\s*(개요|요약)?|audio overview|음성\s*요약", re.I)),
    ("mindmap", re.compile(r"마인드\s*맵|mind\s*map", re.I)),
    ("flashcards", re.compile(r"플래시\s*카드|암기\s*카드|flash\s*card", re.I)),
    ("quiz", re.compile(r"퀴즈|quiz", re.I)),
    ("infographic", re.compile(r"인포\s*그래픽|infographic", re.I)),
    ("slides", re.compile(r"슬라이드|발표\s*자료|\bppt\b|slide|\bdeck\b", re.I)),
    ("data-table", re.compile(r"데이터\s*(표|테이블)|표로\s*정리|data\s*table", re.I)),
    ("video", re.compile(r"(영상|비디오|동영상).{0,6}(요약|개요|설명)|(요약|개요|설명)\s*(영상|비디오)|video overview|explainer",
                         re.I)),
    ("report", re.compile(r"보고서|리포트|브리핑|스터디\s*가이드|블로그\s*(글|포스트)|report|briefing|study guide", re.I)),
]


def _has(pat: str, text: str) -> bool:
    return re.search(pat, text, re.I) is not None


def _defaults(kind: str) -> dict:
    return {
        "comic": {"style": "default", "length": "medium", "orientation": "landscape"},
        "audio": {"format": "deep_dive", "length": "default"},
        "video": {"format": "explainer", "style": "auto_select"},
        "slides": {"format": "detailed_deck", "length": "default"},
        "infographic": {"orientation": "landscape", "detail": "standard", "style": "auto_select"},
        "report": {"format": "Briefing Doc"},
        "quiz": {"count": 5, "difficulty": 2},
        "flashcards": {"difficulty": "medium"},
        "mindmap": {},
        "data-table": {},
    }[kind]


def options_from_text(kind: str, text: str) -> tuple[dict, str]:
    """Options (and a focus hint) that the sentence asks for; everything else keeps the nlm default."""
    o, focus = _defaults(kind), ""
    if kind == "comic":
        if _has(r"수채|watercolor", text):
            o["style"] = "watercolor"
        elif _has(r"귀여|카와이|kawaii", text):
            o["style"] = "kawaii"
        elif _has(r"판타지|fantasy", text):
            o["style"] = "fantasy"
        if _has(r"한\s*페이지|1\s*페이지|one\s*page", text):
            o["length"] = "one_page"
        elif _has(r"길게|긴 |long", text):
            o["length"] = "long"
        if _has(r"세로|portrait|웹툰", text):
            o["orientation"] = "portrait"
        if _has(r"흑백|monochrome|black\s*(and|&)\s*white|\bb&w\b|먹물|수묵", text):
            focus = BW_FOCUS
            o["bw"] = True  # NotebookLM ignores the focus prompt for color, so the PDF is also converted locally
    elif kind == "audio":
        o["format"] = ("debate" if _has(r"토론|debate", text) else "critique" if _has(r"비평|critique", text)
                       else "brief" if _has(r"요약본|brief", text) else "deep_dive")
        o["length"] = "short" if _has(r"짧|short", text) else "long" if _has(r"길|long", text) else "default"
    elif kind == "video":
        for pat, style in ((r"애니|anime", "anime"), (r"카와이|kawaii", "kawaii"), (r"수채|watercolor", "watercolor"),
                           (r"화이트\s*보드|whiteboard", "whiteboard")):
            if _has(pat, text):
                o["style"] = style
                break
        if _has(r"시네마|cinematic", text):
            o["format"] = "cinematic"
        elif _has(r"브리프|brief", text):
            o["format"] = "brief"
    elif kind == "slides":
        if _has(r"발표자|presenter", text):
            o["format"] = "presenter_slides"
        if _has(r"짧|short", text):
            o["length"] = "short"
    elif kind == "infographic":
        if _has(r"세로|portrait", text):
            o["orientation"] = "portrait"
        elif _has(r"정사각|square", text):
            o["orientation"] = "square"
        if _has(r"간단|concise", text):
            o["detail"] = "concise"
        elif _has(r"자세|detailed", text):
            o["detail"] = "detailed"
        if _has(r"스케치\s*노트|sketch", text):
            o["style"] = "sketch_note"
    elif kind == "report":
        o["format"] = ("Study Guide" if _has(r"스터디|study guide", text)
                       else "Blog Post" if _has(r"블로그|blog", text) else "Briefing Doc")
    elif kind == "quiz":
        if m := re.search(r"(\d+)\s*(문제|개|questions?)", text, re.I):
            o["count"] = max(1, min(int(m.group(1)), 50))
        if _has(r"어려|hard", text):
            o["difficulty"] = 4
    elif kind == "flashcards":
        o["difficulty"] = "hard" if _has(r"어려|hard", text) else "easy" if _has(r"쉬운|easy", text) else "medium"
    return o, focus


def parse_intent(text: str) -> Intent | None:
    for kind, pat in _RULES:
        if pat.search(text):
            options, focus = options_from_text(kind, text)
            return Intent(kind, options, focus)
    return None


# ---- request ----------------------------------------------------------------------------
@dataclass
class StudioRequest:
    kind: str
    title: str = ""
    texts: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    youtube: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    notebook_id: str | None = None
    focus: str = ""
    options: dict = field(default_factory=dict)
    language: str = "ko"

    def has_sources(self) -> bool:
        return bool(self.texts or self.urls or self.youtube or self.files)


def request_from_text(text: str, *, kind: str | None = None, texts=(), urls=(), youtube=(), files=(),
                      notebook_id: str | None = None, title: str = "", language: str | None = None,
                      ) -> tuple[StudioRequest, str]:
    """Turn a natural-language request (+ sources) into a StudioRequest. Returns (request, note)."""
    intent = parse_intent(text)
    if kind is None:
        if intent is None:
            raise ValueError("만들 산출물을 알 수 없음. 지원: " + ", ".join(f"{LABELS[k]}({k})" for k in KINDS))
        chosen, options, focus = intent.kind, intent.options, intent.focus
    else:
        if kind not in KINDS:
            raise ValueError(f"지원하지 않는 종류: {kind} (가능: {', '.join(KINDS)})")
        chosen = kind
        options, focus = options_from_text(kind, text)
    req = StudioRequest(kind=chosen, title=title, texts=list(texts), urls=list(urls), youtube=list(youtube),
                        files=list(files), notebook_id=notebook_id, focus=focus, options=options,
                        language=language or ("ko" if re.search(r"[가-힣]", text) else "en"))
    note = ""
    if not req.has_sources() and not notebook_id:
        req.texts = [text]
        note = "소스가 없어 요청문을 소스로 사용함 — 자료를 주려면 --text/--url/--youtube/--file/--notebook을 지정하세요."
    return req, note


# ---- nlm argv ---------------------------------------------------------------------------
def _opt(argv: list[str], flag: str, value) -> None:
    if value not in (None, ""):
        argv += [flag, str(value)]


def create_argv(kind: str, notebook_id: str, options: dict, focus: str, language: str) -> list[str]:
    if kind == "data-table":
        argv = ["nlm", "data-table", "create", notebook_id, focus or "핵심 내용을 표로 정리"]
        _opt(argv, "--language", language)
        return argv + ["--confirm", "--json"]
    argv = ["nlm", kind, "create", notebook_id]
    o = options
    if kind == "comic":
        _opt(argv, "--style", o.get("style")); _opt(argv, "--length", o.get("length"))
        _opt(argv, "--orientation", o.get("orientation")); _opt(argv, "--language", language)
        _opt(argv, "--focus", focus)
    elif kind == "audio":
        _opt(argv, "--format", o.get("format")); _opt(argv, "--length", o.get("length"))
        _opt(argv, "--language", language); _opt(argv, "--focus", focus)
    elif kind == "video":
        _opt(argv, "--format", o.get("format")); _opt(argv, "--style", o.get("style"))
        _opt(argv, "--language", language); _opt(argv, "--focus", focus)
    elif kind == "slides":
        _opt(argv, "--format", o.get("format")); _opt(argv, "--length", o.get("length"))
        _opt(argv, "--language", language); _opt(argv, "--focus", focus)
    elif kind == "infographic":
        _opt(argv, "--orientation", o.get("orientation")); _opt(argv, "--detail", o.get("detail"))
        _opt(argv, "--style", o.get("style")); _opt(argv, "--language", language); _opt(argv, "--focus", focus)
    elif kind == "report":
        if focus:
            argv += ["--format", "Create Your Own", "--prompt", focus]
        else:
            _opt(argv, "--format", o.get("format"))
        _opt(argv, "--language", language)
    elif kind == "quiz":
        _opt(argv, "--count", o.get("count")); _opt(argv, "--difficulty", o.get("difficulty"))
        _opt(argv, "--focus", focus)
    elif kind == "flashcards":
        _opt(argv, "--difficulty", o.get("difficulty")); _opt(argv, "--focus", focus)
    elif kind == "mindmap":
        _opt(argv, "--title", o.get("title"))
    return argv + ["--confirm", "--json"]


def download_argv(kind: str, notebook_id: str, artifact_id: str | None, out: Path) -> list[str]:
    argv = ["nlm", "download", _DOWNLOAD.get(kind, kind), notebook_id, "--output", str(out)]
    if artifact_id:
        argv += ["--id", artifact_id]
    if kind in _PROGRESS:
        argv.append("--no-progress")
    if kind in ("quiz", "flashcards"):
        argv += ["--format", "json"]
    return argv


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _find_id(stdout: str, *keys: str) -> str | None:
    try:
        data = json.loads(stdout)
        for k in keys:
            if isinstance(data, dict) and data.get(k):
                return str(data[k])
    except (ValueError, TypeError):
        pass
    m = _UUID.search(stdout or "")
    return m.group(0) if m else None


def _norm_type(t: str) -> str:
    return (t or "").lower().replace("_", "").replace("-", "")


# ---- the pipeline --------------------------------------------------------------------------
class Studio:
    def __init__(self, settings: Settings, runner: Runner = subprocess_runner, state_dir: Path | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 monochrome: Callable[[Path, Path], Path] | None = None) -> None:
        self.monochrome = monochrome or to_monochrome_pdf
        self.settings = settings
        self.runner = runner
        self.state_dir = state_dir or paths.ensure(paths.state_dir() / "studio")
        self.sleep = sleep

    # -- state -------------------------------------------------------------------------------
    def _path(self, jid: str) -> Path:
        return self.state_dir / f"{jid}.json"

    def get(self, jid: str) -> dict:
        p = self._path(jid)
        if not p.is_file():
            raise KeyError(f"작업 없음: {jid}")
        return json.loads(p.read_text())

    def _save(self, job: dict) -> dict:
        job["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._path(job["id"]).write_text(json.dumps(job, ensure_ascii=False, indent=2))
        return job

    def list_jobs(self, limit: int = 20) -> list[dict]:
        jobs = [json.loads(p.read_text()) for p in sorted(self.state_dir.glob("*.json"),
                                                          key=lambda p: p.stat().st_mtime, reverse=True)[:limit]]
        keys = ("id", "kind", "phase", "status", "notebook_id", "files", "detail", "updated_at")
        return [{k: j.get(k) for k in keys} for j in jobs]

    def start(self, req: StudioRequest) -> dict:
        if req.kind not in KINDS:
            raise ValueError(f"지원하지 않는 종류: {req.kind}")
        job = {"id": uuid.uuid4().hex[:16], "request": asdict(req), "phase": "new", "status": "running",
               "notebook_id": req.notebook_id, "artifact_id": None, "files": [], "detail": "",
               "created_at": datetime.now().isoformat(timespec="seconds"), "started_at": time.time()}
        return self._save(job)

    # -- steps -------------------------------------------------------------------------------
    def _nlm(self, argv: list[str], timeout: float = 300) -> tuple[int, str, str]:
        return self.runner(argv, timeout)

    def _fail(self, job: dict, detail: str) -> dict:
        job.update(status="failed", detail=detail[:600])
        return self._save(job)

    def _usage_left(self) -> tuple[float | None, str]:
        code, out, _ = self._nlm(["nlm", "usage", "--json"], 60)
        if code != 0:
            return None, ""
        try:
            wins = json.loads(out).get("windows", [])
        except (ValueError, AttributeError):
            return None, ""
        if not wins:
            return None, ""
        low = min(wins, key=lambda w: w.get("percent_remaining", 100))
        return float(low.get("percent_remaining", 100)), str(low.get("resets_at", ""))

    def advance(self, jid: str) -> dict:
        """Do the next unit of work for a job and persist it. Safe to call repeatedly / after a crash."""
        job = self.get(jid)
        if job["status"] != "running":
            return job
        req = StudioRequest(**job["request"])
        phase = job["phase"]
        if phase == "new":
            left, reset = self._usage_left()
            if left is not None and left <= 0:
                return self._fail(job, f"NotebookLM 사용량 소진 — {reset} 이후 다시 시도 (`gemflow studio resume {jid}`)")
            job["phase"] = phase = "notebook"
            self._save(job)
        if phase == "notebook":
            if not job["notebook_id"]:
                title = (req.title or (req.texts[0][:40] if req.texts else "") or LABELS[req.kind]).strip() or "gemflow"
                code, out, err = self._nlm(["nlm", "notebook", "create", title, "--json"], 120)
                nid = _find_id(out, "id", "notebook_id") if code == 0 else None
                if not nid:
                    return self._fail(job, f"노트북 생성 실패: {(err or out).strip()[:300]}")
                job["notebook_id"] = nid
            job["phase"] = phase = "sources"
            self._save(job)
        if phase == "sources":
            nid = job["notebook_id"]
            adds: list[list[str]] = []
            for i, t in enumerate(req.texts, 1):
                adds.append(["--text", t, "--title", f"소스 {i}"])
            if req.urls:
                adds.append([x for u in req.urls for x in ("--url", u)])
            if req.youtube:
                adds.append([x for u in req.youtube for x in ("--youtube", u)])
            for f in req.files:
                adds.append(["--file", f])
            for a in adds:
                code, out, err = self._nlm(["nlm", "source", "add", nid, *a, "--wait", "--json"], 900)
                if code != 0:
                    return self._fail(job, f"소스 추가 실패: {(err or out).strip()[:300]}")
            job["phase"] = phase = "creating"
            self._save(job)
        if phase == "creating":
            argv = create_argv(req.kind, job["notebook_id"], req.options, req.focus, req.language)
            code, out, err = self._nlm(argv, 300)
            if code != 0:
                return self._fail(job, f"{LABELS[req.kind]} 생성 요청 실패: {(err or out).strip()[:300]}")
            job["artifact_id"] = _find_id(out, "artifact_id", "id")
            job["phase"] = "generating"
            self._save(job)
            return job  # generation runs on Google's side; the next advance() polls
        if phase == "generating":
            code, out, err = self._nlm(["nlm", "studio", "status", job["notebook_id"], "--json"], 120)
            if code != 0:
                job["detail"] = f"상태 조회 실패(재시도됨): {(err or out).strip()[:200]}"
                return self._save(job)
            try:
                arts = json.loads(out)
            except ValueError:
                arts = []
            arts = arts if isinstance(arts, list) else []
            mine = next((a for a in arts if job["artifact_id"] and job["artifact_id"] in (a.get("id"), a.get("artifact_id"))), None)
            if mine is None and not job["artifact_id"]:
                same = [a for a in arts if _norm_type(a.get("type", "")) == _norm_type(req.kind)]
                mine = same[-1] if same else None
                if mine:
                    job["artifact_id"] = mine.get("artifact_id") or mine.get("id")
            status = str((mine or {}).get("status", "")).lower()
            if status in ("completed", "complete", "done", "ready"):
                job["phase"] = phase = "downloading"
                self._save(job)
            elif status in ("failed", "error"):
                return self._fail(job, f"NotebookLM이 {LABELS[req.kind]} 생성에 실패함 (artifact {job['artifact_id']})")
            else:
                job["detail"] = f"생성 중({status or '대기'})"
                return self._save(job)
        if phase == "downloading":
            day = datetime.now().astimezone().strftime("%Y-%m-%d")
            out_path = paths.ensure(self.settings.output_dir / "studio" / day) / f"{req.kind}_{jid[:8]}{EXT[req.kind]}"
            code, out, err = self._nlm(download_argv(req.kind, job["notebook_id"], job["artifact_id"], out_path), 600)
            if code != 0 or not out_path.is_file():
                return self._fail(job, f"다운로드 실패: {(err or out).strip()[:300]}")
            files, detail = [str(out_path)], ""
            if req.kind == "comic" and req.options.get("bw"):
                bw_path = out_path.with_name(out_path.stem + "_bw.pdf")
                try:
                    self.monochrome(out_path, bw_path)
                    files = [str(bw_path), str(out_path)]
                except (RuntimeError, OSError) as e:
                    detail = f"흑백 변환 실패({e}): 원본(컬러)만 저장됨"
            job.update(files=files, phase="done", status="succeeded", detail=detail)
            return self._save(job)
        return job

    def run_to_completion(self, jid: str, poll_s: float = 15.0, timeout_s: float | None = None) -> dict:
        job = self.get(jid)
        limit = timeout_s if timeout_s is not None else _TIMEOUT_S.get(job["request"]["kind"], _DEFAULT_TIMEOUT_S)
        deadline = time.monotonic() + limit
        while True:
            job = self.advance(jid)
            if job["status"] != "running":
                return job
            if time.monotonic() >= deadline:
                job["detail"] = f"{limit:.0f}초 안에 끝나지 않음 — `gemflow studio resume {jid}`로 이어서 확인"
                return self._save(job)
            if job["phase"] == "generating":
                self.sleep(poll_s)
