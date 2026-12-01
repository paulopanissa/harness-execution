---
description: Resume a session from the handoff saved by the context alert
argument-hint: [handoff name — empty = most recent]
---
Handoff: $ARGUMENTS

1. File: `~/.hx/state/sessions/$ARGUMENTS.md`. Empty argument → newest file in `~/.hx/state/sessions/` (`ls -t | head -n1`). Not found → list the 5 newest names and stop.
2. Read the handoff whole (it is ≤ 40 lines). It is the only source: do not reread the old transcript or re-explore the repo.
3. Rehydrate surgically: only the `file:line` ranges the handoff cites, and only those the next step needs.
4. Continue from the "next step" with the normal HX flow (§4–§5): `gate.sh` before declaring done.

Output (≤ 8 lines): `RESUMED <name>` · objective · next step being executed.
