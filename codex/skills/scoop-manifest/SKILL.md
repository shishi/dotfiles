---
name: scoop-manifest
description: Scoop manifest の checkver・autoupdate・hash・extract_dir を変更するときや、その自動更新の不具合を調べるときに使います。通常の Scoop インストール・利用だけでは使いません。
---

# Scoop manifest の自動更新を検証する

1. 実行中の Scoop と bucket の版、対象 manifest と未コミット変更を確認します。対応する全 architecture の `url`・`hash`・`extract_dir` と `autoupdate` の配置を控えます。
2. manifest と必要な補助ファイルを一時ディレクトリへコピーします。既存の `checkver.ps1` で `checkver.ps1 -Dir <コピー先> -App <対象名> -Update -ForceUpdate` を実行します。`-Update` は manifest を書き換えるため、`-Dir` にはコピー先の絶対パスを指定します。取得先への通信とキャッシュ書き込みも発生します。
3. 生成差分を各 architecture のインストール時の値と照合します。配布アーカイブの一覧と実際の展開先に必要な実行ファイルがあるか確認します。バイト単位で一致しても、分かるのは現在版の差分だけです。確認した変更を repo の manifest へ反映し、対象外の差分がないか見ます。

## 生成差分を読み解く

| 症状 | 照合する内容 |
|---|---|
| URL や展開先の変数が残る | `substitute` は文字列置換です。標準キーは `$version` で、`${version}` とは一致しません。`$cleanVersion_64bit` のような文字列はキーとその後に残る接尾辞として読みます。 |
| 値が更新されない、古い値でインストールされる | `hash` 以外は値とテンプレートが両方 top-level ならそこで更新します。それ以外は architecture ごとの値を探し、テンプレートは arch 側、top-level の順に探します。値だけが top-level でテンプレートが arch 側にしかない場合を確認します。両方に値があれば、インストール時に arch 側の古い値が優先されることがあります。`hash` は別分岐です。 |
| 展開結果が空 | 存在しない `extract_dir` を指定しても 7-Zip が 0 件で成功終了する場合があります。展開物を確認します。 |
| hash が変わった | 公開 checksum を使ったか、ダウンロードしたバイトから計算したかを調べます。後者の場合も正規資材かどうかは配布元と通信経路で確認します。 |

置換と配置は実行版の実装を優先します。[core.ps1](https://github.com/ScoopInstaller/Scoop/blob/master/lib/core.ps1)、[autoupdate.ps1](https://github.com/ScoopInstaller/Scoop/blob/master/lib/autoupdate.ps1)

## release 直後に hash が一致しないとき

manifest の更新時刻と資材の公開完了を、asset ID・size・state・digest・取得結果と、CI / Excavator のログで照合します。`created_at` と `updated_at` の近さだけでは差し替えや転送未完了は分かりません。

version が既に最新だと通常の更新で hash を再計算しない場合があります。資材の完成後に一時コピーで `-ForceUpdate` し、生成した hash と実物を照合します。根拠なく手書きで置き換えません。
