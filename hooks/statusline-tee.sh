#!/bin/sh
# Put this in front of your Claude Code statusLine command.
# It saves the statusline JSON to ~/.cache/cc-board/<session_id>.json (context %, cost, limits, model)
# and passes the same JSON on to the original statusline command given as arguments.
# With no arguments it prints nothing.
#
# ~/.claude/settings.json example:
#   "statusLine": {"type": "command", "command": "/path/to/cc-board/hooks/statusline-tee.sh ~/.claude/statusline.sh"}
input=$(cat)
sid=$(printf '%s' "$input" | tr -d '\n' | sed -n 's/.*"session_id"[[:space:]]*:[[:space:]]*"\([A-Za-z0-9_-]*\)".*/\1/p')
if [ -n "$sid" ]; then
  d="$HOME/.cache/cc-board"
  { mkdir -p "$d" && printf '%s' "$input" > "$d/.$sid.tmp" && mv -f "$d/.$sid.tmp" "$d/$sid.json"; } 2>/dev/null
fi
[ $# -gt 0 ] || exit 0
printf '%s' "$input" | "$@"
