"""Offline integration tests. Install the public model with memory-cases.py setup first."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-cases.py"


class CaseSearchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.repo = self.work / "memory"
        self.guide = self.work / "guidance"
        for repo in (self.repo, self.guide):
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        (self.guide / "AGENTS.md").write_text("Read the original report.")
        self.commit(self.guide)
        (self.repo / "projects").mkdir()
        (self.repo / "MEMORY.md").write_text("# Index\n")
        (self.repo / "projects/k.md").write_text("<!-- decision: sample -->\n故障時の備えを定期的に点検する。\n\n"
                                                  "大切な写真を失った。予備の複製から元に戻せた。")
        (self.repo / "z.md").write_text("満開の桜が川沿いに続き、花見客が昼食を楽しんだ。")
        (self.repo / "a.md").write_text("中古の自転車を買い、坂道に備えてブレーキを交換した。")
        self.commit(self.repo)

    def commit(self, repo):
        subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"], check=True)

    def call(self, *args, ok=True, data=None):
        env = dict(os.environ, XDG_CACHE_HOME=str(self.work / "cache"), TMPDIR=str(self.work))
        if data:
            env["XDG_DATA_HOME"] = str(data)
        result = subprocess.run([CLI, "--repo", self.repo, "--guidance-repo", self.guide, *args],
                                env=env, capture_output=True, text=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_semantic_search_audit_and_checkpoint(self):
        query = "Recovering family images from a backup after accidental deletion"
        ranking = self.call("search", query, "--limit", "0")
        self.assertEqual(len(ranking["candidates"]), 3)
        self.assertEqual(ranking["candidates"][0]["path"], "projects/k.md")
        self.assertIn(4, range(ranking["candidates"][0]["lines"][0], ranking["candidates"][0]["lines"][1] + 1))
        report = self.call("audit")
        self.assertEqual(report["examined_cases"], 3)
        self.assertEqual(report["candidates"], {})
        self.call("ack", report["fingerprint"])
        self.assertEqual(self.call("audit", data=self.work / "absent")["status"], "unchanged")
        self.assertIn("setup", self.call("search", query, ok=False, data=self.work / "absent"))
        self.assertEqual(set(self.call("audit", "--full")["candidates"]), set(report["candidates"]))
        (self.repo / "a.md").write_text("事故で消した画像をバックアップから復元した。")
        (self.repo / "new.md").write_text("保存していた画像の控えで失われたデータを取り戻せた。")
        self.commit(self.repo)
        self.assertIn("stale", self.call("ack", report["fingerprint"], ok=False))
        update = self.call("audit")
        self.assertEqual(update["changed"], ["a.md", "new.md"])
        self.assertEqual(update["examined_cases"], 2)
        self.assertTrue(update["candidates"])
        self.call("ack", update["fingerprint"])
        (self.repo / "new.md").unlink()
        self.commit(self.repo)
        deletion = self.call("audit")
        self.assertEqual(deletion["removed"], ["new.md"])
        self.assertNotIn("new.md", deletion["candidates"])
        self.call("ack", deletion["fingerprint"])
        (self.guide / "AGENTS.md").write_text("Trace provenance when restoring files.")
        self.commit(self.guide)
        rerun = self.call("audit")
        self.assertEqual(rerun["guidance_changed"], ["AGENTS.md"])
        self.assertEqual(rerun["examined_cases"], 3)

    def test_distinct_cases_inside_one_document_and_decision_only_exclusion(self):
        (self.repo / "CORE.md").write_text("# Values\n\n## Values in practice\n"
                                          "<!-- decision: policy -->\n- Restore the backup regularly.")
        (self.repo / "projects/k.md").write_text("# Operations\n\n## Photos\n大切な写真を誤って消した。"
                                                  "予備の複製から元に戻せた。\n\n"
                                                  "## Recovery\nDeleted pictures were recovered from the backup.\n")
        (self.repo / "a.md").write_text("<!-- decision: bicycle -->\n- 点検は毎週実施する。\n")
        self.commit(self.repo)
        result = self.call("search", "家族の画像を取り戻した", "--limit", "0")
        paths = [r["path"] for r in result["candidates"]]
        self.assertEqual(paths.count("projects/k.md"), 2)
        self.assertNotIn("a.md", paths)
        self.assertNotIn("CORE.md", paths)
        audit = self.call("audit", "--full", "--min-score", "-1", "--limit", "0")
        same = [row for row in audit["candidates"]["projects/k.md"] if row["path"] == "projects/k.md"]
        self.assertEqual(len(same), 1)
        for row in same:
            left, right = sorted((row["source_lines"], row["case_lines"]))
            self.assertLess(left[1], right[0])

    def test_core_historical_observation_before_decision_sections_is_searchable(self):
        (self.repo / "CORE.md").write_text("# History\nWe recovered the lost photos from last week's archive.\n"
                                          "## Policy\n<!-- decision: storage -->\nKeep two backups.")
        self.commit(self.repo)
        result = self.call("search", "Retrieve missing pictures", "--limit", "0")
        locations = [row["case_lines"] for row in result["candidates"] if row["path"] == "CORE.md"]
        self.assertEqual(locations, [[1, 2]])

    def test_default_audit_keeps_japanese_paraphrases_and_opposing_decisions(self):
        examples = [
            ("誤って消した家族の写真は、以前に取ったバックアップから復元できた。","削除した画像を、別に保管していた複製から取り戻した。","写真の保管容量が足りず、重複した画像を削除した。"),
            ("認証の期限が切れてリクエストを拒否された。再ログインしたら通った。","セッションが失効してアクセスできなかったが、サインインし直すと画面が開いた。","認証後はアクセスできたが、画面の画像が読み込まれなかった。"),
            ("混雑して席がすぐ埋まるので、前日に予約した。","当日は満席になる店のテーブルを、前もって確保した。","予約を取り消したので、店の席が一つ空いた。"),
            ("雨で運動場が使えず、体育館で練習した。","屋外のグラウンドがぬかるんだため、屋内施設に場所を移して体を動かした。","体育館の屋根を修理し、雨漏りを止めた。"),
            ("ネットワークの接続を有線に切り替えたら、会議で音が途切れなくなった。","ビデオ通話の音切れは、無線をやめてケーブルを挿すと収まった。","音が録れなかったので、会議室のマイクを交換した。"),
            ("ファイルの更新通知を見る前に手動で送ったため、同じ連絡が二度届いた。","自動配信を待たず自分でも送信した結果、相手に重複して届いた。","更新通知の内容を読んでから、問い合わせに一度だけ返信した。"),
            ("混雑しているため、窓口の営業時間を一時間長くした。",
             "混雑しているため、窓口の営業時間を一時間短くした。", "雪が解けてスキー場は閉鎖した。"),
        ]
        for index, group in enumerate(examples):
            for kind, body in zip("abc", group):
                (self.repo / f"{index}-{kind}.md").write_text(body)
        self.commit(self.repo)
        result = self.call("audit")
        nominated = {frozenset([path, row["path"]]) for path, rows in result["candidates"].items() for row in rows}
        for index in range(len(examples)):
            self.assertIn({f"{index}-a.md", f"{index}-b.md"}, nominated)
        self.assertNotIn({"6-a.md", "6-c.md"}, nominated)

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0, "requires POSIX file permissions")
    def test_existing_read_only_cache_uses_private_temporary_storage(self):
        self.call("audit")
        folder = self.work / "cache/agent-memory-cases"
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        result = self.call("audit")
        self.assertEqual(result["cache"], "temporary")
        self.call("ack", result["fingerprint"])
        self.assertEqual(self.call("audit", data=self.work / "absent")["status"], "unchanged")

    def test_blocks_suspected_secret_without_echo(self):
        fake = "ghp_" + "x" * 28
        (self.repo / "a.md").write_text(fake)
        self.commit(self.repo)
        error = self.call("audit", ok=False)
        self.assertIn("screening", error)
        self.assertNotIn(fake, error)


if __name__ == "__main__":
    unittest.main()
