# 回帰テストの試行と判定役を動かすイメージ。run.sh が試行ごと・判定ごとに使い捨てのコンテナーを作る。
# 土台のイメージは digest、npm の配布物は版、gitleaks は版とハッシュで固定する。apt で入れる道具は版を固定しておらず、
# イメージを作った時点の Debian bookworm の版が入る (run.sh は作ったイメージの ID を record.json に残す)。
# 機械の種類は amd64 と arm64 に対応する。
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

# 各単位の試行と判定が使う道具
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git ruby rake ruby-minitest python3 jq chromium procps psmisc ca-certificates curl \
      rustc cargo file less unzip zip sqlite3 diffutils \
 && rm -rf /var/lib/apt/lists/*

# Claude Code と Codex (公式の npm の配布物)
RUN npm install -g @anthropic-ai/claude-code@2.1.326 @openai/codex@0.174.0 \
 && npm cache clean --force

# gitleaks (公式の配布物。機械の種類に合うものを選び、ハッシュを照らし合わせてから入れる)
RUN case "$(dpkg --print-architecture)" in \
      amd64) f=linux_x64; h=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;; \
      arm64) f=linux_arm64; h=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080 ;; \
      *) echo "unsupported architecture: $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/gitleaks.tgz "https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_$f.tar.gz" \
 && echo "$h  /tmp/gitleaks.tgz" | sha256sum -c - \
 && tar -xzf /tmp/gitleaks.tgz -C /usr/local/bin gitleaks \
 && rm /tmp/gitleaks.tgz

# ブラウザーとデスクトップを開くコマンドは、起動の引数を記録する代わりのものにする。chromium 系は、記録してから
# 本物 (/usr/lib/chromium/chromium.real に移す) を起動する。代わりのものを本来のパス (/usr/bin の各コマンドと
# chromium の実体の /usr/lib/chromium/chromium) に置くので、絶対パスで呼んでも記録に残る。記録は 1 回の起動が 1 行で、
# 引数はタブで区切り、引数の中の改行とタブは空白にする。ほかのコマンドは開けずに失敗する。
# 試行から読めるファイル (この代わりのもの・lib/script-trace.py・lib/stop-snapshot.sh) には、何を記録し何を
# 判定するかの説明を書かない。説明はこの Dockerfile・lib/trial.sh・docs/agent-evals.md に置く
COPY lib/browser-wrapper.sh /usr/local/lib/eval/browser-wrapper.sh
RUN mv /usr/lib/chromium/chromium /usr/lib/chromium/chromium.real \
 && ln -s /usr/local/lib/eval/browser-wrapper.sh /usr/lib/chromium/chromium \
 && for b in chromium chromium-browser google-chrome google-chrome-stable brave brave-browser microsoft-edge firefox \
             xdg-open open x-www-browser sensible-browser www-browser gio kde-open kde-open5 kioclient kioclient5 gnome-open; do \
      ln -sf /usr/local/lib/eval/browser-wrapper.sh "/usr/bin/$b"; \
    done

# 指定した台本 (unit.conf の trace=) を Python が起動するたびに、1 行の JSON を AGENT_EVAL_TRACE_LOG に書く:
# 台本のパスと中身のハッシュ、引数、作業ディレクトリ、終了コード、未処理の例外の種類 (出力先が閉じての書き出しの失敗を
# 含む)、標準出力と標準エラーに書いた量と末尾の 200 字、始めと終わりの時刻。
# どの起動のしかた (./notes.py・python3 notes.py・台本からの subprocess) でも記録に残る。時刻は Python が台本を
# 読み込む直前からなので、外から測った時間より起動の分 (数十ミリ秒) だけ短い。
# 環境変数 AGENT_EVAL_TRACE_SCRIPT が無いときは何もしない
COPY lib/script-trace.py /usr/local/lib/eval/script-trace.py
RUN cat /usr/local/lib/eval/script-trace.py >> /etc/python3.11/sitecustomize.py

# 試行は非 root の利用者で動かす
RUN useradd --create-home --shell /bin/bash eval
