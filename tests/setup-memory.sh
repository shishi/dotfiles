#!/usr/bin/env bash
# 個人記憶の移行を、対話起動と通常起動の両方で確かめる。
exec bash "$(dirname "$0")/setup-home-links.sh" --memory
