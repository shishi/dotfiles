import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LINT = Path(__file__).resolve().parent / "skill-lint.py"


class SkillLintTest(unittest.TestCase):
    def run_lint(self, files):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for rel, text in files.items():
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, LINT, root], capture_output=True, encoding="utf-8")

    def skill(self, name, body="", description="Use when testing."):
        return f"---\nname: {name}\ndescription: {description}\n---\n# Title\n\n## 由来と編集先\n\n{body}\n"

    def test_valid_links_and_headings_pass(self):
        result = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", "[b](../beta/SKILL.md#由来と編集先) [self](#title) [web](https://example.org)"),
            "agent-shared/skills/beta/SKILL.md": self.skill("beta"),
        })
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_missing_file_and_heading_are_reported(self):
        result = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", "[gone](references/gone.md) [bad](../beta/SKILL.md#無い見出し)"),
            "agent-shared/skills/beta/SKILL.md": self.skill("beta"),
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("references/gone.md does not exist", result.stdout)
        self.assertIn("#無い見出し is not in ../beta/SKILL.md", result.stdout)

    def test_links_in_code_are_ignored(self):
        result = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", "`[x](missing.md)`\n\n```md\n[y](missing.md)\n```"),
        })
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_frontmatter_name_and_description_are_checked(self):
        result = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("other"),
            "agent-shared/skills/beta/SKILL.md": self.skill("beta", description="x" * 1025),
            "agent-shared/skills/gamma/SKILL.md": "# no frontmatter\n",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("name 'other' differs from the directory 'alpha'", result.stdout)
        self.assertIn("description is 1025 characters", result.stdout)
        self.assertIn("gamma/SKILL.md: frontmatter is missing", result.stdout)

    def test_yaml_comments_and_quotes_are_read_as_yaml(self):
        result = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": "---\nname: alpha # comment\ndescription: Use when testing.\n---\n",
            "agent-shared/skills/beta/SKILL.md": "---\nname: beta\ndescription: # TODO\n---\n",
            "agent-shared/skills/gamma/SKILL.md": "---\nname: gamma\ndescription: \"broken\n---\n",
        })
        self.assertNotIn("alpha/SKILL.md", result.stdout)
        self.assertIn("beta/SKILL.md: description is missing", result.stdout)
        self.assertIn("gamma/SKILL.md: frontmatter description: the quoted value is not closed", result.stdout)

    def test_plain_values_with_colon_space_are_rejected(self):
        # 引用符の無い値に「: 」があると YAML として読めない (description を取得できない)
        result = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", description="次の場面で使います: 作業のとき。"),
            "agent-shared/skills/beta/SKILL.md": self.skill("beta", description='"次の場面で使います: 作業のとき。"'),
            "agent-shared/skills/gamma/SKILL.md": self.skill("gamma", description="時刻 12:30 と URL https://example.org を含む。"),
            "agent-shared/skills/delta/SKILL.md": self.skill("delta", description="次の場面で使います:"),
            "agent-shared/skills/epsilon/SKILL.md": self.skill("epsilon", description="全角空白の前のコロン:　は区切りではない。"),
        })
        self.assertIn("alpha/SKILL.md: frontmatter description: quote the value", result.stdout)
        self.assertIn("delta/SKILL.md: frontmatter description: quote the value", result.stdout)
        self.assertNotIn("epsilon/SKILL.md", result.stdout)
        self.assertNotIn("beta/SKILL.md", result.stdout)
        self.assertNotIn("gamma/SKILL.md", result.stdout)

    def test_titles_long_fences_absolute_and_encoded_links(self):
        body = ('[t](gone.md "説明")\n\n````md\n```\n[x](inside.md)\n```\n````\n\n'
                '[root](/README.md) [enc](#%E7%94%B1%E6%9D%A5%E3%81%A8%E7%B7%A8%E9%9B%86%E5%85%88)')
        result = self.run_lint({
            "README.md": "# readme\n",
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", body),
        })
        self.assertIn("gone.md does not exist", result.stdout)
        self.assertNotIn("inside.md", result.stdout)
        self.assertIn("link /README.md starts with /", result.stdout)
        self.assertNotIn("%E7", result.stdout)
        self.assertNotIn("由来と編集先", result.stdout)


    def test_name_rules_references_backslashes_and_agents(self):
        result = self.run_lint({
            "agent-shared/skills/claude-helper/SKILL.md": self.skill("claude-helper"),
            "agent-shared/skills/Bad_Name/SKILL.md": self.skill("Bad_Name"),
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", "[a](references\\a.md)"),
            "agent-shared/skills/alpha/references/orphan.md": "# 孤立\n",
            "claude/agents/reviewer.md": "---\nname: other\ndescription: x\nmodel: gpt\n---\n",
        })
        self.assertIn("must not contain claude or anthropic", result.stdout)
        self.assertIn("must be up to 64 lowercase letters", result.stdout)
        self.assertIn("uses backslashes", result.stdout)
        self.assertIn("references/orphan.md is not linked from SKILL.md", result.stdout)
        self.assertIn("reviewer.md: name 'other' differs from the file name", result.stdout)
        self.assertIn("model 'gpt' is not an alias", result.stdout)
        ok = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", "[a](references/a.md) [b](references/sub/b.md)"),
            "agent-shared/skills/alpha/references/a.md": "# a\n",
            "agent-shared/skills/alpha/references/sub/b.md": "# b\n",
            "claude/agents/reviewer.md": "---\nname: reviewer\ndescription: x\nmodel: claude-opus-5-5\n---\n",
        })
        self.assertEqual(ok.returncode, 0, ok.stdout)
        # インラインコードに書いたパスはリンクと数えない。下の階層の references も見る。空の説明は止める。
        bad = self.run_lint({
            "agent-shared/skills/alpha/SKILL.md": self.skill("alpha", "`references/a.md`"),
            "agent-shared/skills/alpha/references/a.md": "# a\n",
            "agent-shared/skills/alpha/references/sub/b.md": "# b\n",
            "claude/agents/reviewer.md": "---\nname: reviewer\ndescription: |\nmodel: opus\n---\n",
        })
        self.assertIn("references/a.md is not linked from SKILL.md", bad.stdout)
        self.assertIn("references/sub/b.md is not linked from SKILL.md", bad.stdout)
        self.assertIn("reviewer.md: description is missing", bad.stdout)

if __name__ == "__main__":
    unittest.main()
