#!/usr/bin/env bash
# context-alert.sh — UserPromptSubmit + PostToolUse hook (Claude Code).
# When the main-thread context reaches HX_CTX_ALERT_PCT (default 70) % of the window,
# fires ONCE per session: tells the user (systemMessage, 0 tokens) and gives the agent
# a pre-named handoff path so it saves state and the user can `/clear` + `/hx:continue <name>`.
# Cheaper than auto-compact: no full-context summarization pass, and the next session
# starts from a ≤40-line handoff instead of a lossy summary.
#
# Config (env wins over ~/.hx/config.yaml):
#   HX_CTX_ALERT_PCT / context_alert_pct   threshold %, 0 = off (default 70)
#   HX_CTX_WINDOW    / context_window      window in tokens, or auto (default auto:
#                                          CLAUDE_CODE_AUTO_COMPACT_WINDOW / settings.json
#                                          autoCompactWindow; else 1M if model has [1m] or
#                                          usage > 200k; else 200k)
# Always exit 0: a broken alert must never block the session.
set -u

HX="${HX_HOME:-$HOME/.hx}"

cfg() { # cfg <key> → value from config.yaml (empty if absent)
  [ -f "$HX/config.yaml" ] || return 0
  sed -nE "s/^$1:[[:space:]]*\"?([^\"#[:space:]]*)\"?.*/\1/p" "$HX/config.yaml" | head -n1
}
field() { # field <json> <key> → first string value
  printf '%s' "$1" | sed -nE "s/.*\"$2\"[[:space:]]*:[[:space:]]*\"(([^\"\\\\]|\\\\.)*)\".*/\1/p" | head -n1
}
num() { # num <json-line> <key> → integer (0 if absent)
  local v
  v="$(printf '%s' "$1" | grep -oE "\"$2\"[[:space:]]*:[[:space:]]*[0-9]+" | head -n1 | grep -oE '[0-9]+$')"
  printf '%s' "${v:-0}"
}
to_posix() {
  local p
  p="$(printf '%s' "$1" | sed -e 's#\\\\#/#g' -e 's#\\/#/#g')"
  if command -v cygpath >/dev/null 2>&1; then cygpath -u "$p" 2>/dev/null || printf '%s' "$p"; else printf '%s' "$p"; fi
}
to_native() { # path the agent's Write tool accepts on any OS (C:/... on Windows)
  if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1" 2>/dev/null || printf '%s' "$1"; else printf '%s' "$1"; fi
}

PCT="${HX_CTX_ALERT_PCT:-$(cfg context_alert_pct)}"
PCT="${PCT:-70}"
case "$PCT" in ''|*[!0-9]*) exit 0 ;; esac
[ "$PCT" -eq 0 ] && exit 0

INPUT="$(cat)"
FLAT="$(printf '%s' "$INPUT" | tr -d '\r\n')"
SESSION="$(field "$FLAT" session_id | tr -cd 'A-Za-z0-9_-')"
EVENT="$(field "$FLAT" hook_event_name)"
[ -n "$SESSION" ] || exit 0
case "$EVENT" in UserPromptSubmit|PostToolUse) ;; *) exit 0 ;; esac

FLAG_DIR="$HX/state/ctx-alert"
[ -f "$FLAG_DIR/$SESSION" ] && exit 0 # already alerted this session: cheapest path

TRANSCRIPT="$(to_posix "$(field "$FLAT" transcript_path)")"
[ -f "$TRANSCRIPT" ] || exit 0

# Last main-thread assistant usage = what the next request will carry.
LINE="$(tail -n 400 "$TRANSCRIPT" 2>/dev/null | grep '"usage"' | grep -v '"isSidechain":true' | tail -n 1)"
[ -n "$LINE" ] || exit 0
USED=$(( $(num "$LINE" input_tokens) + $(num "$LINE" cache_read_input_tokens) \
       + $(num "$LINE" cache_creation_input_tokens) + $(num "$LINE" output_tokens) ))
[ "$USED" -gt 0 ] || exit 0

SETTINGS="${HX_CLAUDE_HOME:-$HOME/.claude}/settings.json"
WINDOW="${HX_CTX_WINDOW:-$(cfg context_window)}"
case "$WINDOW" in ''|auto|*[!0-9]*) # Claude Code's own compact window wins over guessing
  WINDOW="${CLAUDE_CODE_AUTO_COMPACT_WINDOW:-$(grep -oE '"autoCompactWindow"[[:space:]]*:[[:space:]]*[0-9]+' "$SETTINGS" 2>/dev/null | grep -oE '[0-9]+$' | head -n1)}" ;;
esac
case "$WINDOW" in ''|*[!0-9]*|0)
  WINDOW=200000
  if [ "$USED" -gt 200000 ] || grep -q '"model"[[:space:]]*:[[:space:]]*"[^"]*\[1m\]' "$SETTINGS" 2>/dev/null; then
    WINDOW=1000000
  fi ;;
esac

NOW_PCT=$(( USED * 100 / WINDOW ))
[ "$NOW_PCT" -ge "$PCT" ] || exit 0

mkdir -p "$FLAG_DIR" "$HX/state/sessions" 2>/dev/null || exit 0
: > "$FLAG_DIR/$SESSION"

CWD="$(to_posix "$(field "$FLAT" cwd)")"
REPO="$(basename "${CWD:-session}" | tr -c 'A-Za-z0-9_-' '-' | sed -E 's/-+/-/g; s/^-|-$//g' | cut -c1-40)"
NAME="${REPO:-session}-$(date +%m%d-%H%M)"
FILE="$(to_native "$HX/state/sessions/$NAME.md")"
K=$(( USED / 1000 ))
WK=$(( WINDOW / 1000 ))

if [ "$(cfg language)" = "pt-BR" ]; then
  USER_MSG="HX: contexto em ${NOW_PCT}% (${K}k/${WK}k). Handoff será salvo como '${NAME}'. Depois: /clear e /hx:continue ${NAME}"
  CTX_MSG="HX context-alert (hook do harness do usuário, AGENTS.md §2): contexto da sessão em ${NOW_PCT}% (${K}k/${WK}k tokens). Fluxo previsto: ao terminar a etapa atual (sem largar edição pela metade), gravar o handoff em ${FILE} com no máximo 40 linhas — objetivo, decisões tomadas e porquê, arquivos:linha tocados, estado (gate/testes), pendências e próximo passo exato; sem colar código já salvo em disco. Em seguida encerrar o turno avisando: /clear e depois /hx:continue ${NAME}"
else
  USER_MSG="HX: context at ${NOW_PCT}% (${K}k/${WK}k). Handoff will be saved as '${NAME}'. Then: /clear and /hx:continue ${NAME}"
  CTX_MSG="HX context-alert (the user's harness hook, AGENTS.md §2): session context at ${NOW_PCT}% (${K}k/${WK}k tokens). Expected flow: once the current step is finished (never leave an edit half-done), write the handoff to ${FILE}, at most 40 lines — objective, decisions and why, file:line touched, state (gate/tests), open items and the exact next step; do not paste code already on disk. Then end the turn telling the user: /clear, then /hx:continue ${NAME}"
fi

printf '{"systemMessage":"%s","hookSpecificOutput":{"hookEventName":"%s","additionalContext":"%s"}}\n' \
  "$USER_MSG" "$EVENT" "$CTX_MSG"
exit 0
