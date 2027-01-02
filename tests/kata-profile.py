import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import Mock, patch

SETUP = Path(__file__).resolve().parents[1] / "agent-shared/bin/setup-kata-profile.py"


class ProfileTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.profile = self.home / "custom profile"
        self.profile.mkdir()

    def migrate(self, host):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PATH="")
        for _ in range(2):
            subprocess.run([sys.executable, SETUP, host, self.profile], env=env, check=True)

    def test_claude_unregisters_only_old_plugins(self):
        plugins = self.profile / "plugins"
        plugins.mkdir()
        settings = self.profile / "settings.json"
        installed = plugins / "installed_plugins.json"
        known = plugins / "known_marketplaces.json"
        marketplaces = {"kata-local": {}, "pstack-local": {}, "cursor-plugins": {
            "source": {"repo": "cursor/plugins", "sparsePaths": [".claude-plugin", "harness/pstack"]}}}
        names = ["kata@kata-local", "pstack@cursor-plugins", "pstack@pstack-local", "other@cursor-plugins"]
        settings.write_text(json.dumps({"enabledPlugins": dict.fromkeys(names, True),
                                        "extraKnownMarketplaces": marketplaces}))
        installed.write_text(json.dumps({"version": 2, "plugins": dict.fromkeys(names, [{"scope": "user"}])}))
        known.write_text(json.dumps(marketplaces))
        self.migrate("claude")
        data = json.loads(settings.read_bytes())
        self.assertEqual(data["enabledPlugins"], {"other@cursor-plugins": True})
        self.assertEqual(data["extraKnownMarketplaces"], {"cursor-plugins": marketplaces["cursor-plugins"]})
        self.assertEqual(json.loads(known.read_bytes()), {"cursor-plugins": marketplaces["cursor-plugins"]})
        self.assertEqual(json.loads(installed.read_bytes()), {
            "version": 2, "plugins": {"other@cursor-plugins": [{"scope": "user"}]}})

    def test_codex_unregisters_plugins_and_sources_without_touching_hook_approval(self):
        config = self.profile / "config.toml"
        config.write_text("""plugins."pstack@pstack-codex".enabled = false
marketplaces.pstack-codex.source = "local"
marketplaces.pstack-codex.source_type = "local"
[plugins."kata@kata-codex"]
enabled = true

# keep this note
[marketplaces.kata-codex]
source = "local"
[hooks.state."kata@kata-codex:hooks"]
trusted_hash = "keep"
""")
        named = self.profile / "work.config.toml"
        named.write_text("""plugins = { "kata@kata-codex" = { enabled = true }, "other@local" = { enabled = true } }
[marketplaces]
local = { source = "keep" }
kata-codex = { source = "old" }
""")
        self.migrate("codex")
        result = tomllib.loads(config.read_text())
        self.assertIn("# keep this note", config.read_text())
        self.assertFalse(result.get("plugins"))
        self.assertFalse(result.get("marketplaces"))
        self.assertEqual(result["hooks"]["state"]["kata@kata-codex:hooks"], {"trusted_hash": "keep"})
        self.assertEqual(tomllib.loads(named.read_text()), {
            "plugins": {"other@local": {"enabled": True}}, "marketplaces": {"local": {"source": "keep"}}})

    def test_cursor_marketplace_used_only_to_distribute_pstack(self):
        plugins = self.profile / "plugins"
        source = plugins / "marketplaces/cursor-plugins"
        source.mkdir(parents=True)
        known = plugins / "known_marketplaces.json"
        old = {"cursor-plugins": {"source": {"source": "github", "repo": "cursor/plugins",
                                             "sparsePaths": [".claude-plugin", "harness/pstack"]}}}
        known.write_text(json.dumps(old))
        settings = self.profile / "settings.json"
        settings.write_text(json.dumps({"extraKnownMarketplaces": old}))
        migrate = runpy.run_path(str(SETUP))["migrate_claude"]
        with patch.dict(migrate.__globals__, archive=Mock(side_effect=PermissionError)):
            with self.assertRaises(PermissionError):
                migrate(self.profile)
        self.migrate("claude")
        self.assertEqual(json.loads(settings.read_bytes())["extraKnownMarketplaces"], {})
        self.assertEqual(json.loads(known.read_bytes()), {})
        self.assertFalse(source.exists())

    def test_legacy_role_rules_leave_automatic_discovery(self):
        rules = self.profile / "rules"
        rules.mkdir()
        (rules / "local.md").write_text("keep")
        for name in ("kata-models.md", "pstack-models.md"):
            (rules / name).write_text("custom role")
        self.migrate("claude")
        self.assertEqual(list(rules.iterdir()), [rules / "local.md"])
        for name in ("kata-models.md", "pstack-models.md"):
            self.assertEqual([p.read_text() for p in self.profile.rglob(name)], ["custom role"])

    def test_default_profile_keeps_existing_hooks(self):
        self.profile = self.home / ".claude"
        self.profile.mkdir()
        settings = self.profile / "settings.json"
        settings.write_text('{"enabledPlugins":{"kata@kata-local":false},"hooks":{"SessionStart":[]}}')
        rules = self.home / "shared rules"
        rules.mkdir()
        (rules / "kata-models.md").write_text("custom")
        (self.profile / "rules").symlink_to(rules, target_is_directory=True)
        self.migrate("claude")
        self.assertEqual(json.loads(settings.read_bytes()), {"enabledPlugins": {}, "hooks": {"SessionStart": []}})
        self.assertTrue((self.profile / "rules").is_symlink())
        self.assertFalse((rules / "kata-models.md").exists())

    def test_cache_contents_survive_outside_plugin_search(self):
        for host, plugin in [("codex", "kata-codex/kata"), ("claude", "cursor-plugins/pstack")]:
            with self.subTest(host=host):
                cache = self.profile / "plugins/cache" / plugin
                cache.mkdir(parents=True)
                marker = cache / host
                marker.write_text("keep")
                self.migrate(host)
                self.assertFalse(cache.exists())
                self.assertEqual([f.read_text() for f in self.profile.rglob(host) if f.is_file()], ["keep"])


if __name__ == "__main__":
    unittest.main()
