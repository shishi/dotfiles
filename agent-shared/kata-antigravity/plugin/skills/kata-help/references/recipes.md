# Prompts worth copying

Swap in the real paths, skills, and done checks. Informal wording works.

## Understand

- `/kata-mode read <thread>. restate the underlying issue in your own words, in plain english.`
- `/in-your-own-words <long or messy ask>`
- `/sharpen <the prompt you're about to send>`
- `/kata-mode investigate why <symptom>. give me what we know, what data you used, and your best hypotheses. don't change any code yet.`
- `use /how to understand <subsystem>. then use /why to find out why it broke recently.`
- `/recall my work on <topic> from last week, then read <issue>.`
- `/teach me why you implemented it this way and not <other way>. what did you trade off?`
- `/kata-mode take over this branch. read the decision log, find what's done, and continue. don't redo finished work.`

## Build

- Bug: `/kata-mode <symptom>. repro first, then fix and verify.`
- Bug in an app: `/kata-mode repro this with /verify-<app>. if it repros on main, fix it and show me a video as proof.`
- Bug with a cheap test: `/kata-mode repro <bug> first. if there's a cheap test path, /tdd it. then fix and rerun.`
- Feature: `/kata-mode add <behavior>. <current output> stays byte-identical. verify both.`
- Refactor: `/kata-mode move <code> into one module, zero behavior change. record the current output first and prove it's unchanged after.`
- Perf: `/kata-mode <operation> takes <time> on <fixture>. trace it, fix the measured cause, show me before and after.`

## Design and plan

- `/kata-mode prototype a few options for <feature>. take screenshots or videos for me to compare.`
- `/kata-mode we need <feature>. /architect it first, and answer open questions with prototypes. let me review before proceeding.`
- `/kata-mode write a tutorial for how i would use <new package> first. then /teach me why it beats the current one.`
- `ask /arena for a second opinion on this thread and our approach.`
- `/kata-mode turn this design into a plan. small verifiable PRs, each with its own verification steps.`
- `/kata-mode plan the migration of <library> to <target>. small verifiable PRs. the result must match the original exactly, bugs included.`

## Review and ship

- `review-gate the whole branch, with the frozen spec and acceptance criteria. skeptically. don't change anything yet. no nitpicks unless it's a real bug or regression.` Read the blocking findings too, and recheck fixes through the lane that raised them.
- `/create-formal-verification-skill prove <property> holds in <module>, even when <steps> interleave or retry.` After merges or refactors in that code: `/maintain-formal-verification-skill`.
- `/swarm check every package under <dir> against its check script. one worker per package. one report.`
- `/kata-mode open the pr. small ordered commits, evidence in the description.`
- `/kata-mode babysit this pr. get it green.` For status only: `/kata-mode check on pr <number>. anything outstanding?`
- `/kata-mode land the stack.`

## Away and back

- `/kata-mode im going to bed. <goal> in a fresh worktree off <base>. done means <checks>. keep a decision log. don't ask me before committing. keep checking those results until done. if you're truly stuck after a few hours, stop and write up why.`
- `/show-me-your-work catch me up on what you did last night.` Read its Attention section first.
- `/ketchup` catches you up on this chat since your last message and lists every call that waits on you.
- `/kata-mode full autopilot on this queue. each item is independent.`
- `/kata-mode autopilot these changes, but don't merge. i'll land them.`
- `/reflect capture what we learned so the next run doesn't repeat it.` Approve only edits that change a future decision.
- `/bro` restates the last reply in plain words.
