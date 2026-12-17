---
description: Recursive harness evolution (Propose, Probe, Compose, library)
argument-hint: [symptom | repeated failure | target component c1..c8]
---
Target: $ARGUMENTS

1. Read `~/.hx/skills/core/harness-evolve.md` and follow it.
2. **Context**: `python3 ~/.hx/scripts/evolve.py context --symptom "$ARGUMENTS"` (reads `gate-last-fail.log`, token baseline and prior library lessons; also query `ai-memory` for `hx/evolve`).
3. **Init**: `python3 ~/.hx/scripts/evolve.py init --symptom "$ARGUMENTS" --candidates 2` → never edit `~/.hx` directly; edit only inside `cand-1` and `cand-2` (keep strict `en` + `i18n/pt-BR/` parity).
4. **Propose (contrastive)**:
   - `cand-1`: deterministic guardrail/hook/script angle (`c2`, `c4`, `c7`) when applicable, else tightest structural fix.
   - `cand-2`: surgical prompt/agent/skill angle (`c1`, `c5`, `c6`) with minimal always-loaded token delta.
   - *(Optional headless alternative via logged-in CLIs: `python3 ~/.hx/scripts/evolve.py run --symptom "$ARGUMENTS" --runner auto`)*
5. **Probe**: `python3 ~/.hx/scripts/evolve.py probe <run_id>` (checks diff, `en`/`pt-BR` parity, isolated 3-tool `sync.py` + `validate`, and token budget ≤ +150).
6. **Compose**: `python3 ~/.hx/scripts/evolve.py compose <run_id> --merge-disjoint`. If none pass → record rejection (`evolve.py promote <run_id> --outcome rejected --lesson "..."`), STOP and report.
7. **Pause for confirmation**: show `composed.patch` summary and ask before `python3 ~/.hx/scripts/evolve.py promote <run_id> --apply --sync --lesson "..."` (creates separate branch `evolve/<run_id>` in `~/.hx`) + store lesson in `ai-memory` (`hx/evolve`).

Output (≤ 15 lines): `RUN_ID` · `SYMPTOM` · `CANDIDATES (scores)` · `WINNER (components, token delta)` · `FILES` · `LIBRARY` · `APPLY CMD`.
