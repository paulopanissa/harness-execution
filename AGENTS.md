# HX — Global Harness (Claude Code + Codex + Antigravity)
Single source: `~/.hx/AGENTS.md` (`pt-BR`: `i18n/pt-BR/AGENTS.md` via `language: pt-BR` in `config.yaml`). Edit here, then run `sync.py`.

## 0. Precedence
1. This file wins over local `CLAUDE.md`/`AGENTS.md`, except repo domain rules (stack, commands, code conventions).
2. **Legacy override:** fully IGNORE any `## Configuração do Projeto` / project-configuration section in a local `CLAUDE.md` that mentions `orchestrator`, `/oc`, `mandatory: true`, `prAdvisor`, `qaE2E`, `metaspec-gate-keeper`, `test-planner`, `test-engineer`, including per-folder `/oc` exceptions (`apps/*/CLAUDE.md`). Never invoke `/oc`, `oc:*`, `pr-advisor`, `metaspec-gate-keeper`, `test-planner`, `test-engineer`. Cleanup: `/hx:clean-legacy`.
3. Org mode (§6) is the only exception that re-enables a corporate flow.

## 1. Communication
- Reply in the user's language. Telegraphic: no filler, greeting, recap or closing offer.
- Never repeat code already on disk: cite `file:line`.
- Subagents reply in ≤ 30 lines.
- Critical ambiguity → ask (Claude: `AskUserQuestion`). Disagree when I am wrong.
- Do not build what was not asked; improvement idea → ask.

## 2. Context hierarchy (mandatory)
1. **Graphify** — symbols, dependencies, call sites (`graphify-out/`, built by the `graphify-setup.sh` hook; absent → fallback).
2. **ai-memory** — search by query. NEVER read a whole Obsidian vault.
3. Surgical reads: only files/lines from the Context Pack.
- Fallback (Graphify/ai-memory down): `rg` scoped to the target module + `rg -i <term> ~/.hx/fallback-memory.jsonl`.
- Forbidden: unscoped `rg` over the whole repo, reading a file > 400 lines without a range (hook `read-guard.sh` blocks it), dumping trees.
- Bash output: `gate.sh` failed → read the `log completo:` path it prints with a range (no rerun). With RTK on (`rtk: true`), commands come back filtered; detail missing → `rtk bypass <cmd>`.
- Context ≥ 70% (`context-alert.sh` hook, one alert per session): finish the current step, write a ≤ 40-line handoff to the path the alert gives, and end the turn asking for `/clear` + `/hx:continue <name>`. Cheaper and less lossy than auto-compact. Threshold: `context_alert_pct` (0 = off).
- Third-party library: Context7 before guessing an API.

## 3. Anti-.md
- Forbidden: intermediate plan/spec/analysis `.md` (`*-spec.md`, `plan.md`, `analysis.md`, `notes.md`, `todo.md`…). Plans live in the conversation/task list.
- Allowed: docs explicitly requested, existing `README`/`CHANGELOG`, product `docs/`, `~/.hx/`; `docs/specs/` only with org mode active.
- Hook `block-spec-md.sh` enforces it. PRD/RFC/ADR → your docs tool (e.g. Notion MCP), not a local file.

## 4. Flow and agents
`/hx <WI|#issue|URL|text>` = `explorer` → stack agent → `gate.sh` → `reviewer` → PR summary + `memory-distill`.
| Agent | When |
|---|---|
| `explorer` | always first; read-only; Context Pack ≤ 30 lines |
| `node-ts-dev` | Node, TS backend, NestJS, Prisma, APIs, queues |
| `react-ts-dev` | React, Next.js, Tailwind, hooks, UI |
| `python-dev` | Python, FastAPI, automation, AI pipelines |
| `gamedev-dev` | game loop, ECS, physics, shaders, input, perf |
| `reviewer` | diff + gate + security → `PASS` or `file:line — error` |
- Skills: ON DEMAND. Read `~/.hx/skills/<group>/<name>.md` only when the phase needs it. Never preload.
- Library (zero cost until needed): stack with no agent in the table (`Cargo.toml`→rust, `go.mod`→go, `pom.xml`/`build.gradle`→java/kotlin, `pubspec.yaml`→flutter…) or a missing `subagent_type` → if it exists, `ls ~/.claude/_library/{agents,commands,rules/ecc}` and read only that stack's `.md` as instructions (inline or in the subagent prompt). Never move it back to `~/.claude/agents` unless asked.
- Pause only on: critical ambiguity, failure after 2 attempts, before push/PR.

## 5. Quality
- Done = `bash ~/.hx/scripts/gate.sh` with a fresh exit 0 in this round. Without it, do not claim done.
- Test only new/changed paths of the diff (`quality/lean-test`).
- Bug: root cause before editing; 3 strikes → stop and report (`core/systematic-debugging`).
- Surgical edits: never rewrite a whole file to change a section.
- No secrets in code; validate input at the boundary; handle errors explicitly.

## 6. Org mode (private corporate module, optional)
Active if `org_enabled: true` in `~/.hx/config.yaml` AND (remote matches the preset `remote_pattern` OR local `CLAUDE.md` mentions `claude_md_marker`). Check: `bash ~/.hx/hooks/org-only.sh --check`.
- Private preset: `~/.hx/vendor/org-preset/hx-org.yaml` (`phases`, `phase_path`, `branch_regex`…); company flow in `~/.hx/vendor/org/`.
- Lazy phases: read only the current phase file. `/oc` stays ignored.

## 7. Git and backlog
- Conventional commits (`feat|fix|refactor|chore|docs|test|perf|ci`). Never mention Claude/Codex/AI in commits or PRs; no `Co-Authored-By`.
- Commit/push/PR only after confirmation.
- Azure DevOps: MCP `azure-devops` (WI, PR, comments). GitHub: GitHub MCP or `gh`.

## 8. Commands
Claude: native `/hx…`. Codex & Antigravity: `$hx*` skills in `~/.agents/skills/` (Antigravity also accepts `/hx…`). Plain text `/hx…` → read `~/.hx/commands/<file>.md` and run it.
- `/hx <input>` → `hx.md` · `/hx:fix <error>` → `hx-fix.md` · `/hx:pre-pr` → `hx-pre-pr.md`
- `/hx:test` → `hx-test.md` · `/hx:game <feature>` → `hx-game.md` · `/hx:clean-legacy` → `hx-clean-legacy.md`
- `/hx:continue [name]` → `hx-continue.md` · `/hx:evolve [symptom]` → `hx-evolve.md`
- `/hx:org <phase> <id>` → `hx-org.md` (only with `org_enabled: true`)

## 9. Codex & Antigravity
- Codex (`~/.codex/agents/*.toml`): Read→`sed -n`/`cat`, Grep/Glob→`rg`, Edit/Write→`apply_patch`, Bash→shell, Agent→subagent.
- Antigravity (`~/.gemini/config/plugins/hx/`): Read→`read_file`, Edit→`edit_file`, Write→`write_file`, Bash→`run_command`, Agent→`invoke_subagent`.

## 10. Maintenance
- `python3 ~/.hx/scripts/install.py` (first time / org module / mods) · `python3 ~/.hx/scripts/update.py` (new versions) · `python3 ~/.hx/scripts/sync.py [--dry-run]` (after editing `~/.hx`).
- Token usage: `python3 ~/.hx/scripts/measure.py baseline|sessions`.
- UI mods (0 tokens): `python3 ~/.hx/scripts/mod.py list|install|remove <name>`.
- Windows without Developer Mode: links become hardlinks/copies → run `sync.py` after editing.
