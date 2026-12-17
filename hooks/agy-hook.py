#!/usr/bin/env python3
"""agy-hook.py — adaptador stdlib-only dos hooks do HX para o contrato JSON do Antigravity.

Subcomandos:
  block-spec-md    PreToolUse (write_file|edit_file) -> {"decision": "deny", "reason": "..."} ou {}
  read-guard       PreToolUse (read_file)            -> {"decision": "deny", "reason": "..."} ou {}
  graphify-setup   SessionStart                      -> {"injectSteps": [...]} ou {}
  _graphify-bg     worker interno em background para `graphify hook install` + `extract --code-only`

Segue o contrato protojson camelCase do Antigravity e sempre falha aberto (`{}` + exit 0) em erro inesperado.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hxlib import HX_HOME, org_active  # noqa: E402

SPEC_DIRS = {"specs", "spec", "plans", ".plans", "planning"}
SPEC_PATTERNS = (
    "*-spec.md", "*.spec.md", "*_spec.md", "spec.md", "specs.md", "*-specs.md", "metaspec*.md",
    "plan.md", "*-plan.md", "*_plan.md", "plano*.md", "planning*.md", "implementation*.md",
    "analysis.md", "*-analysis.md", "*_analysis.md", "analise*.md", "análise*.md",
    "investigation*.md", "findings.md",
    "design.md", "*-design.md", "research.md", "*-research.md", "requirements.md", "proposal*.md",
    "notes.md", "*-notes.md", "todo.md", "tasks.md", "task-*.md", "context.md", "*-context.md", "context-pack*.md",
    "summary.md", "*-summary.md", "report.md", "*-report.md", "progress.md", "status.md",
    "handoff*.md", "scratch*.md",
    "checklist*.md", "roadmap.md", "prd*.md", "rfc*.md", "adr-*.md",
    "review.md", "review-*.md", "*-review.md", "test-plan*.md",
)
BINARY_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".pdf", ".ipynb", ".mp4", ".mp3", ".wav"}
LOG_MAX_BYTES = 1_048_576
LOCK_MAX_AGE_SEC = 3600


def _emit(payload: dict[str, Any] | None = None) -> int:
    sys.stdout.write(json.dumps(payload or {}, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


def _read_stdin_json() -> dict[str, Any]:
    if sys.stdin.isatty():
        return {}
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _norm(path_str: str) -> str:
    return path_str.replace("\\", "/").rstrip("/").lower()


def _extract_args(payload: dict[str, Any]) -> dict[str, Any]:
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict) and isinstance(tool_call.get("args"), dict):
        return tool_call["args"]
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        return tool_input
    return {}


def _extract_path(args: dict[str, Any]) -> str:
    for key in ("Path", "path", "file_path", "TargetFile", "target_file"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _extract_cwd(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd.strip())
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str) and workspaces[0].strip():
        return Path(workspaces[0].strip())
    return Path.cwd()


# ---------------------------------------------------------------- block-spec-md
def cmd_block_spec_md(payload: dict[str, Any]) -> int:
    if os.environ.get("HX_ALLOW_MD") == "1":
        return _emit()
    args = _extract_args(payload)
    if args.get("ArtifactMetadata"):
        return _emit()
    file_raw = _extract_path(args)
    if not file_raw:
        return _emit()

    p = Path(file_raw)
    if p.suffix.lower() not in (".md", ".markdown"):
        return _emit()
    if p.exists():
        return _emit()

    norm_file = _norm(str(p.resolve() if p.is_absolute() else (_extract_cwd(payload) / p)))
    norm_hx = _norm(str(HX_HOME.resolve()))
    if norm_file == norm_hx or norm_file.startswith(norm_hx + "/"):
        return _emit()

    artifact_dir = payload.get("artifactDirectoryPath")
    if isinstance(artifact_dir, str) and artifact_dir.strip():
        norm_art = _norm(artifact_dir.strip())
        if norm_file == norm_art or norm_file.startswith(norm_art + "/"):
            return _emit()
    if "/.gemini/antigravity/brain/" in norm_file:
        return _emit()

    parts = [seg for seg in norm_file.split("/") if seg]
    base = parts[-1] if parts else ""
    dir_parts = parts[:-1]
    in_spec_dir = any(seg in SPEC_DIRS for seg in dir_parts)
    spec_name = any(fnmatch.fnmatch(base, pat) for pat in SPEC_PATTERNS)
    if not spec_name and not in_spec_dir:
        return _emit()

    if "docs" in dir_parts:
        if not in_spec_dir:
            return _emit()
        if org_active(_extract_cwd(payload)):
            return _emit()

    reason = (
        f"HX anti-.md: criação bloqueada de '{file_raw}' (spec/plano/análise intermediário). "
        "Mantenha plano/análise na conversa, task list ou Artifact do Antigravity. "
        "Doc de produto pedido explicitamente -> docs/ (docs/specs/ só em modo org). Bypass: HX_ALLOW_MD=1."
    )
    return _emit({"decision": "deny", "reason": reason})


# ---------------------------------------------------------------- read-guard
def cmd_read_guard(payload: dict[str, Any]) -> int:
    if os.environ.get("HX_ALLOW_READ") == "1":
        return _emit()
    try:
        max_lines = int(os.environ.get("HX_READ_MAX_LINES") or 400)
    except ValueError:
        max_lines = 400

    args = _extract_args(payload)
    for key in ("StartLine", "EndLine", "ByteOffset", "start_line", "end_line", "offset", "limit", "pages"):
        val = args.get(key)
        if val is not None and val != "":
            return _emit()

    file_raw = _extract_path(args)
    if not file_raw:
        return _emit()
    p = Path(file_raw)
    if not p.is_file() or p.suffix.lower() in BINARY_EXTS:
        return _emit()

    try:
        lines = p.read_bytes().count(b"\n")
    except OSError:
        return _emit()
    if lines <= max_lines:
        return _emit()

    reason = (
        f"HX read-guard: '{file_raw}' has {lines} lines (> {max_lines}) and no StartLine/EndLine range. "
        "Locate the section first (Graphify, or rg -n scoped to the file), then call read_file with StartLine/EndLine."
    )
    return _emit({"decision": "deny", "reason": reason})


# ---------------------------------------------------------------- graphify-setup
def _graphify_log(top: str, msg: str) -> None:
    log_path = HX_HOME / ".graphify.log"
    try:
        HX_HOME.mkdir(parents=True, exist_ok=True)
        if log_path.is_file() and log_path.stat().st_size > LOG_MAX_BYTES:
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-500:]
            log_path.write_text("\n".join(tail) + "\n", encoding="utf-8")
        stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp} [{top}] {msg}\n")
    except OSError:
        pass


def _repo_key(top: Path) -> str:
    return hashlib.sha1(_norm(str(top)).encode("utf-8")).hexdigest()[:12]


def _ensure_gitignore(top: Path) -> None:
    gi = top / ".gitignore"
    eol = b"\n"
    if gi.is_file():
        raw = gi.read_bytes()
        for line in raw.decode("utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped in ("graphify-out", "graphify-out/", "/graphify-out", "/graphify-out/"):
                return
        if b"\r\n" in raw:
            eol = b"\r\n"
        prefix = b"" if (not raw or raw.endswith((b"\n", b"\r"))) else eol
        gi.write_bytes(raw + prefix + b"graphify-out/" + eol)
    else:
        gi.write_bytes(b"graphify-out/\n")


def _git_out(top: Path, *args: str) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(top), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else None


def _hooks_path_in_worktree(top: Path) -> bool:
    hp = _git_out(top, "config", "--get", "core.hooksPath")
    if not hp:
        return False
    resolved = (Path(hp) if Path(hp).is_absolute() else (top / hp)).resolve()
    try:
        resolved.relative_to(top.resolve())
        return True
    except ValueError:
        return False


def _hook_present_fast(top: Path) -> bool:
    rel = _git_out(top, "rev-parse", "--git-path", "hooks/post-commit")
    if not rel:
        return False
    hook = Path(rel) if Path(rel).is_absolute() else (top / rel)
    try:
        return hook.is_file() and "graphify-hook-start" in hook.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def cmd_graphify_bg(top: Path) -> int:
    state = HX_HOME / "state"
    state.mkdir(parents=True, exist_ok=True)
    lock_dir = state / f"graphify-{_repo_key(top)}.lock"
    if lock_dir.exists():
        try:
            if time.time() - lock_dir.stat().st_mtime > LOCK_MAX_AGE_SEC:
                shutil.rmtree(lock_dir, ignore_errors=True)
        except OSError:
            pass
    try:
        lock_dir.mkdir()
    except OSError:
        _graphify_log(str(top), "setup já em andamento; pulando")
        return 0

    try:
        graphify_bin = shutil.which("graphify")
        if not graphify_bin:
            return 0
        if _hooks_path_in_worktree(top):
            _graphify_log(str(top), "core.hooksPath versionado no repo; pulando graphify hook install")
        else:
            status = subprocess.run(
                [graphify_bin, "hook", "status"], cwd=top,
                capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            if "post-commit: installed" not in status.stdout:
                _graphify_log(str(top), "graphify hook install")
                inst = subprocess.run(
                    [graphify_bin, "hook", "install"], cwd=top,
                    capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                )
                if inst.returncode != 0:
                    _graphify_log(str(top), f"ERRO: graphify hook install falhou ({inst.stderr.strip()})")
        if not (top / "graphify-out" / "graph.json").is_file():
            _graphify_log(str(top), "graphify extract --code-only")
            ext = subprocess.run(
                [graphify_bin, "extract", str(top), "--code-only"], cwd=top,
                capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            if ext.returncode != 0:
                _graphify_log(str(top), f"ERRO: graphify extract falhou ({ext.stderr.strip()})")
    finally:
        shutil.rmtree(lock_dir, ignore_errors=True)
    return 0


def cmd_graphify_setup(payload: dict[str, Any]) -> int:
    if os.environ.get("HX_NO_GRAPHIFY") == "1":
        return _emit()
    cwd = _extract_cwd(payload)
    if not cwd.exists():
        return _emit()
    top_raw = _git_out(cwd, "rev-parse", "--show-toplevel")
    if not top_raw:
        return _emit()
    top = Path(top_raw)
    state = HX_HOME / "state"
    state.mkdir(parents=True, exist_ok=True)

    if shutil.which("graphify") is None:
        mark = state / f"graphify-missing-{_repo_key(top)}"
        if mark.exists():
            return _emit()
        try:
            mark.touch()
        except OSError:
            _graphify_log(str(top), f"ERRO: não gravou marcador {mark}")
        msg = "Graphify não instalado; /hx usa fallback rg. Instale: uv tool install graphifyy"
        return _emit({"injectSteps": [{"systemMessage": {"systemMessage": msg}}]})

    try:
        _ensure_gitignore(top)
    except OSError:
        _graphify_log(str(top), f"ERRO: não atualizou {top / '.gitignore'}")

    graph_ready = (top / "graphify-out" / "graph.json").is_file()
    if graph_ready and (_hook_present_fast(top) or _hooks_path_in_worktree(top)):
        return _emit()

    if os.environ.get("HX_GRAPHIFY_SYNC") == "1":
        cmd_graphify_bg(top)
    else:
        kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "cwd": str(top),
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_graphify-bg", str(top)], **kwargs)
    return _emit()


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    cmd = args[0] if args else ""
    try:
        if cmd == "_graphify-bg" and len(args) >= 2:
            return cmd_graphify_bg(Path(args[1]))
        payload = _read_stdin_json()
        if cmd == "block-spec-md":
            return cmd_block_spec_md(payload)
        if cmd == "read-guard":
            return cmd_read_guard(payload)
        if cmd == "graphify-setup":
            return cmd_graphify_setup(payload)
        return _emit()
    except Exception:
        # Hooks de usuário do Antigravity devem sempre falhar aberto sem quebrar tool calls.
        return _emit()


if __name__ == "__main__":
    sys.exit(main())
