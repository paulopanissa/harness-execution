---
description: Retoma a sessão a partir do handoff salvo pelo alerta de contexto
argument-hint: [nome do handoff — vazio = mais recente]
---
Handoff: $ARGUMENTS

1. Arquivo: `~/.hx/state/sessions/$ARGUMENTS.md`. Argumento vazio → arquivo mais novo em `~/.hx/state/sessions/` (`ls -t | head -n1`). Não achou → listar os 5 nomes mais novos e parar.
2. Ler o handoff inteiro (≤ 40 linhas). Ele é a única fonte: não reler o transcript antigo nem re-explorar o repo.
3. Reidratar cirúrgico: só os ranges `arquivo:linha` citados no handoff, e só os que o próximo passo exige.
4. Seguir do "próximo passo" no fluxo HX normal (§4–§5): `gate.sh` antes de declarar pronto.

Saída (≤ 8 linhas): `RETOMADO <nome>` · objetivo · próximo passo em execução.
