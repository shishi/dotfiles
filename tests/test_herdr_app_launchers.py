import json
from pathlib import Path
import unittest


APP = Path(__file__).resolve().parents[1] / "herdr-app"


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key}")
        result[key] = value
    return result


class HerdrAppLaunchersTest(unittest.TestCase):
    def test_antigravity_key_opens_the_configured_shell(self):
        manifests = {path.relative_to(APP).as_posix(): json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
            for path in APP.rglob("*.json")}
        for platform in ("linux", "macos", "windows"):
            with self.subTest(platform=platform):
                action = manifests[f"keys.{platform}.json"]["global"]["ctrl-; a a"]
                if platform == "windows":
                    self.assertEqual(action, "mod.open:launch-agy")
                    props = manifests["mods/launch-agy/mod.json"]["overlay"]["props"]
                    self.assertEqual(props["name"], "Antigravity")
                    self.assertEqual(props["fish"], ["fish", "-lic", "agy"])
                    self.assertEqual(props["pwsh"], ["pwsh", "-NoExit", "-Command", "agy"])
                else:
                    self.assertEqual(action, {"command": "tab.new", "args": {
                        "name": "Antigravity", "argv": ["fish", "-lic", "agy"]}})


if __name__ == "__main__":
    unittest.main()
