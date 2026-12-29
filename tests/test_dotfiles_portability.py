import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
# Windows では、コマンド名だけを渡すと PATH より先に System32 が探され、WSL の bash が選ばれる。
# WSL の bash は Windows のパスを読めないので、PATH の順で見つかる bash (Git Bash) を使う。
# PATH でも System32 が Git Bash より前にあると、ここでも WSL の bash になる
BASH = shutil.which('bash') or 'bash'


class PortabilityTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
        self.env['HOME'] = str(self.root / 'home')
        Path(self.env['HOME']).mkdir()
        # 実行中のエージェントの印は外し、エージェントの commit を試すテストだけで付ける
        for name in ['CLAUDECODE', 'CODEX_THREAD_ID', 'ANTIGRAVITY_AGENT', 'ANTIGRAVITY_CONVERSATION_ID']:
            self.env.pop(name, None)
        self.git('init', '-q', '-b', 'master')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'commit.gpgSign', 'false')
        for path in ['agent-shared/bin/check-dotfiles-portability.py',
                     'agent-shared/bin/skill-sources.py',
                     'agent-shared/bin/install-dotfiles-hooks.sh',
                     'agent-shared/git-hooks/dispatch',
                     'agent-shared/git-hooks/refresh-skill-sources',
                     'agent-shared/git-hooks/pre-commit',
                     'agent-shared/bin/apply-action-policy',
                     'agent-shared/policy/action-policy.json',
                     'codex/config.toml',
                     'tests/skill-lint.py',
                     'tests/reviewer-agents-sync.sh']:
            if (ROOT / path).exists():
                target = self.root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / path, target)
        if not shutil.which('gitleaks'):
            # gitleaks の無い環境でも、ほかの検査を確かめられるよう、何も検出しない偽物を置く
            self.write('fake-bin/gitleaks', '#!/usr/bin/env bash\nexit 0\n')
            (self.root / 'fake-bin/gitleaks').chmod(0o755)
            self.env['PATH'] = str(self.root / 'fake-bin') + os.pathsep + self.env['PATH']
        self.write('initial.txt', 'initial\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'initial')

    def git(self, *args, input=None, check=True):
        return subprocess.run(['git', *args], cwd=self.root, env=self.env, input=input,
                              capture_output=True, text=True, check=check)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, newline='')

    def install(self):
        script = self.root / 'agent-shared/bin/install-dotfiles-hooks.sh'
        if script.exists():
            subprocess.run([BASH, str(script)], cwd=self.root, env=self.env,
                           capture_output=True, text=True, check=True)

    def commit(self):
        return self.git('commit', '-qm', 'change', check=False)

    def stage_link(self, path, target):
        oid = self.git('hash-object', '-w', '--stdin', input=target).stdout.strip()
        self.git('update-index', '--add', '--cacheinfo', '120000', oid, path)

    def stage_hook(self, command, path='codex/hooks.json', key='command'):
        self.write(path, json.dumps({'hooks': {'SessionStart': [
            {'hooks': [{'type': 'command', key: command}]},
        ]}}))
        self.git('add', path)

    def test_setup_check_runs_the_staged_version(self):
        self.install()
        self.write('setup.sh', 'exit 1\n')
        self.write('tests/setup-emacs-clone.sh', 'exit 0\n')
        self.write('tests/setup-home-links.sh', 'bash "$(dirname "$0")/../setup.sh"\n')
        self.write('tests/install-memory-collector.sh', 'exit 0\n')
        self.git('add', 'setup.sh', 'tests')
        self.write('setup.sh', 'exit 0\n')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('setup-home-links', result.stderr)
        self.git('add', 'setup.sh')
        self.assertEqual(self.commit().returncode, 0)

    def test_absolute_link_is_rejected_before_head_changes(self):
        self.install()
        before = self.git('rev-parse', 'HEAD').stdout
        self.stage_link('agent-shared/skills/review/SKILL.md', '/nix/store/example/share/SKILL.md')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('agent-shared/skills/review/SKILL.md', result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout, before)

    def test_staged_absolute_hook_cannot_be_hidden_by_a_worktree_fix(self):
        self.install()
        self.stage_hook("bash '/workspace/private/agent.sh' session")
        self.write('codex/hooks.json', '{}\n')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('codex/hooks.json', result.stderr)

    def test_windows_absolute_hook_is_rejected(self):
        self.install()
        self.stage_hook(r'& "D:\profiles\example\agent.ps1"',
                        path='claude/settings.json', key='commandWindows')
        self.assertNotEqual(self.commit().returncode, 0)

    def test_antigravity_flat_and_grouped_commands_are_checked(self):
        self.install()
        path = 'antigravity/hooks.json'
        portable = 'bash ~/.agent-shared/hooks/example.sh'
        config = {
            'startup': {'enabled': False, 'SessionStart': [{'type': 'command', 'command': portable}]},
            'tools': {
                'PreToolUse': [{'matcher': '*', 'hooks': [{'type': 'command', 'command': portable}]}],
                'PostToolUse': [{'matcher': 'run_command', 'hooks': [{'type': 'command', 'command': portable}]}],
                'PostInvocation': [{'type': 'command', 'command': portable}],
            },
        }
        for handler in [config['startup']['SessionStart'][0], config['tools']['PostInvocation'][0],
                        config['tools']['PreToolUse'][0]['hooks'][0],
                        config['tools']['PostToolUse'][0]['hooks'][0]]:
            handler['command'] = 'bash /example/private/hook.sh'
            self.write(path, json.dumps(config))
            self.git('add', path)
            result = self.commit()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(path, result.stderr)
            handler['command'] = portable
        self.write(path, json.dumps(config))
        self.git('add', path)
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_absolute_marketplace_path_is_rejected(self):
        self.install()
        self.write('claude/settings.json', json.dumps({'extraKnownMarketplaces': {
            'kata-local': {'source': {'source': 'directory',
                                      'path': '/home/example/dev/dotfiles/agent-shared/kata/dist/claude'}}}}))
        self.git('add', 'claude/settings.json')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('claude/settings.json', result.stderr)
        self.assertIn('kata-local', result.stderr)

    def test_relative_marketplace_path_is_accepted(self):
        self.install()
        self.write('claude/settings.json', json.dumps({'extraKnownMarketplaces': {
            'kata-local': {'source': {'source': 'directory',
                                      'path': '../agent-shared/kata/dist/claude'}}}}))
        self.git('add', 'claude/settings.json')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_absolute_hook_argument_with_equals_is_rejected(self):
        self.install()
        self.stage_hook("bash '/workspace/a=b/agent.sh' session")
        self.assertNotEqual(self.commit().returncode, 0)

    def test_portable_hook_allows_retry_after_rejection(self):
        self.install()
        self.stage_hook("bash '/workspace/private/agent.sh' session")
        self.assertNotEqual(self.commit().returncode, 0)
        self.stage_hook('bash ~/.codex/agent.sh session > /dev/null')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unusable_python3_falls_back_to_working_python(self):
        self.install()
        self.write('bin/python3', '#!/usr/bin/env bash\nexit 1\n')
        self.write('bin/python', '#!/usr/bin/env bash\nexec ' + shlex.quote(sys.executable) + ' "$@"\n')
        for name in ['python3', 'python']:
            (self.root / 'bin' / name).chmod(0o755)
        self.env['PATH'] = str(self.root / 'bin') + os.pathsep + self.env['PATH']
        self.stage_hook('bash ~/.codex/agent.sh session')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_relative_link_to_staged_file_is_portable(self):
        self.install()
        self.write('skills/source.md', 'source\n')
        self.git('add', 'skills/source.md')
        self.stage_link('skills/entry.md', 'source.md')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_relative_link_to_an_untracked_file_is_rejected(self):
        self.install()
        self.write('skills/source.md', 'source\n')
        self.stage_link('skills/entry.md', 'source.md')
        self.assertNotEqual(self.commit().returncode, 0)

    def test_custom_hook_survives_repeated_installation(self):
        self.git('config', 'core.hooksPath', 'custom-hooks')
        self.write('custom-hooks/pre-commit', '#!/usr/bin/env bash\necho ran >> custom-hook-calls\n')
        (self.root / 'custom-hooks/pre-commit').chmod(0o755)
        self.install()
        self.install()
        self.stage_hook('bash ~/.codex/agent.sh session')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'custom-hook-calls').read_text(), 'ran\n')

    def test_global_hook_keeps_its_files_and_dispatches_to_each_repository(self):
        hooks = self.root / 'global hooks'
        self.write('global hooks/pre-commit', '#!/usr/bin/env bash\n'
                   'printf "%s\\n" global >> hook-calls\n'
                   'hook="$(git rev-parse --git-common-dir)/hooks/pre-commit"\n'
                   'if [ -x "$hook" ]; then exec "$hook" "$@"; fi\n')
        hook = hooks / 'pre-commit'
        hook.chmod(0o755)
        original = hook.read_bytes()
        self.write('.git/hooks/pre-commit', '#!/usr/bin/env bash\necho local >> local-calls\n')
        (self.root / '.git/hooks/pre-commit').chmod(0o755)
        self.env['GIT_CONFIG_GLOBAL'] = str(self.root / 'global.gitconfig')
        self.git('config', '--global', 'core.hooksPath', hooks.as_posix())

        self.install()
        self.install()
        self.assertEqual([path.name for path in hooks.iterdir()], ['pre-commit'])
        self.assertEqual(hook.read_bytes(), original)
        self.assertEqual(self.git('config', '--global', '--get', 'core.hooksPath').stdout.strip(), hooks.as_posix())

        self.stage_link('skills/entry.md', '/example/skills/source.md')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('skills/entry.md', result.stderr)
        self.git('rm', '--cached', '-q', 'skills/entry.md')
        self.git('commit', '--allow-empty', '-qm', 'valid')
        self.assertEqual((self.root / 'hook-calls').read_text(), 'global\n')
        self.assertEqual((self.root / 'local-calls').read_text(), 'local\n')

        self.git('init', '-q', 'other')
        self.git('-C', 'other', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                 '-c', 'commit.gpgSign=false', 'commit', '--allow-empty', '-qm', 'initial')
        self.assertEqual((self.root / 'other/hook-calls').read_text(), 'global\n')

    def test_global_hook_without_dispatch_keeps_both_checks(self):
        self.env['GIT_CONFIG_GLOBAL'] = str(self.root / 'global.gitconfig')
        hooks = self.root / 'global hooks'
        self.write('global hooks/pre-commit', '#!/usr/bin/env bash\necho checked >> calls\n')
        (hooks / 'pre-commit').chmod(0o755)
        self.git('config', '--global', 'core.hooksPath', hooks.as_posix())
        self.install()
        self.install()
        self.git('commit', '--allow-empty', '-qm', 'valid')
        self.assertEqual((self.root / 'calls').read_text(), 'checked\n')
        self.stage_link('skills/entry.md', '/example/skills/source.md')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('skills/entry.md', result.stderr)

    def test_worktree_hook_include_uses_repository_remote(self):
        self.git('config', 'extensions.worktreeConfig', 'true')
        self.git('remote', 'add', 'origin', 'https://example.org/project')
        self.write('.git/conditional', '[core]\n hooksPath = custom-hooks\n')
        self.git('config', '--worktree', 'includeIf.hasconfig:remote.*.url:https://example.org/**.path',
                 'conditional')
        self.install()
        self.stage_link('skills/entry.md', '/example/skills/source.md')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('skills/entry.md', result.stderr)

    def test_shared_hook_added_after_install_follows_repository_move(self):
        self.env['GIT_CONFIG_GLOBAL'] = str(self.root / 'global.gitconfig')
        hooks = self.root / 'global hooks'
        hooks.mkdir()
        self.git('config', '--global', 'core.hooksPath', hooks.as_posix())
        self.install()
        self.write('global hooks/pre-push', '#!/usr/bin/env bash\necho refused >&2\nexit 1\n')
        (hooks / 'pre-push').chmod(0o755)
        result = self.git('hook', 'run', 'pre-push', check=False)
        self.assertIn('refused', result.stderr)
        self.git('clone', '-q', '.', 'copy')
        self.git('-C', 'copy', 'config', 'user.name', 'Test')
        self.git('-C', 'copy', 'config', 'user.email', 'test@example.invalid')
        self.root = self.root / 'copy'
        self.install()
        self.root = self.root.rename(self.root.parent / 'moved')
        self.stage_link('skills/entry.md', '/example/skills/source.md')
        self.assertIn('skills/entry.md', self.commit().stderr)

    def test_reinstall_migrates_managed_sh_hooks_to_bash(self):
        self.git('config', 'core.hooksPath', 'custom hooks')
        hooks = self.root / 'custom hooks'
        hooks.mkdir()
        previous = hooks / 'pre-commit.previous.abc123'
        previous.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> calls\n', newline='')
        previous.chmod(0o755)
        dispatcher = hooks / 'pre-commit'
        dispatcher.write_text('#!/bin/sh\n# managed by dotfiles: portability dispatcher\nset -eu\n'
                              'hook_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)\n'
                              '"$hook_dir/pre-commit.dotfiles" "$@"\n'
                              'if [ -x "$hook_dir/pre-commit.previous.abc123" ]; then exec "$hook_dir/pre-commit.previous.abc123" "$@"; fi\n',
                              newline='')
        dispatcher.chmod(0o755)
        for name in ['post-checkout', 'post-merge']:
            self.write('custom hooks/' + name, '#!/bin/sh\n# managed by dotfiles: skill sources\nexit 0\n')
            (hooks / name).chmod(0o755)
        self.install()
        self.install()
        for name in ['pre-commit', 'post-checkout', 'post-merge']:
            with self.subTest(name=name):
                self.assertEqual((hooks / name).read_text().splitlines()[0], '#!/usr/bin/env bash')
        self.git('hook', 'run', 'pre-commit', '--', 'one two', 'three')
        self.assertEqual((self.root / 'calls').read_text(), 'one two\nthree\n')

    def test_skill_changes_refresh_the_local_table_without_staging_worktree_changes(self):
        self.install()
        cache = self.root / '.git/skill-sources.tsv'
        skill = 'agent-shared/skills/sample'
        source = skill + '.skill-source'
        self.write(skill + '/SKILL.md', '---\nname: sample\ndescription: Use when testing.\n---\n# Example\n')
        self.write(source, './\tImported procedure\thttps://example.org/initial\n')
        self.git('add', 'agent-shared/skills')
        self.write('initial.txt', 'other work\n')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('sample/\tImported procedure\thttps://example.org/initial\tshared', cache.read_text(encoding='utf-8'))
        self.assertEqual(self.git('show', 'HEAD:initial.txt').stdout, 'initial\n')
        before = cache.stat().st_mtime_ns
        self.write('other.txt', 'unrelated\n')
        self.git('add', 'other.txt')
        self.assertEqual(self.commit().returncode, 0)
        self.assertEqual(cache.stat().st_mtime_ns, before)
        self.git('mv', skill, 'agent-shared/skills/renamed')
        self.git('mv', source, 'agent-shared/skills/renamed.skill-source')
        self.write('agent-shared/skills/renamed/SKILL.md', '---\nname: renamed\ndescription: Use when testing.\n---\n# Example\n')
        self.git('add', 'agent-shared/skills/renamed/SKILL.md')
        self.assertEqual(self.commit().returncode, 0)
        self.assertIn('renamed/\t', cache.read_text(encoding='utf-8'))
        self.assertNotIn('sample/\t', cache.read_text(encoding='utf-8'))
        self.git('rm', '-r', 'agent-shared/skills/renamed', 'agent-shared/skills/renamed.skill-source')
        self.assertEqual(self.commit().returncode, 0)
        self.assertNotIn('renamed/\t', cache.read_text(encoding='utf-8'))

    def test_staged_conflict_marker_is_rejected(self):
        self.install()
        before = self.git('rev-parse', 'HEAD').stdout
        self.write('notes.md', 'kept\n' + '<' * 7 + ' ours\nmine\n' + '=' * 7 + '\ntheirs\n' + '>' * 7 + ' theirs\n')
        self.git('add', 'notes.md')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('notes.md', result.stderr)
        self.git('rm', '-q', '--cached', 'notes.md')
        self.write('merge.txt', 'a\n' + '|' * 7 + ' base\nb\n')
        self.git('add', 'merge.txt')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('merge.txt', result.stderr)
        self.assertNotIn('notes.md', result.stderr)
        self.git('rm', '-q', '--cached', 'merge.txt')
        self.write('plus.txt', '++ counter\n' + '<' * 7 + ' ours\n')
        self.git('add', 'plus.txt')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('plus.txt:2', result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout, before)

    @unittest.skipUnless(shutil.which('gitleaks'), 'gitleaks is not installed')
    def test_staged_secret_is_rejected(self):
        self.install()
        self.write('config.env', 'GREETING=hello\n')
        self.git('add', 'config.env')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)
        token = 'ghp_' + 'Fq8sV2mK9xLp3RtY7wZb4NcJ6hUe1AdG0iQo'
        self.write('config.env', 'GITHUB_TOKEN=' + token + '\n')
        self.git('add', 'config.env')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('gitleaks reported a secret', result.stderr)
        self.assertNotIn(token, result.stderr)

    def test_line_ending_switch_is_rejected(self):
        self.write('windows.ps1', 'one\r\ntwo\r\n')
        self.git('add', 'windows.ps1')
        self.git('commit', '-qm', 'add crlf file')
        self.install()
        self.write('windows.ps1', 'one\ntwo\nthree\n')
        self.git('add', 'windows.ps1')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('windows.ps1 (crlf -> lf)', result.stderr)
        self.write('windows.ps1', 'one\r\ntwo\r\nthree\r\n')
        self.git('add', 'windows.ps1')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_renamed_file_keeps_its_line_endings(self):
        self.write('old name.ps1', 'one\r\ntwo\r\n')
        self.git('add', 'old name.ps1')
        self.git('commit', '-qm', 'add crlf file')
        self.install()
        self.git('mv', 'old name.ps1', '新しい名前.ps1')
        self.write('新しい名前.ps1', 'one\ntwo\n')
        self.git('add', '新しい名前.ps1')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('新しい名前.ps1 (crlf -> lf)', result.stderr)

    def test_missing_gitleaks_blocks_the_commit(self):
        self.install()
        bin_dir = self.root / 'no-gitleaks-bin'
        bin_dir.mkdir()
        # PATH にあるコマンドを gitleaks だけ除いて並べ、gitleaks の無い環境を作る
        for directory in self.env['PATH'].split(os.pathsep):
            if not os.path.isdir(directory) or directory == str(self.root / 'fake-bin'):
                continue
            for entry in os.scandir(directory):
                name = entry.name
                if name.startswith('gitleaks') or (bin_dir / name).exists() or (bin_dir / name).is_symlink():
                    continue
                if os.access(entry.path, os.X_OK):
                    (bin_dir / name).symlink_to(entry.path)
        self.env['PATH'] = str(bin_dir)
        self.write('config.env', 'GREETING=hello\n')
        self.git('add', 'config.env')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('gitleaks is not available', result.stderr)

    def test_lf_line_added_to_a_crlf_file_is_rejected(self):
        self.write('windows.ps1', 'one\r\ntwo\r\n')
        self.write('empty.txt', '')
        self.git('add', 'windows.ps1', 'empty.txt')
        self.git('commit', '-qm', 'add files')
        self.install()
        self.write('windows.ps1', 'one\r\ntwo\r\nthree\n')
        self.git('add', 'windows.ps1')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('windows.ps1 (crlf -> mixed)', result.stderr)
        self.git('checkout', 'HEAD', '--', 'windows.ps1')
        self.write('empty.txt', 'first\r\n')
        self.git('add', 'empty.txt')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_broken_skill_link_is_rejected(self):
        self.install()
        self.write('agent-shared/skills/sample/SKILL.md',
                   '---\nname: sample\ndescription: Use when testing.\n---\n[gone](references/gone.md)\n')
        self.git('add', 'agent-shared/skills')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('references/gone.md does not exist', result.stderr)

    def test_docs_commit_does_not_need_tomllib(self):
        self.install()
        # tomllib の無い Python 3.10 以前を、import tomllib だけ失敗する python3 で模す
        self.write('old-python/python3', '#!/usr/bin/env bash\n[ "$1" = -c ] && [ "$2" = "import tomllib" ] && exit 1\nexec '
                   + shlex.quote(sys.executable) + ' "$@"\n')
        (self.root / 'old-python/python3').chmod(0o755)
        (self.root / 'old-python/python').symlink_to('python3')
        self.env['PATH'] = str(self.root / 'old-python') + os.pathsep + self.env['PATH']
        self.write('docs/notes.md', '# Notes\n')
        self.git('add', 'docs/notes.md')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(
        'probe' in subprocess.run(['git', '-c', 'hook.probe.command=true', '-c', 'hook.probe.event=commit-msg',
                                   'hook', 'list', 'commit-msg'], capture_output=True, text=True).stdout,
        'this Git does not run hooks defined in the config, so the entry stays')
    def test_install_retires_the_repo_commit_msg_entry(self):
        hooks = self.root / '.git/hooks'
        hooks.mkdir(exist_ok=True)
        (hooks / 'commit-msg.previous.abc123').write_text('#!/usr/bin/env bash\necho mine\n')
        (hooks / 'commit-msg').write_text('#!/usr/bin/env bash\n# managed by dotfiles: portability dispatcher\nset -eu\n'
                                          'hook_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)\n'
                                          '"$hook_dir/commit-msg.dotfiles" "$@"\n'
                                          'if [ -x "$hook_dir/commit-msg.previous.abc123" ]; then exec "$hook_dir/commit-msg.previous.abc123" "$@"; fi\n')
        (hooks / 'commit-msg.dotfiles').write_text('#!/usr/bin/env bash\n')
        self.install()
        self.assertEqual((hooks / 'commit-msg').read_text(), '#!/usr/bin/env bash\necho mine\n')
        self.assertFalse((hooks / 'commit-msg.dotfiles').exists())
        self.assertFalse((hooks / 'commit-msg.previous.abc123').exists())

    def test_new_files_use_lf_unless_their_neighbours_use_crlf(self):
        self.install()
        self.write('new.sh', 'echo one\r\n')
        self.git('add', 'new.sh')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('new.sh (new file, crlf; use lf)', result.stderr)
        self.git('rm', '-q', '--cached', 'new.sh')
        (self.root / 'new.sh').unlink()
        self.write('ps/old.ps1', 'one\r\n')
        self.git('add', 'ps/old.ps1')
        # 前からある CRLF のファイルとして、検査を通さずに置く
        self.git('commit', '-q', '--no-verify', '-m', 'add crlf script')
        self.write('ps/new.ps1', 'two\r\n')
        self.git('add', 'ps/new.ps1')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)
        # 新しい版のディレクトリでも、祖先のディレクトリにある同じ拡張子の CRLF に合わせられる
        self.write('ps/2.0.0/module.ps1', 'three\r\n')
        self.git('add', 'ps/2.0.0/module.ps1')
        result = self.commit()
        self.assertEqual(result.returncode, 0, result.stderr)
        # 拡張子が違えば認めない
        self.write('ps/x.txt', 'five\r\n')
        self.git('add', 'ps/x.txt')
        result = self.commit()
        self.assertIn('ps/x.txt (new file, crlf; use lf)', result.stderr)
        self.git('rm', '-q', '--cached', 'ps/x.txt')
        # HEAD にある最も近い祖先のディレクトリに LF しか無ければ、それより上は探さない
        self.write('ps/lf/a.ps1', 'lf\n')
        self.git('add', 'ps/lf/a.ps1')
        self.git('commit', '-q', '--no-verify', '-m', 'add lf script')
        self.write('ps/lf/new/b.ps1', 'six\r\n')
        self.git('add', 'ps/lf/new/b.ps1')
        result = self.commit()
        self.assertIn('ps/lf/new/b.ps1 (new file, crlf; use lf)', result.stderr)
        self.git('rm', '-q', '--cached', 'ps/lf/new/b.ps1')
        # ルート直下の新しいファイルは、repo のどこかに CRLF があっても認めない
        self.write('notes.ps1', 'four\r\n')
        self.git('add', 'notes.ps1')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('notes.ps1 (new file, crlf; use lf)', result.stderr)

    def test_commits_stay_on_master(self):
        self.install()
        self.git('checkout', '-q', '-b', 'topic')
        self.write('topic.txt', 'topic\n')
        self.git('add', 'topic.txt')
        result = self.commit()
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn('branch topic', result.stderr)

    def test_shared_hook_directory_does_not_block_another_repository(self):
        self.git('config', 'core.hooksPath', str(self.root / 'shared-hooks'))
        self.install()
        other = self.root / 'other'
        other.mkdir()
        for args in [('init', '-q'), ('config', 'core.hooksPath', str(self.root / 'shared-hooks')),
                     ('config', 'user.name', 'Test'), ('config', 'user.email', 'test@example.invalid'),
                     ('config', 'commit.gpgSign', 'false'), ('commit', '--allow-empty', '-qm', 'initial')]:
            result = subprocess.run(['git', *args], cwd=other, env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
