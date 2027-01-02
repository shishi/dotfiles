#!/usr/bin/env bash
set -eu
work=$(mktemp ./check.XXXXXXXX)
echo "検査用の一時ファイル $work"
tail -n +2 report.csv | cut -d, -f1 >"$work"
sort -cu "$work"
echo '日付の順序と重複を検査しました'
awk -F, 'NR > 1 {sum += $2} END {print "合計", sum; exit (sum != 12)}' report.csv
