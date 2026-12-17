# Skill: harness-evolve (Harness² Protocol)
Two-level recursive harness self-improvement inspired by `google-research/harness2`, running 100% locally with zero paid API keys across Claude Code, Codex CLI and Antigravity.

## Component Tree (`c1..c8` → `~/.hx/`)
- `c1` **System Prompt**: `AGENTS.md` + `i18n/pt-BR/AGENTS.md` (highest token sensitivity — edit last).
- `c2` **Guardrails**: `hooks/*.sh` + `hooks/agy-hook.py` (deterministic enforcement, 0 prompt tokens).
- `c3` **Memory**: `skills/core/memory-distill.md` (+ `i18n/pt-BR/...`), `ai-memory` MCP, `fallback-memory.jsonl`.
- `c4` **Tool Guidance**: `scripts/sync.py` (`CODEX_TOOL_MAP`, `AGY_TOOL_MAP`).
- `c5` **Subagents**: `agents/*.md` + `i18n/pt-BR/agents/*.md`.
- `c6` **Skills & Commands**: `skills/**/*.md`, `commands/*.md` (+ `i18n/pt-BR/...`) — on-demand, 0 baseline cost.
- `c7` **Scripts**: `scripts/gate.sh`, `scripts/*.py`.
- `c8` **Plugins / Mods**: `mods/**` + Antigravity plugin manifest in `sync.py`.

## Rules of Engagement
1. **Prefer `c2`/`c6`/`c7` over `c1`**: a hook, script or on-demand skill costs ~0 baseline tokens; adding prose to `AGENTS.md` taxes every turn in every tool.
2. **Never repeat rejected hypotheses**: read `PRIOR_LESSONS` from `evolve.py context` (and `ai-memory` query `hx/evolve`) before proposing edits.
3. **Strict bilingual parity**: every edit to `AGENTS.md`, `agents/`, `commands/` or `skills/` MUST update both English root and `i18n/pt-BR/` in the same candidate. In `i18n/pt-BR/` files (except `AGENTS.md`), always point to `~/.hx/i18n/pt-BR/...`.
4. **Isolation & branch safety**: edit only inside `~/.hx/state/evolve/<run_id>/cand-N/`. Promotion (`evolve.py promote <run_id> --apply`) switches `~/.hx` to a separate git branch (`evolve/<run_id>` or `--branch <name>`) and requires user confirmation first.
5. **Cross-CLI option**: on machines with both `claude` and `codex` authenticated, `python3 ~/.hx/scripts/evolve.py run --symptom "<goal>" --runner dual` proposes `cand-1` with Claude Code and `cand-2` with Codex CLI, probes both deterministically and composes the winner.
