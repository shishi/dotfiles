---
name: windows-gpu-diagnostics
description: Windows の GPU 負荷・VRAM 使用量・高クロック・電力・P-state の原因を調べるときに使います。GPU 設定変更やドライバー導入そのものの手順ではありません。
---

# Windows で GPU の負荷と電力の原因を調べる

## 同じ時間帯の負荷と VRAM を読む

```powershell
$gpuLoad = (Get-Counter '\GPU Engine(*)\Utilization Percentage' -SampleInterval 1 -MaxSamples 10).CounterSamples
$gpuMemory = (Get-Counter '\GPU Process Memory(*)\Local Usage' -MaxSamples 1).CounterSamples
$gpuLoad | Select-Object Timestamp, InstanceName, CookedValue, Status
$gpuMemory | Select-Object Timestamp, InstanceName, CookedValue, Status
```

英語名が見つからなければ `Get-Counter -ListSet *` を使います。

`3d`・`copy`・`videodecode`・`videoencode`・`compute_*` など実在する各 engine の使用率を確認します。率を単純に足しても GPU 全体の使用率にはなりません。プロセスごとの VRAM には共有領域や計測範囲の差があるため、同時刻・同一アダプターでも合計と GPU 全体は一致しないことがあります。[Windows の GPU 計測](https://devblogs.microsoft.com/directx/gpus-in-the-task-manager/)

## NVIDIA の場合

NVIDIA GPU と `nvidia-smi` があれば次を実行します。

```powershell
nvidia-smi --query-gpu=index,name,driver_version,memory.used,power.draw,pstate,clocks.sm,clocks.max.sm,clocks.mem,clocks.max.mem,utilization.gpu --format=csv
```

WDDM はプロセス別メモリを返せないことがあります。`--query-compute-apps` の一覧だけで graphics と compute を分けず、実ドライバーの process type と engine を照合します。[nvidia-smi の仕様](https://docs.nvidia.com/deploy/nvidia-smi/)

## 候補プロセスを確認する

`Get-CimInstance Win32_Process` の `ProcessId`、`ParentProcessId`、`CreationDate` を照合します。[Win32_Process の仕様](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-process)

必要なら候補の `Modules` で `nvcuda*.dll` の読み込みを確認します。読み込みだけでは compute 負荷を証明できません。昇格・保護・終了済みなどの理由で取得できなければ、該当するプロセスと理由を記録します。`ExecutablePath` が空でも保護プロセスと断定せず、`tasklist /v` などで名前と PID を補います。

HAGS が原因候補なら現在値と UI を読みます。昇格や設定変更の前に依頼範囲を確認します。
