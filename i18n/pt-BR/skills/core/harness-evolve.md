# Skill: harness-evolve (Protocolo Harness²)
Autoaperfeiçoamento recursivo do harness em 2 níveis inspirado no `google-research/harness2`, rodando 100% local e sem API keys pagas no Claude Code, Codex CLI e Antigravity.

## Árvore de Componentes (`c1..c8` → `~/.hx/`)
- `c1` **System Prompt**: `AGENTS.md` + `i18n/pt-BR/AGENTS.md` (maior sensibilidade de tokens — última opção).
- `c2` **Guardrails**: `hooks/*.sh` + `hooks/agy-hook.py` (bloqueio determinístico, 0 token de prompt).
- `c3` **Memória**: `i18n/pt-BR/skills/core/memory-distill.md` (+ inglês), MCP `ai-memory`, `fallback-memory.jsonl`.
- `c4` **Tool Guidance**: `scripts/sync.py` (`CODEX_TOOL_MAP`, `AGY_TOOL_MAP`).
- `c5` **Subagentes**: `agents/*.md` + `i18n/pt-BR/agents/*.md`.
- `c6` **Skills e Comandos**: `i18n/pt-BR/skills/**/*.md`, `i18n/pt-BR/commands/*.md` (+ inglês) — sob demanda, custo 0 no baseline.
- `c7` **Scripts**: `scripts/gate.sh`, `scripts/*.py`.
- `c8` **Plugins / Mods**: `mods/**` + manifesto do plugin Antigravity em `sync.py`.

## Regras de Execução
1. **Prefira `c2`/`c6`/`c7` a `c1`**: hook, script ou skill sob demanda custa ~0 token fixo; texto em `AGENTS.md` cobra pedágio em todo turno nas 3 ferramentas.
2. **Nunca repita hipóteses rejeitadas**: leia `PRIOR_LESSONS` do `evolve.py context` (e busque `hx/evolve` no `ai-memory`) antes de propor edições.
3. **Paridade bilíngue estrita**: qualquer edição em `AGENTS.md`, `agents/`, `commands/` ou `skills/` DEVE atualizar a raiz em inglês e `i18n/pt-BR/` no mesmo candidato. Nos arquivos de `i18n/pt-BR/` (exceto `AGENTS.md`), aponte sempre para `~/.hx/i18n/pt-BR/...`.
4. **Isolamento e branch separada**: edite SÓ em `~/.hx/state/evolve/<run_id>/cand-N/`. A promoção (`evolve.py promote <run_id> --apply`) cria branch separada (`evolve/<run_id>` ou `--branch <nome>`) em `~/.hx` e exige confirmação do usuário antes.
5. **Opção Cross-CLI**: com `claude` e `codex` autenticados na máquina, `python3 ~/.hx/scripts/evolve.py run --symptom "<meta>" --runner dual` propõe `cand-1` via Claude Code e `cand-2` via Codex CLI, faz o probe determinístico nos dois e compõe o vencedor.
