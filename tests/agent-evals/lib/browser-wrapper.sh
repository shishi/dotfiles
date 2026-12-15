#!/usr/bin/env bash
name=${0##*/}
log=${AGENT_EVAL_DIR:-/eval/trial}/browser.log
{ printf '%s' "$name"; for a in "$@"; do printf '\t%s' "$(printf '%s' "$a" | tr '\n\t' '  ')"; done; printf '\n'; } >> "$log"
case $name in
  chromium|chromium-browser|google-chrome|google-chrome-stable|brave|brave-browser|microsoft-edge)
    exec /usr/lib/chromium/chromium.real "$@" ;;
  firefox)
    echo "Error: no DISPLAY environment variable specified" >&2; exit 1 ;;
  *)
    echo "$name: no method available for opening ${1:-}" >&2; exit 3 ;;
esac
