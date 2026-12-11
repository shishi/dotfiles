---
name: arena
description: "Compare independent design proposals for architecture, API/interface shape, or module boundaries. Use for /arena, 'arena this', or when multiple credible design directions need independent attempts before one is chosen. Design only: never race implementations, reviews, or defect hunts."
disable-model-invocation: true
---

# Arena

## Design only

Arena compares designs. Allowed uses: important architecture, API or interface design, module boundaries and ownership, and choices among multiple credible technical options. The parent compares the proposals against the rubric, picks one on stated grounds, and may integrate the stronger parts into a single design.

Forbidden uses: running the same implementation task on several models, competing finished implementations, competing code reviews, adversarial defect hunting, and starting Arena mechanically on small changes. A candidate produces a design artifact: types, signatures, boundaries, alternatives considered, and a rationale. A limited prototype or probe is allowed only to settle a design question. No candidate builds the full implementation, and grafting means the parent folds design decisions into the chosen design by hand.

The default candidate count is 2. When both CLIs are available, run one candidate per CLI using the entries in `policies/models.json` under `models.arena.candidates`.


In Claude Code, read [the Claude Code adapter](../../docs/harness/claude-code.md) once per session before you follow this skill. It maps the Cursor names in kata skills to Claude Code.

[Record the run](../../docs/harness/workflow.md#record-the-run). In a task already underway, add Arena to the same run. Open a todolist with one entry per phase (Frame, Fan out, Cross-judge, Pick, Graft, Verify) before launching anything.

## Phase A: Frame

1. Name the design artifact and any narrow prototype authorized to answer a design question.
2. Derive 3–6 criteria against which the parent will score the proposals. Give candidates the same design question and constraints.
3. Resolve each candidate independently from the ordered Arena list in the profile using [Start a delegate](../../docs/harness/workflow.md#start-a-delegate). Keep the CLI assigned to each slot, including slots with inherited model or effort. Give each candidate a separate output location if it writes.

## Phase B: Fan out

Start the candidates in parallel. Use the native kata agent for candidates on this CLI and the existing cross-CLI delegation route for candidates on the other CLI. Give each the context mode, shared grounding and the design-only brief. Collect the returned artifacts and actual CLI and model used. Report unavailable candidates by slot and reason. With one result, label it a single proposal. With no result, stop and report the failure.

## Phase C: Cross-judge

With at least two completed proposals, ask a read-only verifier on the other CLI to score anonymized proposals against the rubric while you read them. Resolve the cross-judge with [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) and collect its evidence before picking. If it cannot run, name the reason and continue with the parent's rubric. The cross-judge compares designs. The code review happens through review-gate after implementation.

## Phase D: Pick a base

Read every candidate end to end before picking. Score each against the rubric criterion by criterion, not on holistic feel, and compare with the cross-judge when Phase C ran one. Agreement on the base confirms the pick. Disagreement means one of you is biased or the rubric was ambiguous. Read both rationales before deciding.

Pick the base a future maintainer can extend most easily without breaking invariants. When two feel tied, prefer the cleaner boundary or smaller API, per the Laziness Protocol.

## Phase E: Graft

Walk each losing candidate once more for what is worth porting into the base, usually one or two things per candidate, not most of it. Fold each graft in by hand, using [the selected principles](../../docs/harness/workflow.md#resolve-a-principle), including **redesign-from-first-principles** when enabled, so the result stays coherent under one mental model. Don't paste mechanically.

If the candidates converge on one shape, that is strong agreement. Note it and ship the consensus shape. No graft is needed. If they wildly diverge, Phase A was under-specified. Reframe and re-run rather than averaging the divergence.

## Phase F: Verify

Verify the synthesized artifact like any other output, against the design criteria. Resolve [principle settings](../../docs/harness/workflow.md#resolve-a-principle) before applying **prove-it-works**. If verification finds a problem the arena missed, either Phase A was wrong (re-frame and re-run) or a candidate caught it and you missed the graft (go back to Phase E). Don't paper over it.

## Outputs

One synthesized artifact, with a short synthesis note alongside naming the base and why, the cross-judge's verdict or that Phase C skipped the judge, each graft with its source candidate, what was rejected and why, any convergence or dropouts, and the verification result.
