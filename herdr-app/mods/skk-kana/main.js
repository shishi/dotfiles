import { View, div } from "gpui-kit";
import { exec, nextCommand, appHome, notify } from "herdr";

export default class SkkKana extends View {
  init(_props, cx) {
    cx.spawn(async (cx) => {
      for (;;) {
        const command = await nextCommand();
        if (command === "hiragana") {
          try {
            const { code, stderr } = await exec(
              `${appHome()}/mods/skk-kana/select-input-source`,
              ["net.mtgto.inputmethod.macSKK.hiragana"],
              { timeout: 3000 },
            );
            if (code === 77) {
              notify({
                title: "「かな」キーを送信できません",
                body: "macOS 27.3 では「プライバシーとセキュリティ」→「システムとアプリの保護の上書き」の「＋」から Herdr を追加してください。",
                level: "warning",
              });
            } else if (code !== 0) {
              throw new Error(stderr.trim() || `exit ${code}`);
            }
          } catch (error) {
            notify({ title: "macSKK の切り替えに失敗しました", body: String(error), level: "error" });
          }
        }
        cx.notify();
      }
    });
  }

  render() {
    return div().size_full();
  }
}
