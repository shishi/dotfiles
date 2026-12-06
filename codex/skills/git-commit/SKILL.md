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
- When one hunk holds both your change and someone
  else's, stage only your lines by editing a copy of the index. From the repository root (`git rev-parse
  --show-toplevel`) with root-relative paths, write the current index version
  (`git show :<path>`) to a file outside the repository, copy it, and change
  only your lines in the copy, taking added lines from `git diff <path>` (which
  has passed the file's clean filter). Make a patch with `diff -u --label
  a/<path> --label b/<path> <index copy> <your copy>`, then run `git apply
  --cached --check` and `git apply --cached`. Because the patch is made from
  the current index, it keeps whatever others have staged; if the index changed
  in between, make it again.

## Checklist before committing

- [ ] Breaking changes are marked `feat!:` / `fix!:`
- [ ] If the project has a CI-skip convention and this commit touches
      no code, the subject carries the project's skip marker

## After the final commit

After the final commit succeeds, verify its destination and record the commit and evidence in the work notes when the task uses them. Follow [git-lossless-integrate](../git-lossless-integrate/SKILL.md) when integrating or cleaning up branches and worktrees. Keep notes needed for follow-up available.
