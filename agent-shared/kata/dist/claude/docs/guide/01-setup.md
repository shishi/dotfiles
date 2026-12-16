# Set up kata

In this page you install the plugin, pick which models kata uses, and run your first task. Setup is one command plus a short conversation.

## Install the plugin

From the dotfiles checkout, run `setup.sh` for the normal installation. For an existing setup, install or refresh kata with the commands for the CLI you use:

```sh
bash agent-shared/bin/kata-claude-install.sh
bash agent-shared/bin/kata-codex-install.sh
```

Claude Code registers `kata@kata-local`. Codex registers `kata@kata-codex` and uses the `kata-agent` already provided by dotfiles to its agent directory.

In a fresh session run `/kata:kata-help` in Claude Code or `$kata:kata-help` in Codex. To collect Codex usage, open `/hooks` and review and trust the kata measurement hooks. Codex asks for review again after a bundled script changes.

## Pick your models

Open [setup-kata](../../skills/setup-kata/SKILL.md) to configure the CLI, model and reasoning for each role. [The delegation procedure](../harness/workflow.md#start-a-delegate) describes how settings are applied.

## Accept the verification offers, or don't

At the end of setup, `/setup-kata` looks for a way to prove app behavior in your project, either a `verify-*` skill or an existing harness. If it finds neither, it offers once to generate one with [`/create-verification-skill`](../../skills/create-verification-skill/SKILL.md).

If you accept, the skill creates a project-local verification skill using your CLI's project skill directory and proves it works. See [Verify and ship](./06-verify-and-ship.md#create-a-project-verification-skill) for when to create one.

If you're new to kata, say yes. An agent that can check its own work keeps going until the check passes. An agent that can't hands every result back to you to check by hand. Of everything in this guide, the verification skill pays off the most.

Then setup offers once to generate a formal verification skill with [`/create-formal-verification-skill`](../../skills/create-formal-verification-skill/SKILL.md), unless the project already has one. Tests check the cases someone thought to write. A formal verification skill checks one key property of your code, such as "a job never runs twice at once", in every case within a stated scope. Say yes when your code has concurrency, retries, a state machine, or a parser, where a bug is costly and tests rarely reach the case that breaks. Otherwise say no, and run it later if that changes. [Verify and ship](./06-verify-and-ship.md#prove-a-property-with-a-formal-verification-skill) covers it.

After setup, start a new chat. The model rule applies to new sessions.

## Keep the cost in check

Use [setup-kata](../../skills/setup-kata/SKILL.md) to set a role's model or reasoning level. With the shipped defaults, native Codex and Claude Code work uses task-based selection for omitted fields. Explicitly inherited fields use the CLI default, then the parent setting. Arena runs only for design decisions that benefit from independent proposals. The existing review-gate chooses its own reviewers when the finished change needs code review.

## Run your first task

In Claude Code, send `/kata:kata-mode add a --json flag to this command and verify both output formats`. In Codex, attach `$kata:kata-mode` to the same request. kata selects a playbook, records the acceptance criteria and runs the work. Use the same skill again when a later request starts a separate task.

Next: [Route work through `/kata-mode`](./02-kata-mode.md).
