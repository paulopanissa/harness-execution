#!/usr/bin/env python3
"""evolve.py — motor recursivo estilo Harness² (Propose -> Probe -> Compose + Library) para o HX.

Stdlib only. Zero API keys pagas: funciona in-session (Claude Code, Codex CLI, Antigravity)
ou via runners headless locais autenticados por assinatura (`claude -p` / `codex exec` / `dual`).

Níveis de recursão:
  1. Task-level: candidatos isolados em ~/.hx/state/evolve/<run_id>/cand-N -> probe determinístico
     (paridade en/pt-BR, sync + install.validate em sandbox, unittests e orçamento de tokens) -> compose.
  2. Harnessing-level: biblioteca persistente ~/.hx/state/evolve-library.jsonl (promovidos + rejeitados)
     consultada antes de novas propostas, com espelhamento opcional em fallback-memory.jsonl.

Nada altera ~/.hx diretamente sem `promote <run_id> --apply` (que cria branch separada por padrão).
"""
from __future__ import annotations

import argparse
import difflib
import filecmp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import install  # noqa: E402
import measure  # noqa: E402
from hxlib import (  # noqa: E402
    FALLBACK_MEMORY,
    HX_HOME,
    LANGUAGES,
    language,
    load_config,
    parse_frontmatter,
)

# Mapa dos 8 componentes editáveis do Harness² (c1..c8) para a árvore real do ~/.hx.
COMPONENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "c1": ("system-prompt", ("AGENTS.md", "i18n/*/AGENTS.md")),
    "c2": ("guardrails", ("hooks/*",)),
    "c3": ("memory", ("skills/core/memory-distill.md", "i18n/*/skills/core/memory-distill.md")),
    "c4": ("tool-guidance", ("scripts/sync.py",)),
    "c5": ("subagents", ("agents/*.md", "i18n/*/agents/*.md")),
    "c6": ("skills", ("skills/**/*.md", "i18n/*/skills/**/*.md", "commands/*.md", "i18n/*/commands/*.md")),
    "c7": ("scripts", ("scripts/*.sh", "scripts/*.py")),
    "c8": ("plugins", ("mods/**",)),
}

COPY_IGNORE = shutil.ignore_patterns(
    ".git", "vendor", "backups", "__pycache__", "node_modules", "state",
    "config.yaml", ".manifest.json", ".last_sync", ".update.*", ".graphify.log",
    "fallback-memory.jsonl", "*.hx-bak*",
)

RULE_DIRS = ("agents", "commands", "skills")


def state_dir() -> Path:
    return HX_HOME / "state"


def runs_dir() -> Path:
    return state_dir() / "evolve"


def library_path() -> Path:
    return state_dir() / "evolve-library.jsonl"


def gate_log_path() -> Path:
    return Path(os.environ.get("HX_GATE_LOG") or (state_dir() / "gate-last-fail.log"))


# ---------------------------------------------------------------- helpers
def classify_component(rel_posix: str) -> str:
    """Classifica um arquivo relativo do ~/.hx em um dos 8 componentes c1..c8."""
    if rel_posix == "AGENTS.md" or (rel_posix.startswith("i18n/") and rel_posix.endswith("/AGENTS.md")):
        return "c1"
    if rel_posix.startswith("hooks/"):
        return "c2"
    if rel_posix.endswith("memory-distill.md"):
        return "c3"
    if rel_posix == "scripts/sync.py":
        return "c4"
    if rel_posix.startswith("agents/") or "/agents/" in rel_posix:
        return "c5"
    if rel_posix.startswith(("skills/", "commands/")) or "/skills/" in rel_posix or "/commands/" in rel_posix:
        return "c6"
    if rel_posix.startswith("mods/"):
        return "c8"
    if rel_posix.startswith("scripts/"):
        return "c7"
    return "c7"


def always_tokens(hx_root: Path, lang: str) -> int:
    """Calcula os tokens sempre carregados por sessão para um diretório HX candidato."""
    total = 0
    agents_md = hx_root / ("AGENTS.md" if lang == "en" else f"i18n/{lang}/AGENTS.md")
    if not agents_md.is_file():
        agents_md = hx_root / "AGENTS.md"
    if agents_md.is_file():
        total += measure.estimate(agents_md.read_text(encoding="utf-8", errors="replace"))
    for group in ("agents", "commands"):
        folder = hx_root / group
        if not folder.is_dir():
            continue
        for p in sorted(folder.rglob("*.md")):
            rel = p.relative_to(hx_root).as_posix()
            cand = hx_root / "i18n" / lang / rel if lang != "en" else p
            src = cand if cand.is_file() else p
            meta, _ = parse_frontmatter(src.read_text(encoding="utf-8", errors="replace"))
            total += measure.estimate(meta.get("description", ""))
    return total


def load_library() -> list[dict[str, Any]]:
    path = library_path()
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                entries.append(obj)
        except ValueError:
            continue
    return entries


def query_library(query: str, limit: int = 6) -> list[dict[str, Any]]:
    entries = load_library()
    if not entries:
        return []
    terms = [t for t in re.split(r"[^a-z0-9_+-]+", query.lower()) if len(t) >= 2]
    if not terms:
        return list(reversed(entries[-limit:]))

    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, item in enumerate(entries):
        hay = " ".join(
            str(item.get(k) or "") for k in ("component", "symptom", "hypothesis", "lesson", "outcome")
        ).lower()
        hay += " " + " ".join(str(f) for f in (item.get("files") or [])).lower()
        hits = sum(1 for t in terms if t in hay)
        if hits > 0:
            scored.append((hits, idx, item))
    if not scored:
        return list(reversed(entries[-min(limit, 3):]))
    scored.sort(key=lambda row: (-row[0], -row[1]))
    return [row[2] for row in scored[:limit]]


def append_library(record: dict[str, Any]) -> None:
    path = library_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def copy_harness_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=COPY_IGNORE)


def _walk_rel_files(root: Path) -> set[str]:
    skip_top = {".git", "vendor", "backups", "__pycache__", "node_modules", "state"}
    skip_names = {"config.yaml", ".manifest.json", ".last_sync", ".graphify.log", "fallback-memory.jsonl"}
    files: set[str] = set()
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if rel_parts[0] in skip_top or "__pycache__" in rel_parts:
            continue
        if p.name in skip_names or p.name.startswith(".update.") or ".hx-bak" in p.name:
            continue
        files.add(p.relative_to(root).as_posix())
    return files


def diff_trees(base: Path, cand: Path) -> tuple[list[str], list[str], str]:
    """Retorna (changed_files, removed_files, unified_diff)."""
    base_files = _walk_rel_files(base)
    cand_files = _walk_rel_files(cand)
    changed: list[str] = []
    removed = sorted(base_files - cand_files)
    chunks: list[str] = []

    for rel in sorted(base_files | cand_files):
        bp, cp = base / rel, cand / rel
        if rel in removed:
            old_lines = bp.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            chunks.extend(difflib.unified_diff(old_lines, [], fromfile=f"a/{rel}", tofile="/dev/null"))
            continue
        if not bp.exists():
            changed.append(rel)
            new_lines = cp.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            chunks.extend(difflib.unified_diff([], new_lines, fromfile="/dev/null", tofile=f"b/{rel}"))
            continue
        if not filecmp.cmp(bp, cp, shallow=False):
            changed.append(rel)
            old_lines = bp.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            new_lines = cp.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            chunks.extend(difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{rel}", tofile=f"b/{rel}"))
    return changed, removed, "".join(chunks)


# ---------------------------------------------------------------- probes
@dataclass
class ProbeResult:
    candidate: str
    passed: bool
    changed_files: list[str] = field(default_factory=list)
    removed_files: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    always_token_delta: int = 0
    diff_lines: int = 0
    checks: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    score: int = 0


def _check_parity_and_frontmatter(cand: Path) -> list[str]:
    errors: list[str] = []
    pt = cand / "i18n" / "pt-BR"

    def rel_rules(root: Path) -> set[str]:
        found = {"AGENTS.md"} if (root / "AGENTS.md").is_file() else set()
        for folder in RULE_DIRS:
            if (root / folder).is_dir():
                found |= {p.relative_to(root).as_posix() for p in (root / folder).rglob("*.md")}
        return found

    en_set, pt_set = rel_rules(cand), rel_rules(pt)
    for missing in sorted(en_set - pt_set):
        errors.append(f"missing pt-BR translation: i18n/pt-BR/{missing}")
    for orphan in sorted(pt_set - en_set):
        errors.append(f"pt-BR file without English source: {orphan}")

    for rel in sorted(en_set & pt_set):
        if rel.startswith(("agents/", "commands/")):
            en_meta, en_body = parse_frontmatter((cand / rel).read_text(encoding="utf-8", errors="replace"))
            pt_meta, pt_body = parse_frontmatter((pt / rel).read_text(encoding="utf-8", errors="replace"))
            if not en_meta.get("description") or not pt_meta.get("description"):
                errors.append(f"{rel}: missing description in frontmatter")
            if not en_body.strip() or not pt_body.strip():
                errors.append(f"{rel}: empty body")
            if set(en_meta) != set(pt_meta):
                errors.append(f"{rel}: frontmatter keys mismatch ({sorted(en_meta)} vs {sorted(pt_meta)})")
            if rel.startswith("agents/") and en_meta.get("name") != Path(rel).stem:
                errors.append(f"{rel}: agent name must match filename stem")
        if rel != "AGENTS.md":
            pt_text = (pt / rel).read_text(encoding="utf-8", errors="replace")
            if re.search(r"~/\.hx/(skills|commands)/", pt_text):
                errors.append(f"i18n/pt-BR/{rel}: links English ~/.hx/(skills|commands)/ instead of i18n/pt-BR/")
    return errors


def _check_sandbox_sync(cand: Path) -> list[str]:
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        for sub in ("claude", "codex", "codex-skills", "agy"):
            (tmp / sub).mkdir()
        env = dict(os.environ)
        env.update({
            "HX_HOME": str(cand),
            "HX_CLAUDE_HOME": str(tmp / "claude"),
            "CODEX_HOME": str(tmp / "codex"),
            "HX_CODEX_SKILLS_HOME": str(tmp / "codex-skills"),
            "HX_AGY_HOME": str(tmp / "agy"),
            "PYTHONIOENCODING": "utf-8",
        })
        for lang in LANGUAGES:
            (cand / "config.yaml").write_text(f"language: {lang}\n", encoding="utf-8")
            try:
                proc = subprocess.run(
                    [sys.executable, str(cand / "scripts" / "sync.py"), "--quiet"],
                    env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
                )
                if proc.returncode != 0:
                    return [f"sync.py ({lang}) failed: {(proc.stderr or proc.stdout).strip()}"]
                code = (
                    "import sys, json; sys.path.insert(0, sys.argv[1]); "
                    "import install; print(json.dumps(install.validate(False)))"
                )
                val = subprocess.run(
                    [sys.executable, "-c", code, str(cand / "scripts")],
                    env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
                )
                if val.returncode != 0:
                    return [f"install.validate ({lang}) crashed: {val.stderr.strip()}"]
                errs = json.loads(val.stdout.strip().splitlines()[-1])
                if errs:
                    return [f"validate ({lang}): {e}" for e in errs]
            finally:
                (cand / "config.yaml").unlink(missing_ok=True)
    return []


def probe_candidate(
    base_dir: Path,
    cand_dir: Path,
    cand_name: str,
    max_token_delta: int = 150,
    check_cmd: str = "",
    check_cwd: Path | None = None,
) -> ProbeResult:
    changed, removed, patch = diff_trees(base_dir, cand_dir)
    all_touched = sorted(set(changed) | set(removed))
    comps = sorted({classify_component(p) for p in all_touched})
    diff_lines = sum(
        1 for line in patch.splitlines()
        if (line.startswith("+") and not line.startswith("+++"))
        or (line.startswith("-") and not line.startswith("---"))
    )

    checks: dict[str, str] = {}
    errors: list[str] = []

    if not all_touched:
        checks["diff"] = "FAIL (no changes proposed)"
        errors.append("candidate made zero edits to the harness")
    else:
        checks["diff"] = f"PASS ({len(all_touched)} file(s), {diff_lines} diff lines)"

    parity_errs = _check_parity_and_frontmatter(cand_dir)
    if parity_errs:
        checks["parity"] = f"FAIL ({len(parity_errs)} issue(s))"
        errors.extend(parity_errs)
    else:
        checks["parity"] = "PASS"

    sync_errs = _check_sandbox_sync(cand_dir)
    if sync_errs:
        checks["sync_validate"] = "FAIL"
        errors.extend(sync_errs)
    else:
        checks["sync_validate"] = "PASS"

    lang = language(load_config())
    base_tok = max(always_tokens(base_dir, "en"), always_tokens(base_dir, "pt-BR"))
    cand_tok = max(always_tokens(cand_dir, "en"), always_tokens(cand_dir, "pt-BR"))
    delta = cand_tok - base_tok
    if delta > max_token_delta:
        checks["token_budget"] = f"FAIL (+{delta} > +{max_token_delta} always-loaded tokens)"
        errors.append(f"always-loaded token delta +{delta} exceeds max +{max_token_delta}")
    else:
        sign = "+" if delta >= 0 else ""
        checks["token_budget"] = f"PASS ({sign}{delta} always-loaded tokens; lang={lang})"

    if check_cmd:
        env = {**os.environ, "HX_HOME": str(cand_dir)}
        proc = subprocess.run(
            check_cmd, shell=True, cwd=str(check_cwd or Path.cwd()),
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False,
        )
        if proc.returncode != 0:
            snippet = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-5:]
            checks["task_probe"] = f"FAIL (exit {proc.returncode})"
            errors.append("task_probe failed: " + " | ".join(snippet))
        else:
            checks["task_probe"] = "PASS"

    passed = len(errors) == 0
    # Score contrastivo: prioriza aprovação, menor inflação de tokens sempre carregados e patch mais cirúrgico.
    score = (10_000 if passed else 0) - max(delta, 0) * 10 - min(diff_lines, 500)
    (cand_dir.parent / f"{cand_name}.patch").write_text(patch, encoding="utf-8", newline="\n")
    res = ProbeResult(
        candidate=cand_name,
        passed=passed,
        changed_files=changed,
        removed_files=removed,
        components=comps,
        always_token_delta=delta,
        diff_lines=diff_lines,
        checks=checks,
        errors=errors,
        score=score,
    )
    (cand_dir.parent / f"{cand_name}.probe.json").write_text(
        json.dumps(asdict(res), indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
    )
    return res


# ---------------------------------------------------------------- subcommands
def cmd_context(args: argparse.Namespace) -> int:
    lang = language(load_config())
    base_tok = always_tokens(HX_HOME, lang)
    glog = gate_log_path()
    gate_tail: list[str] = []
    if glog.is_file():
        gate_tail = glog.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
    query = " ".join(filter(None, [args.symptom, *gate_tail[-5:]]))
    lessons = query_library(query, limit=args.limit)

    payload = {
        "hx_home": str(HX_HOME),
        "language": lang,
        "always_tokens": base_tok,
        "components": {k: {"name": v[0], "globs": list(v[1])} for k, v in COMPONENTS.items()},
        "last_gate_fail": gate_tail,
        "prior_lessons": lessons,
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(f"HX_HOME: {HX_HOME} (lang={lang}, always_tokens=~{base_tok})")
    print("COMPONENTS: " + " · ".join(f"{k}={v[0]}" for k, v in COMPONENTS.items()))
    if args.symptom:
        print(f"SYMPTOM: {args.symptom}")
    if gate_tail:
        print("LAST_GATE_FAIL (tail):")
        for line in gate_tail[-10:]:
            print(f"  {line}")
    else:
        print("LAST_GATE_FAIL: none")
    if lessons:
        print(f"PRIOR_LESSONS ({len(lessons)}):")
        for item in lessons:
            out = item.get("outcome", "?")
            comp = item.get("component", "?")
            lesson = item.get("lesson") or item.get("hypothesis") or item.get("symptom") or ""
            print(f"  - [{out}/{comp}] {lesson}")
    else:
        print("PRIOR_LESSONS: none")
    return 0


def _new_run_id() -> str:
    base = datetime.now().strftime("ev-%Y%m%d-%H%M%S")
    root = runs_dir()
    candidate = base
    n = 1
    while (root / candidate).exists():
        n += 1
        candidate = f"{base}-{n}"
    return candidate


def init_run(symptom: str, candidates: int) -> tuple[str, Path, list[Path]]:
    if candidates < 1 or candidates > 6:
        raise ValueError("--candidates must be between 1 and 6")
    run_id = _new_run_id()
    rdir = runs_dir() / run_id
    base_dir = rdir / "baseline"
    copy_harness_tree(HX_HOME, base_dir)
    cand_dirs: list[Path] = []
    for idx in range(1, candidates + 1):
        cdir = rdir / f"cand-{idx}"
        copy_harness_tree(base_dir, cdir)
        cand_dirs.append(cdir)
    meta = {
        "run_id": run_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "symptom": symptom,
        "hx_home": str(HX_HOME),
        "candidates": [c.name for c in cand_dirs],
    }
    (rdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return run_id, rdir, cand_dirs


def cmd_init(args: argparse.Namespace) -> int:
    run_id, rdir, cand_dirs = init_run(args.symptom, args.candidates)
    if args.json:
        print(json.dumps({
            "run_id": run_id,
            "run_dir": str(rdir),
            "baseline": str(rdir / "baseline"),
            "candidates": [str(c) for c in cand_dirs],
        }, indent=2, ensure_ascii=False))
        return 0
    print(f"RUN_ID: {run_id}")
    print(f"BASELINE: {rdir / 'baseline'}")
    for c in cand_dirs:
        print(f"CANDIDATE: {c.name} -> {c}")
    return 0


def _resolve_run_dir(run_id: str) -> Path:
    if run_id == "latest":
        root = runs_dir()
        if not root.is_dir():
            raise SystemExit("evolve: no runs found")
        dirs = sorted(d for d in root.iterdir() if (d / "meta.json").is_file())
        if not dirs:
            raise SystemExit("evolve: no runs found")
        return dirs[-1]
    rdir = runs_dir() / run_id
    if not (rdir / "meta.json").is_file():
        raise SystemExit(f"evolve: run '{run_id}' not found in {runs_dir()}")
    return rdir


def cmd_probe(args: argparse.Namespace) -> int:
    rdir = _resolve_run_dir(args.run_id)
    meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
    base_dir = rdir / "baseline"
    names = [args.candidate] if args.candidate else list(meta.get("candidates") or [])
    results: list[ProbeResult] = []
    check_cwd = Path(args.check_cwd) if args.check_cwd else None

    for name in names:
        cdir = rdir / name
        if not cdir.is_dir():
            raise SystemExit(f"evolve: candidate '{name}' missing in {rdir}")
        results.append(
            probe_candidate(base_dir, cdir, name, args.max_token_delta, args.check_cmd, check_cwd)
        )

    if args.json:
        print(json.dumps([asdict(r) for r in results], indent=2, ensure_ascii=False))
    else:
        for r in results:
            status = "PASS" if r.passed else "FAIL"
            comps = ",".join(r.components) or "-"
            sign = "+" if r.always_token_delta >= 0 else ""
            print(
                f"PROBE {r.candidate}: {status} | score={r.score} | comp={comps} "
                f"| files={len(r.changed_files) + len(r.removed_files)} "
                f"| lines={r.diff_lines} | tok={sign}{r.always_token_delta}"
            )
            for err in r.errors:
                print(f"  - {err}")
    return 0 if any(r.passed for r in results) else 1


def compose_run(rdir: Path, winner_override: str = "", merge_disjoint: bool = False, max_token_delta: int = 150) -> dict[str, Any]:
    meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
    base_dir = rdir / "baseline"
    probed: list[ProbeResult] = []
    for name in meta.get("candidates") or []:
        pfile = rdir / f"{name}.probe.json"
        if pfile.is_file():
            probed.append(ProbeResult(**json.loads(pfile.read_text(encoding="utf-8"))))
        elif (rdir / name).is_dir():
            probed.append(probe_candidate(base_dir, rdir / name, name, max_token_delta=max_token_delta))

    passing = [p for p in probed if p.passed]
    passing.sort(key=lambda p: (-p.score, abs(p.always_token_delta), p.diff_lines, p.candidate))

    composed_dir = rdir / "composed"
    if winner_override:
        chosen = next((p for p in probed if p.candidate == winner_override), None)
        if not chosen or not chosen.passed:
            raise SystemExit(f"evolve compose: candidate '{winner_override}' did not pass probe")
        selected = [chosen]
    elif not passing:
        summary = {"run_id": meta["run_id"], "status": "no_passing_candidate", "selected": [], "patch": ""}
        (rdir / "compose.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        return summary
    elif merge_disjoint and len(passing) >= 2:
        selected = [passing[0]]
        claimed = set(passing[0].changed_files) | set(passing[0].removed_files)
        for extra in passing[1:]:
            touched = set(extra.changed_files) | set(extra.removed_files)
            if touched and claimed.isdisjoint(touched):
                selected.append(extra)
                claimed |= touched
    else:
        selected = [passing[0]]

    copy_harness_tree(base_dir, composed_dir)
    for item in selected:
        src_cand = rdir / item.candidate
        for rel in item.changed_files:
            dst = composed_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_cand / rel, dst)
        for rel in item.removed_files:
            (composed_dir / rel).unlink(missing_ok=True)

    final_probe = probe_candidate(base_dir, composed_dir, "composed", max_token_delta=max_token_delta)
    if not final_probe.passed and len(selected) > 1:
        # Se a composição de múltiplos candidatos exceder orçamento ou conflitar semanticamente, cai para o top-1.
        selected = [passing[0]]
        copy_harness_tree(rdir / selected[0].candidate, composed_dir)
        final_probe = probe_candidate(base_dir, composed_dir, "composed", max_token_delta=max_token_delta)

    patch_path = rdir / "composed.patch"
    summary = {
        "run_id": meta["run_id"],
        "status": "ok" if final_probe.passed else "failed",
        "selected": [s.candidate for s in selected],
        "components": final_probe.components,
        "changed_files": final_probe.changed_files,
        "removed_files": final_probe.removed_files,
        "always_token_delta": final_probe.always_token_delta,
        "diff_lines": final_probe.diff_lines,
        "patch_path": str(patch_path),
    }
    (rdir / "compose.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def cmd_compose(args: argparse.Namespace) -> int:
    rdir = _resolve_run_dir(args.run_id)
    summary = compose_run(rdir, args.winner, args.merge_disjoint, args.max_token_delta)
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        if summary["status"] != "ok":
            print(f"COMPOSE {summary['run_id']}: FAIL ({summary['status']})")
            return 1
        sign = "+" if summary["always_token_delta"] >= 0 else ""
        print(
            f"COMPOSE {summary['run_id']}: OK | selected={','.join(summary['selected'])} "
            f"| comp={','.join(summary['components'])} | tok={sign}{summary['always_token_delta']} "
            f"| patch={summary['patch_path']}"
        )
    return 0 if summary["status"] == "ok" else 1


def _git_hx(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(HX_HOME), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )


def cmd_promote(args: argparse.Namespace) -> int:
    rdir = _resolve_run_dir(args.run_id)
    meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
    compose_file = rdir / "compose.json"
    summary = (
        json.loads(compose_file.read_text(encoding="utf-8"))
        if compose_file.is_file()
        else compose_run(rdir)
    )

    if args.outcome == "rejected":
        record = {
            "id": meta["run_id"],
            "date": datetime.now().strftime("%Y-%m-%d"),
            "component": ",".join(summary.get("components") or ["?"]),
            "symptom": meta.get("symptom") or "",
            "hypothesis": args.hypothesis or "",
            "files": summary.get("changed_files") or [],
            "outcome": "rejected",
            "token_delta": summary.get("always_token_delta", 0),
            "lesson": args.lesson or f"Rejected run {meta['run_id']}: {meta.get('symptom') or 'no improvement'}",
        }
        append_library(record)
        print(f"LIBRARY: recorded rejected run {meta['run_id']}")
        return 0

    if summary.get("status") != "ok":
        print(f"evolve promote: run {meta['run_id']} has no passing composed candidate", file=sys.stderr)
        return 1

    composed_dir = rdir / "composed"
    changed: list[str] = summary.get("changed_files") or []
    removed: list[str] = summary.get("removed_files") or []
    branch = args.branch or f"evolve/{meta['run_id']}"

    if not args.apply:
        print(f"DRY-RUN promote {meta['run_id']} (pass --apply to write to {HX_HOME} on branch '{branch}'):")
        print(f"  components : {','.join(summary.get('components') or [])}")
        print(f"  files      : {', '.join([*changed, *(f'-{r}' for r in removed)])}")
        print(f"  patch      : {summary.get('patch_path')}")
        return 0

    if (HX_HOME / ".git").exists() and not args.no_branch:
        dirty = _git_hx("status", "--porcelain", "--untracked-files=no")
        if dirty.returncode == 0 and dirty.stdout.strip() and not args.allow_dirty:
            print(
                f"evolve promote: {HX_HOME} has uncommitted tracked changes; commit/stash first or pass --allow-dirty",
                file=sys.stderr,
            )
            return 1
        cur = _git_hx("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if cur != branch:
            chk = _git_hx("rev-parse", "--verify", branch)
            sw = _git_hx("switch", branch) if chk.returncode == 0 else _git_hx("switch", "-c", branch)
            if sw.returncode != 0:
                print(f"evolve promote: git switch '{branch}' failed: {sw.stderr.strip()}", file=sys.stderr)
                return 1

    for rel in changed:
        dst = HX_HOME / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(composed_dir / rel, dst)
    for rel in removed:
        (HX_HOME / rel).unlink(missing_ok=True)

    comp_tag = ",".join(summary.get("components") or ["hx"])
    lesson = args.lesson or f"[hx/{comp_tag}] {meta.get('symptom') or 'harness improvement'} -> {', '.join(changed)}"
    record = {
        "id": meta["run_id"],
        "date": datetime.now().strftime("%Y-%m-%d"),
        "component": comp_tag,
        "symptom": meta.get("symptom") or "",
        "hypothesis": args.hypothesis or "",
        "files": changed,
        "outcome": "promoted",
        "token_delta": summary.get("always_token_delta", 0),
        "branch": branch if (HX_HOME / ".git").exists() and not args.no_branch else "",
        "lesson": lesson,
    }
    append_library(record)

    if not args.no_fallback_memory:
        FALLBACK_MEMORY.parent.mkdir(parents=True, exist_ok=True)
        mem_entry = {
            "repo": "hx",
            "area": f"evolve/{comp_tag}",
            "fact": lesson[:160],
            "date": record["date"],
        }
        with FALLBACK_MEMORY.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(mem_entry, ensure_ascii=False) + "\n")

    if args.sync:
        sync_proc = subprocess.run([sys.executable, str(HX_HOME / "scripts" / "sync.py")], check=False)
        if sync_proc.returncode != 0:
            return sync_proc.returncode

    print(f"PROMOTED {meta['run_id']} -> {HX_HOME}" + (f" (branch: {branch})" if record["branch"] else ""))
    return 0


def cmd_library(args: argparse.Namespace) -> int:
    items = query_library(args.query, limit=args.limit) if args.query else list(reversed(load_library()[-args.limit:]))
    if args.json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return 0
    if not items:
        print("LIBRARY: empty")
        return 0
    for item in items:
        print(
            f"[{item.get('date', '?')} · {item.get('outcome', '?')} · {item.get('component', '?')}] "
            f"{item.get('lesson') or item.get('symptom')}"
        )
    return 0


# ---------------------------------------------------------------- headless CLI runner (zero API key)
def _build_proposer_prompt(cand_dir: Path, symptom: str, lessons: list[dict[str, Any]], variant_idx: int) -> str:
    prior = "\n".join(
        f"- [{x.get('outcome')}/{x.get('component')}] {x.get('lesson') or x.get('symptom')}"
        for x in lessons[:5]
    ) or "- none"
    angle = (
        "Focus on deterministic guardrails/hooks/scripts (c2, c4, c7) if applicable; otherwise minimal rule/skill edit."
        if variant_idx % 2 == 1
        else "Focus on surgical agent/skill/prompt guidance (c1, c5, c6) with minimal token delta."
    )
    return (
        f"You are evolving an isolated copy of the HX agent harness at: {cand_dir}\n"
        f"Target symptom / improvement goal: {symptom}\n"
        f"Candidate strategy: {angle}\n\n"
        f"Prior Harness² library lessons (do NOT repeat rejected ideas):\n{prior}\n\n"
        "Constraints:\n"
        "1. Edit ONLY files inside this candidate directory.\n"
        "2. Every rule file under AGENTS.md, agents/, commands/, skills/ MUST keep strict parity with i18n/pt-BR/.\n"
        "3. In i18n/pt-BR/ files (except AGENTS.md), reference ~/.hx/i18n/pt-BR/skills/... or commands/..., never English paths.\n"
        "4. Keep always-loaded token delta minimal (<= +150 tokens).\n"
        "5. Do NOT create throwaway plan/spec .md files.\n"
        "Apply the surgical change directly and summarize in <= 10 lines."
    )


def _available_runners(requested: str) -> list[str]:
    has_claude = shutil.which("claude") is not None
    has_codex = shutil.which("codex") is not None
    if requested == "claude":
        return ["claude"] if has_claude else []
    if requested == "codex":
        return ["codex"] if has_codex else []
    if requested == "dual":
        out = []
        if has_claude:
            out.append("claude")
        if has_codex:
            out.append("codex")
        return out
    # auto
    out = []
    if has_claude:
        out.append("claude")
    if has_codex:
        out.append("codex")
    return out


def _invoke_cli_runner(runner: str, cand_dir: Path, prompt: str, timeout: int) -> subprocess.CompletedProcess[str]:
    if runner == "claude":
        cmd = [
            shutil.which("claude") or "claude",
            "-p", prompt,
            "--permission-mode", "acceptEdits",
        ]
        return subprocess.run(
            cmd, cwd=str(cand_dir), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
    if runner == "codex":
        cmd = [
            shutil.which("codex") or "codex",
            "exec", "--full-auto", "--skip-git-repo-check",
            "-C", str(cand_dir), prompt,
        ]
        return subprocess.run(
            cmd, cwd=str(cand_dir), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
    raise ValueError(f"unknown runner: {runner}")


def cmd_run(args: argparse.Namespace) -> int:
    runners = _available_runners(args.runner)
    if not runners:
        print(
            f"evolve run: runner '{args.runner}' not found on PATH (use in-session /hx:evolve or install claude/codex)",
            file=sys.stderr,
        )
        return 1

    lessons = query_library(args.symptom, limit=5)
    run_id, rdir, cand_dirs = init_run(args.symptom, args.candidates)
    print(f"RUN_ID: {run_id} (runners={','.join(runners)})")

    for idx, cdir in enumerate(cand_dirs, 1):
        runner = runners[(idx - 1) % len(runners)]
        prompt = _build_proposer_prompt(cdir, args.symptom, lessons, idx)
        print(f"PROPOSE {cdir.name} via {runner}...")
        proc = _invoke_cli_runner(runner, cdir, prompt, args.timeout)
        (rdir / f"{cdir.name}.runner.log").write_text(
            f"runner={runner} exit={proc.returncode}\n--- STDOUT ---\n{proc.stdout}\n--- STDERR ---\n{proc.stderr}\n",
            encoding="utf-8",
        )
        res = probe_candidate(rdir / "baseline", cdir, cdir.name, max_token_delta=args.max_token_delta)
        print(f"PROBE   {cdir.name}: {'PASS' if res.passed else 'FAIL'} (score={res.score}, tok={res.always_token_delta:+d})")

    summary = compose_run(rdir, merge_disjoint=args.merge_disjoint, max_token_delta=args.max_token_delta)
    if summary["status"] != "ok":
        print(f"COMPOSE {run_id}: no passing candidate. Inspect logs in {rdir}")
        return 1
    print(
        f"COMPOSE {run_id}: OK | winner={','.join(summary['selected'])} "
        f"| files={','.join(summary['changed_files'])} | patch={summary['patch_path']}"
    )
    print(f"Next: python3 ~/.hx/scripts/evolve.py promote {run_id} --apply")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ctx = sub.add_parser("context", help="capture failure log, token baseline and prior library lessons")
    p_ctx.add_argument("--symptom", default="", help="problem description or target area")
    p_ctx.add_argument("--limit", type=int, default=6)
    p_ctx.add_argument("--json", action="store_true")

    p_init = sub.add_parser("init", help="create isolated candidate sandboxes for Propose-Probe-Compose")
    p_init.add_argument("--symptom", default="", help="symptom or improvement goal")
    p_init.add_argument("--candidates", type=int, default=2, help="number of candidate copies (1..6)")
    p_init.add_argument("--json", action="store_true")

    p_probe = sub.add_parser("probe", help="deterministically validate candidate harness edits")
    p_probe.add_argument("run_id", help="run id (or 'latest')")
    p_probe.add_argument("--candidate", default="", help="probe a single candidate (default: all)")
    p_probe.add_argument("--max-token-delta", type=int, default=150)
    p_probe.add_argument("--check-cmd", default="", help="optional command to verify against a target repo")
    p_probe.add_argument("--check-cwd", default="", help="working directory for --check-cmd")
    p_probe.add_argument("--json", action="store_true")

    p_comp = sub.add_parser("compose", help="select or merge passing candidates contrastively")
    p_comp.add_argument("run_id", help="run id (or 'latest')")
    p_comp.add_argument("--winner", default="", help="force a specific passing candidate")
    p_comp.add_argument("--merge-disjoint", action="store_true", help="merge non-overlapping passing candidates")
    p_comp.add_argument("--max-token-delta", type=int, default=150)
    p_comp.add_argument("--json", action="store_true")

    p_prom = sub.add_parser("promote", help="record library lesson and optionally apply to ~/.hx on a separate branch")
    p_prom.add_argument("run_id", help="run id (or 'latest')")
    p_prom.add_argument("--outcome", choices=("promoted", "rejected"), default="promoted")
    p_prom.add_argument("--branch", default="", help="git branch in ~/.hx (default: evolve/<run_id>)")
    p_prom.add_argument("--no-branch", action="store_true", help="apply without switching branch in ~/.hx")
    p_prom.add_argument("--allow-dirty", action="store_true", help="allow applying when ~/.hx has uncommitted changes")
    p_prom.add_argument("--apply", action="store_true", help="write composed files to ~/.hx (default is dry-run)")
    p_prom.add_argument("--sync", action="store_true", help="run sync.py after applying")
    p_prom.add_argument("--hypothesis", default="", help="short hypothesis tested")
    p_prom.add_argument("--lesson", default="", help="1-line durable lesson for the library and memory")
    p_prom.add_argument("--no-fallback-memory", action="store_true")

    p_lib = sub.add_parser("library", help="list or search Harness² improvement library")
    p_lib.add_argument("--query", default="")
    p_lib.add_argument("--limit", type=int, default=10)
    p_lib.add_argument("--json", action="store_true")

    p_run = sub.add_parser("run", help="headless Propose-Probe-Compose using logged-in claude/codex CLIs (no API key)")
    p_run.add_argument("--symptom", required=True, help="failure symptom or improvement objective")
    p_run.add_argument("--runner", choices=("auto", "claude", "codex", "dual"), default="auto")
    p_run.add_argument("--candidates", type=int, default=2)
    p_run.add_argument("--max-token-delta", type=int, default=150)
    p_run.add_argument("--merge-disjoint", action="store_true")
    p_run.add_argument("--timeout", type=int, default=300)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "context": cmd_context,
        "init": cmd_init,
        "probe": cmd_probe,
        "compose": cmd_compose,
        "promote": cmd_promote,
        "library": cmd_library,
        "run": cmd_run,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
