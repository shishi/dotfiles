#!/usr/bin/env bash
# test-os: windows
# setup.ps1 は PowerShell 用の入口。setup.sh を直接実行した場合と結果が一致することを確かめる。
exec bash "$(dirname "$0")/setup-home-links.sh" --entries
