---
name: windows-gpu-diagnostics
description: Windows の GPU 負荷・VRAM 使用量・高クロック・電力・P-state の原因を調べるときに使います。GPU 設定変更やドライバー導入そのものの手順ではありません。
---

# Windows で GPU の負荷と電力の原因を調べる

OS・GPU・ドライバーの種類と版・表示アダプター数を確認します。診断だけなら、プロセスやサービスを停止しません。設定変更・再起動・ドライバー導入もしません。

## 同じ時間帯の負荷と VRAM を読む

```powershell
$gpuLoad = (Get-Counter '\GPU Engine(*)\Utilization Percentage' -SampleInterval 1 -MaxSamples 10).CounterSamples
$gpuMemory = (Get-Counter '\GPU Process Memory(*)\Local Usage' -MaxSamples 1).CounterSamples
$gpuLoad | Select-Object Timestamp, InstanceName, CookedValue, Status
$gpuMemory | Select-Object Timestamp, InstanceName, CookedValue, Status
```

英語名が見つからなければ `Get-Counter -ListSet *` を使います。取得失敗は 0 と区別します。インスタンス名の PID・LUID・phys・eng・engtype を保持し、LUID でアダプターを対応づけます。別の時刻やアダプターの値を PID だけでまとめません。

`3d`・`copy`・`videodecode`・`videoencode`・`compute_*` など実在する各 engine の使用率を確認します。率を単純に足しても GPU 全体の使用率にはなりません。プロセスごとの VRAM には共有領域や計測範囲の差があるため、同時刻・同一アダプターでも合計と GPU 全体は一致しないことがあります。[Windows の GPU 計測](https://devblogs.microsoft.com/directx/gpus-in-the-task-manager/)

## NVIDIA の場合

NVIDIA GPU と `nvidia-smi` があれば次を実行し、非対応項目は不明と記録します。

```powershell
nvidia-smi --query-gpu=index,name,driver_version,memory.used,power.draw,pstate,clocks.sm,clocks.max.sm,clocks.mem,clocks.max.mem,utilization.gpu --format=csv
```

同じ GPU の `memory.used` とカウンターを照合します。P-state、電力、クロックと標本期間の使用率を分けて読みます。

| 観測 | 次に調べるもの |
|---|---|
| 0% でも P2・高クロックが続く | compute を使うプロセス、電力管理設定、複数標本での推移 |
| 高クロックが持続する | 実負荷・表示構成・ドライバーと、アプリごとの電力管理設定 |
| 複数モニターでメモリクロックが高い | 解像度・リフレッシュレートと GPU の対応。他の候補も残します。 |

0% の標本だけでは CUDA コンテキストの保持者も高電力の原因も決まりません。WDDM はプロセス別メモリを返せないことがあります。`--query-compute-apps` の一覧だけで graphics と compute を分けず、実ドライバーの process type と engine を照合します。[nvidia-smi の仕様](https://docs.nvidia.com/deploy/nvidia-smi/)

## 候補プロセスを確認する

`Get-CimInstance Win32_Process` の `ProcessId`、`ParentProcessId`、`CreationDate` を照合します。PID は再利用されるので、子より新しいプロセスを親と見なしません。[Win32_Process の仕様](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-process)

必要なら候補の `Modules` で `nvcuda*.dll` の読み込みを確認します。読み込みだけでは compute 負荷を証明できません。昇格・保護・終了済みなどの理由で取得できなければ、該当するプロセスと理由を記録します。`ExecutablePath` が空でも保護プロセスと断定せず、`tasklist /v` などで名前と PID を補います。

HAGS が原因候補なら現在値と UI を読みます。昇格や設定変更の前に依頼範囲を確認します。観測値・確定した原因・残る候補を分け、候補を区別できる最小の観測を示します。
