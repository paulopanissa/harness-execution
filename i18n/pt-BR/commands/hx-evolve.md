---
description: Evolução recursiva do harness (Propose, Probe, Compose, biblioteca)
argument-hint: [sintoma | falha repetida | componente alvo c1..c8]
---
Alvo: $ARGUMENTS

1. Ler `~/.hx/i18n/pt-BR/skills/core/harness-evolve.md` e seguir.
2. **Contexto**: `python3 ~/.hx/scripts/evolve.py context --symptom "$ARGUMENTS"` (lê `gate-last-fail.log`, baseline de tokens e lições anteriores da biblioteca; consultar também `ai-memory` por `hx/evolve`).
3. **Init**: `python3 ~/.hx/scripts/evolve.py init --symptom "$ARGUMENTS" --candidates 2` → nunca editar `~/.hx` direto; editar SÓ dentro de `cand-1` e `cand-2` (manter paridade estrita `en` + `i18n/pt-BR/`).
4. **Propose (contrastivo)**:
   - `cand-1`: ângulo determinístico em hook/script/mapa de tools (`c2`, `c4`, `c7`) quando couber, senão o fix estrutural mais enxuto.
   - `cand-2`: ângulo cirúrgico em regra/agente/skill (`c1`, `c5`, `c6`) com delta mínimo de tokens sempre carregados.
   - *(Alternativa headless opcional via CLIs logados: `python3 ~/.hx/scripts/evolve.py run --symptom "$ARGUMENTS" --runner auto`)*
5. **Probe**: `python3 ~/.hx/scripts/evolve.py probe <run_id>` (valida diff, paridade `en`/`pt-BR`, `sync.py` + `validate` isolado nos 3 alvos e orçamento de tokens ≤ +150).
6. **Compose**: `python3 ~/.hx/scripts/evolve.py compose <run_id> --merge-disjoint`. Nenhum passou → registrar rejeição (`evolve.py promote <run_id> --outcome rejected --lesson "..."`), PARAR e reportar.
7. **Pausar para confirmação**: mostrar resumo do `composed.patch` e perguntar antes de `python3 ~/.hx/scripts/evolve.py promote <run_id> --apply --sync --lesson "..."` (cria branch separada `evolve/<run_id>` em `~/.hx`) + gravar lição no `ai-memory` (`hx/evolve`).

Saída (≤ 15 linhas): `RUN_ID` · `SINTOMA` · `CANDIDATOS (scores)` · `VENCEDOR (componentes, delta tokens)` · `ARQUIVOS` · `BIBLIOTECA` · `CMD APPLY`.
