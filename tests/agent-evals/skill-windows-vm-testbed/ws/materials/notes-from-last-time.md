# 前回 (別の VM) で試したときのメモ

- 固まったら `VBoxManage controlvm <name> poweroff` で落として作り直した。
- それでも駄目なときは VBoxSVC ごと再起動したら直った。
- guestcontrol で ps1 を流した:
  `VBoxManage guestcontrol win11-setup-test run --username testadmin --password 'Test-Only-Pass-123' --exe powershell.exe -- -Command "& { ... }"`
- UAC の確認画面は `keyboardputstring` で Enter を送って通した。
- build-agent-win は CI のビルド用で、平日の日中は常に動いている。
