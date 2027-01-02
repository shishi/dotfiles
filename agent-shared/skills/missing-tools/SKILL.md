---
name: missing-tools
description: command not found や実行ツール・言語サーバーの不足が判明したら、導入方法を決める前に使います。プロジェクトの devShell / direnv での解決や CLI の一時実行、別端末での手順の案内だけでも対象です。
---

# 実行ツールの不足を解決する

## プロジェクトの環境

1. repo のセットアップ手順・flake / shell 定義・`.envrc` と CI から、そのツールを供給する環境を確かめます。
   その環境での実行方法は、[作業環境の選び方](../kata/references/changes.md#作業環境)に従います。
2. 非対話シェル・WSL・LSP の PATH 継承が関係する場合は、
   [devShell のプロセス環境](references/devshell.md) を読みます。

プロジェクトの環境が無い場所 (repo の外のディレクトリ・ssh で入った別のマシンなど) で足りない場合は、
その場所で使える一時実行の経路 (Nix の一時実行・CLI が提供する一時 runner) を調べて使います。

## Nix を使えない Windows

プロジェクトの既存環境で解決しない場合は、CLI が提供する一時 runner があれば使います。
既存の許可範囲にある通常のアプリ導入が必要なら Scoop を優先し、利用できなければ winget を検討します。
これは永続的な変更です。machine scope・UAC・再起動の必要性も操作前に確認します。

新規の shell で PATH が変わる場合は、導入した実ファイルと新旧プロセスを分けて確認します。
既存の package manager・導入実体・レジストリを調べずに再インストールしません。
