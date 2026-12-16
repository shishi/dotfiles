---
name: setup-kata
description: Configure which models kata uses per role and at what reasoning budget. Detects your available models and writes an always-applied rule that overrides the skill defaults. Use for /setup-kata, "configure kata models", "kata budget", or changing kata's model choices.
---

# Setup kata

Open the installed adapter for your CLI and [Start a delegate](../../docs/harness/workflow.md#start-a-delegate). They define the role names, where the CLI reads its rule, and how settings reach the delegate.

1. Read the existing per-CLI rule and the shipped `policies/models.json`. Show the effective settings for architecture, implementation, research, verification, the Arena candidates and the Arena cross-judge. Preserve existing values until the user changes them. Recognize older playbook names using the shipped legacy role map and keep the cross-judge separate from the candidates and general verification.
2. Detect model and effort support in the target CLI. A budget changes the effort only for roles the user selects and may choose only a supported value. Keep existing overrides. Omit unselected fields instead of copying default values into the rule.
3. Confirm the selections. In the CLI-specific rule, store a JSON code block with the profile structure, for example `{"roles":{"research":{"reasoning":"medium"}}}`. Preserve explicit per-playbook legacy lines for roles whose specialized choices were not changed. An omitted field keeps its profile value. For a native Codex or Claude Code child, write `inherit` only when the user wants the CLI default with parent inheritance as its fallback. Remove the override to return to task-based selection under the shipped defaults.
4. Read the saved rule back and resolve the changed entries against the same CLI capability information before reporting what applies. Explain which settings can be verified only when the delegate runs.

### 7. Offer a verification skill (optional)

Check whether the project has a way to drive the real app for proof (a `verify-*` skill, or an existing harness). If not, offer once: "want a project-local verification skill, so agents can drive the app the way a user does and prove changes work? I can generate one with /create-verification-skill." On yes, invoke `/create-verification-skill` (resolves wherever kata is installed: workspace, user, or plugin). On no, move on without pushing.

### 8. Offer a formal verification skill (optional)

Check whether the project already has a formal verification skill (a project skill that runs a model checker, a proof, or another verifier against the code). If not, offer once: "want a formal verification skill, so agents can prove a key property of your code holds in every case in scope, not only the cases tests reach? I can generate one with /create-formal-verification-skill." On yes, invoke `/create-formal-verification-skill` (resolves wherever kata is installed: workspace, user, or plugin). On no, move on without pushing.
