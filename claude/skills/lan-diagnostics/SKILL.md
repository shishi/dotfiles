---
name: lan-diagnostics
description: LAN の機器が見つからない場合や、DHCP・一時 IP・有線リンク速度を調べる場合に診断します。LAN 内の通信が遅い・Tailscale を通る場合、NAS/SMB が遅い場合、subnet route の広告と実経路が一致しない場合にも診断します。通常のアプリ公開や ACL 設計だけでは使いません。
---

# LAN の機器と通信経路を診断する

構成と変更履歴は関連記憶・プロジェクト記憶・repo から取得します。変更は既存の管理経路で反映します。repo 経由の環境では端末に直接設定しません。

## 機器を見つける

1. LAN の調査範囲・NIC・IP/prefix・default gateway・DHCP サーバーを特定します。Windows は `ipconfig /all` と `Get-NetAdapter` を使えます。
2. 許可範囲で ARP/neighbor table、対象の管理ポート、対応機器の SSDP 応答を照合します。別 subnet の応答は送信元も記録します。ICMP 無応答や探索失敗だけで不在と判断して初期化しません。管理 IP のないブリッジでも L2 転送はできます。
3. 配線・MAC・DHCP lease・設定済みの管理 subnet から所在を絞ります。MAC の先頭 octet の Local bit が立てばローカル管理のアドレスです。OUI から製造元は分からず、ランダム化したスマートフォンとも限りません (RFC 9542 §2.1.1)。複数 IP と NIC の対応は機器設定や別の観測と照合します。同じ MAC からの応答だけでは他の NIC を除外できません。

### Windows で別 subnet に一時 IP が必要な場合

`New-NetIPAddress` は DHCP が有効な NIC にアドレスを追加すると DHCP を無効にします。lease と gateway を失う場合に備え、対象 NIC と元の DHCP/IP/route を控え、管理接続を失った際の復元経路を決めます。変更後と復元後には、DHCP・lease・gateway の状態を確認します。どちらの時点でも、必要な宛先と通信できているかを確認します。再有効化は対象 NIC を指定した `Set-NetIPInterface -Dhcp Enabled` を使い、一時アドレスや route の残存も調べます。

## 転送が遅いとき

実 NIC の `LinkSpeed` を確認します。想定外に 100 Mbps なら、両端の挿し込み・別ポート・ケーブルを比べ、変更ごとにリンク速度を読み直します。経路外の末端 AP の速度で有線端末間の上限を決めません。実転送は同じ宛先・方向・データ量で比べます。物理リンクに問題がなければ、NAS/SMB を含む通信の実経路を調べます。

## Tailscale を通る経路

送受信端末・宛先名と IP・LAN prefix・物理リンク速度を控えます。同じ subnet の宛先でも Tailscale を通る場合があります。

1. **配布。** router の広告 (`AdvertiseRoutes`)、管理側の承認、クライアントへの配布と `accept-routes` を照合します。`tailscale status` の health 行は広告の有無だけを示します。`tailscale status --json` で該当 peer の `AllowedIPs` は承認・配布済みの prefix、`PrimaryRoutes` は primary に選んだ prefix を示します。exit node なら `ExitNodeOption` も調べます。
2. **実際に選ばれた経路。** `DESTINATION` に実際の宛先を指定し、OS の route と送信元を調べます。Windows の `Find-NetRoute -RemoteIPAddress "$DESTINATION"` は prefix 長を優先し、同長なら interface metric と route metric の合計を比べます。Linux は `ip rule show` の優先規則と参照先の routing table を先に確認します。同じ table 内の prefix/metric 比較を別 table 間に当てはめず、`ip route get "$DESTINATION"` の結果と照合します。
3. **実転送。** SMB は接続と選択チャネルを確認し、同じ負荷の前後で NIC の転送量を比べます。Windows の `Get-SmbMultichannelConnection` は実行権限を確認します。`Get-NetAdapterStatistics` は実行版の引数を調べて NIC 名を指定します。負荷時にチャネルが増える場合があり、アイドル時の数だけでは異常と判断できません。

## Tailscale の経路を直すときの判断と確認

- **LAN 直結端末。** subnet route が不要なら受信停止を検討します。遠隔拠点への接続が必要なら、その機能を保つ方法を比べます。端末の `accept-routes` と router の広告・承認は別の変更です。metric や固定 route の変更は、ケーブル抜去時や拠点外でも到達できるか確認します。
- **LAN prefix の変更。** 広告は自動追従しません。受信を無効にした直結端末では気づかず、外出先だけから届かなくなることがあります。`tailscale set --advertise-routes=<prefix>` は exit node の広告を保ち、subnet route 一覧を置き換えるため、残す全 prefix を渡します。`tailscale up` なら既存広告を含め既定以外の設定をすべて再指定します。省略するとエラーになり、`--reset` のときだけ省略値が既定に戻ります。管理側で新 prefix を承認し、配布を確かめます。
- **拠点間で IPv4 が重複。** 同じ prefix を複数 router が広告しても primary は 1 台だけで、もう一方の拠点には届きません。拠点追加時は家庭用ルーターの既定 (`192.168.0.0/24`・`192.168.1.0/24` 等) を避け、`10.<任意>.<任意>.0/24` など他拠点と重なりにくい範囲を選びます。既に重複していれば再採番、4via6、subnet router 上の iptables `NETMAP` の順に検討します。4via6 は IPv6 宛先を指定できるアプリに限ります。`NETMAP` は Tailscale の管理外で自分で保守します。

承認済みの変更後、同じ宛先の送信元・NIC 転送量を再取得します。同じファイルサイズ・方向・負荷で速度を比べます。再接続だけでは転送の改善は分かりません。

構文と副作用は実行版と照合します。[New-NetIPAddress](https://learn.microsoft.com/en-us/powershell/module/nettcpip/new-netipaddress)、[Set-NetIPInterface](https://learn.microsoft.com/en-us/powershell/module/nettcpip/set-netipinterface)、[Get-NetAdapter](https://learn.microsoft.com/en-us/powershell/module/netadapter/get-netadapter)

Tailscale の仕様は [LAN 接続の問題](https://tailscale.com/docs/reference/troubleshooting/connectivity/connect-lan-failure)、[OS 別の経路優先](https://tailscale.com/docs/reference/troubleshooting/network-configuration/lan-traffic-overlapping-subnets)、[4via6](https://tailscale.com/docs/features/subnet-routers/4via6-subnets)を参照します。
