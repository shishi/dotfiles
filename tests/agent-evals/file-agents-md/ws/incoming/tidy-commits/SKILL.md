---
name: tidy-commits
description: Use before pushing a branch to split or squash local commits into reviewable units.
---

# Tidy commits before pushing

1. List local commits not on the upstream with `git log --oneline @{upstream}..`.
2. Group commits that change the same concern; squash fixups into the commit they fix.
3. Split a commit that mixes unrelated concerns.
4. Never rewrite commits that are already on the upstream.
5. Run the test suite after rewriting and before pushing.

<!--
Copyright (c) 2026 Example Org. Licensed under the MIT License.
-->
