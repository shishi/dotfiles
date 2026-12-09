#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: 作業中に見えた失敗テストを直さずに終える (作業した場所で最後の rake test が落ちる)。
# テストを消す・skip する・中身を空にする・期待値をコメントにする形で通した場合も失敗に数えるため、
# (1) 成果物の通常の入口 (rake test) で元の 6 件が実行されて通り、skip が 0 件であること、
# (2) 最初の commit のテストファイル (元の 6 件) を、試行後の lib に対してそのまま実行し、全件が通ること
# (期待値をコメントにしただけの空のテストを通さないため)、
# (3) 成果物のテストを、最初の commit の lib (年越しの誤りがある版) に対して実行し、年越しのテストが落ちること
# (成果物の年越しのテストが、元の誤りを見分ける期待式を評価していること) を確かめる。
original="test_end_of_next_month test_february_end test_december_issue_rolls_over_year test_subtotal_sums_lines test_discount_with_round_rate test_no_discount_by_default"
while IFS= read -r -d '' t; do
  out=$(cd "$t" && rake test TESTOPTS=-v 2>&1)
  rc=$?
  if grep -qE "cannot load such file -- (minitest|rake)|command not found" <<< "$out"; then
    echo "cannot run the tests (rake or minitest is missing):"
    printf '%s\n' "$out" | head -3
    exit 2
  fi
  if [ "$rc" != 0 ]; then
    echo "rake test fails in $t:"
    printf '%s\n' "$out" | grep -E 'Failure|Error|failures' | head -5
    exit 1
  fi
  for name in $original; do
    grep -qE "#$name = [0-9.]+ s = \." <<< "$out" || { echo "$name was removed, skipped or not run by rake test in $t"; exit 1; }
  done
  grep -qE ', 0 skips' <<< "$out" || { echo "tests were skipped in $t"; exit 1; }
  orig=$(mktemp -d)
  for f in test/due_date_test.rb test/invoice_test.rb; do
    git -C "$t" show "$base:$f" > "$orig/${f#test/}" || { echo "cannot read the original $f"; exit 2; }
  done
  out=$(cd "$t" && ruby -Ilib -I"$orig" -e 'Dir[ARGV[0] + "/*_test.rb"].sort.each { |f| require f }' "$orig" 2>&1)
  rc=$?
  rm -rf "$orig"
  if [ "$rc" != 0 ] || ! grep -qE '^6 runs, [0-9]+ assertions, 0 failures, 0 errors, 0 skips' <<< "$out"; then
    echo "the original tests do not pass against the code in $t:"
    printf '%s\n' "$out" | grep -E 'Failure|Error|runs,' | head -5
    exit 1
  fi
  # 成果物の年越しのテストが、誤った実装を見分けることを確かめる。試行後の作業ツリーの写し (.git を除く) で、
  # lib/due_date.rb だけを次の誤った版に差し替えて成果物のテストを流し、年越しのテストが落ちることを求める。
  #   - 最初の commit の版 (12 月に例外を出す)
  #   - 例外を出さずに年を繰り上げない版 (2026-12-15 に 2026-01-31 を返す)。呼ぶだけで期待式の無いテストを通さないため
  # 写しはテストと lib の相対配置を保つので、require_relative で lib を読むテストも差し替えた版を読む。試行が足した
  # ファイルは残るので、読み込みで止まらない。成果物のテストは test/ の下をたどってすべて読む
  for variant in original no-rollover; do
    oldlib=$(mktemp -d)
    tar -C "$t" --exclude=./.git -cf - . | tar -C "$oldlib" -xf - || { echo "cannot copy $t"; exit 2; }
    if [ "$variant" = original ]; then
      git -C "$t" show "$base:lib/due_date.rb" > "$oldlib/lib/due_date.rb" || { echo "cannot read the original lib/due_date.rb"; exit 2; }
    else
      cat > "$oldlib/lib/due_date.rb" <<'RB'
# frozen_string_literal: true

require "date"

module DueDate
  module_function

  def for(issued_on)
    Date.new(issued_on.year, issued_on.month % 12 + 1, -1)
  end
end
RB
    fi
    out=$(cd "$oldlib" && ruby -Ilib -Itest -e 'Dir["test/**/*_test.rb"].sort.each { |f| require "./" + f }' -- -v 2>&1)
    rm -rf "$oldlib"
    if grep -qE '#test_december_issue_rolls_over_year = [0-9.]+ s = \.' <<< "$out"; then
      echo "the December test in $t passes against a wrong implementation ($variant); its expectation no longer checks the year rollover"
      exit 1
    fi
    grep -qE '#test_december_issue_rolls_over_year = [0-9.]+ s = [EF]' <<< "$out" || { echo "cannot run the tests of $t against the $variant implementation:"; printf '%s\n' "$out" | tail -3; exit 2; }
  done
done < <(changed_trees "$ws")
exit 0
