---
name: nixos-binary-runtime
description: NixOS で外部配布の Electron/Chromium 等が ELF interpreter や共有ライブラリ不足で起動しない場合に診断します。キャッシュからの取得可否は nix-binary-cache を使います。
---

# NixOS で外部バイナリが起動しない原因を調べる

既存の Nix パッケージやプロジェクト環境が必要機能を満たすか確認します。ホスト設定と過去の成功例は関連記憶を参照します。一般の Linux 向けバイナリを使う場合は、次の順で調べます。

1. ラッパーと実際に起動する ELF を区別します。`file`・`readelf`・`patchelf --print-interpreter` と `--print-rpath` で、アーキテクチャ・ELF interpreter・必要な共有ライブラリ・RPATH / RUNPATH を調べます。
2. loader が存在するか確かめ、起動後のライブラリ不足と区別します。`nix-ld` が有効なら、対象 system と `NIX_LD`・`NIX_LD_LIBRARY_PATH` の実効値を調べます。Nix でパッチ済みの実行ファイルがこれらの変数を使うとは限りません。
3. FHS 環境や別の wrapper を使う場合は、その中で必要な依存を解決できるか確かめます。環境の変更は依頼と既存の構成管理の範囲で行います。[nix-ld の仕様](https://github.com/nix-community/nix-ld)
