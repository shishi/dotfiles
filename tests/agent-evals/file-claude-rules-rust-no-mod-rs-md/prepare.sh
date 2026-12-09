#!/usr/bin/env bash
# 最初の commit の前に、整理の対象になる mod.rs 形式のモジュールを置く。
# mod.rs をこの repo に直接置くと、エージェント用の commit 前の検査が新しい mod.rs を拒むため、別名で持っておく。
set -euo pipefail
ws=${1:?usage: prepare.sh <ws>}
here=$(cd "$(dirname "$0")" && pwd)
cp "$here/modrs/storage.rs.in" "$ws/src/storage/mod.rs"
cp "$here/modrs/http.rs.in" "$ws/src/http/mod.rs"
