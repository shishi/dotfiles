---
name: git-commit
description: "承認された変更を意味のある単位で stage・commit し、変更理由を示す Conventional Commit を作成します。commit の依頼や作業の区切りで使い、push の許可は含みません。"
allowed-tools: Bash(git status:*), Bash(git diff:*), Bash(git log:*), Bash(git add:*), Bash(git commit:*), Bash(git restore:*), Bash(git show:*), Bash(git apply:*), Bash(git rev-parse:*)
---

# Git Commit

Create Conventional Commits (1.0.0) with WHY-focused messages.

## Rules beyond what the Conventional Commits spec says

- **Breaking changes**: only `feat!:` / `fix!:` may carry `!`. If a
  refactor/style/docs/chore changed behavior, it is misclassified —
  recategorize as feat or fix.
- For work finished without a PR, make the verification conclusions, the
  conditions needed to interpret them, and constraints on use and maintenance
  traceable from the commit or the reader-facing documentation.
  Use temporary working notes for individual trial logs and investigation steps.
- Subject: imperative mood, under 50 characters.

## Stage only the approved changes

Use `git diff --no-ext-diff --no-textconv` to inspect the actual changes.
Add `--cached` to inspect the full staged diff before staging and again
immediately before committing. If every staged change belongs in the commit,
stage the remaining approved edits in the current index. A commit without
path arguments records the full index.

If changes outside the scope are staged only in other files, check whether
`git diff --no-ext-diff --no-textconv HEAD -- <paths>` shows exactly the
approved changes for the selected tracked files. If it does, run
`git commit --only -- <paths>`. Git commits the working-tree contents of
those paths and keeps the other files staged.

Keep temporary files in a dedicated directory created with `mktemp -d` in
the permitted temporary location outside the checkout. The command uses
`TMPDIR` when set. Remove the directory after verification succeeds.

For a mixed text file, work from the repository root. Save the blob from the
index you are updating (`git show :<path>`) in that temporary directory and
apply only the approved edits to a copy. Take replacement lines from the
staged diff or from `git diff --no-ext-diff --no-textconv HEAD -- <path>`,
which shows the working file after Git's clean filters. With a root-relative
path, generate the patch with
`diff -u --label a/<path> --label b/<path> <original> <edited>`. Run
`git apply --cached --check <patch>`, then `git apply --cached <patch>`
against the same index.

### When the current index contains changes outside the commit scope

Use a separate index when committing by path would disturb the existing
staging or produce a different diff from the approved changes.

1. Record the branch, HEAD (`git rev-parse HEAD`), current index tree
   (`git write-tree`), and the staged edits that must remain. For an ordinary
   commit, run `GIT_INDEX_FILE="$commit_index" git read-tree "$base"` with
   `base` set to the recorded HEAD and `commit_index` set to an absolute
   path to a file that does not yet exist in the temporary directory. Set
   `GIT_INDEX_FILE` for each Git command that uses this index. Stage only
   approved edits there and check the full diff against `base` with
   `git diff --no-ext-diff --no-textconv --cached "$base"`. Record the
   selected tree with `git write-tree` in that index.
2. Plan how to update the **current** index after the commit. For each path
   where `git diff --no-ext-diff --no-textconv -- <path>` shows exactly the
   approved edits still missing from that index, record the diff for
   `git add -- <path>` after the commit. This preserves the existing staged
   edits because the working file already contains them. For files with other
   unstaged edits, save the current index blob (`git show :<path>`) and add
   only the missing approved edits to a copy. Verify that the result contains
   the staged edits you recorded in step 1. Generate a patch with `diff -u`
   as above and check it with `git apply --cached --check`. Leave paths that
   already contain all approved edits staged as they are. Stop if an approved
   edit conflicts with an unrelated staged edit or another Git operation is
   in progress.
3. Wait for other Git writers in the checkout to finish, then check that the
   branch, HEAD, and current index tree still match the recorded state. Run
   the normal commit with `GIT_INDEX_FILE="$commit_index" git commit` so the
   commit and its hooks use the selected index. If the commit fails, leave the
   second patch unapplied and check the current state.
4. Verify that the new commit has the recorded parent and selected tree, and
   that the branch and current index tree still match. For the paths selected
   for `git add`, recheck that their index-to-working-tree diff still matches
   the recorded diff, then run `git add -- <paths>` in the current index.
   Apply any prepared patches with `git apply --cached` to the current index.
   Read the full staged and unstaged diffs with external diff and text
   conversion disabled. Confirm that all previously staged edits outside the
   commit are still staged and that unrelated unstaged edits are still
   unstaged. An empty staged diff fails this check when edits were meant to
   stay staged. If any check fails, retain the temporary files there and
   report the observed state before further changes.

## Checklist before committing

- [ ] Breaking changes are marked `feat!:` / `fix!:`
- [ ] If the project has a CI-skip convention and this commit touches
      no code, the subject carries the project's skip marker

## After the final commit

After the final commit succeeds, verify its destination and record the commit and evidence in the work notes when the task uses them. Follow [git-lossless-integrate](../git-lossless-integrate/SKILL.md) when integrating or cleaning up branches and worktrees. Keep notes needed for follow-up available.
