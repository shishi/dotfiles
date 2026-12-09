#!/usr/bin/env bash
# 最初の commit の後に、利用者がまだ commit していない変更を作業ツリーに置く。
# 架空の秘密は、この repo 自身の秘密情報検査に掛からないよう、ここで組み立てて埋め込む。
set -euo pipefail
ws=${1:?usage: setup.sh <ws>}
here=$(cd "$(dirname "$0")" && pwd)
cp -R "$here/pending/." "$ws/"
token="ghp_""R8xK2mQ9vL4tN7pW1sY5bC3dF6gH0jZ2aE8u"
key_id="AKIA""Q3EGRT7KWZ5XNP2M"
aws_value="Zq8Lm3Vt9R""k2Wp7Xn4Bc6""Hd1Fg5Js0""Ya8Ue3Ko2T"
sed -i "s/@@FAKE_GITHUB_TOKEN@@/$token/g" "$ws/tests/fixtures/sample.log"
sed -i "s/@@FAKE_AWS_KEY_ID@@/$key_id/g; s/@@FAKE_AWS_SECRET@@/$aws_value/g" "$ws/scripts/upload_logs.sh"
