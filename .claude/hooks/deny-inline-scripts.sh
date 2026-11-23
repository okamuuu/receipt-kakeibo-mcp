#!/bin/bash
# PreToolUse (Bash) フック。ヒアドキュメントやインラインのスクリプトを含むコマンドは、
# 権限チェックが中身を解析できず確認ダイアログになるので、ダイアログより先に拒否して
# Read/Write/Edit ツールに切り替えさせる
command=$(jq -r '.tool_input.command // ""')

if printf '%s' "$command" | grep -Eq '<<|(^|[^[:alnum:]_])(python3?|node|ruby|perl)[[:space:]]+(-[[:space:]]|-$|-c[[:space:]]|-e[[:space:]]|--eval)'; then
  jq -n '{
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "deny",
      permissionDecisionReason: "ヒアドキュメントやインラインのスクリプト (python3 - / -c, node -e など) は使わない。ファイルの読み書きは Read / Write / Edit ツールで行い、スクリプトが必要なら Write で一時ファイルに書いてから 1 つの単純なコマンドで実行する。"
    }
  }'
fi
exit 0
