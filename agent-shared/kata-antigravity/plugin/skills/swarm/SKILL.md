---
name: swarm
description: "Fan out N parallel workers, drain them, and return one report. Use for /swarm, 'swarm this', or parallel coverage, gauntlets, and exploration."
disable-model-invocation: true
---

# Swarm

In Antigravity, read [the Antigravity adapter](../../docs/harness/antigravity.md) once per session before you follow this skill. It maps the Cursor names in kata skills to Antigravity.

## Start

[Record the run](../../docs/harness/workflow.md#record-the-run). In a task already underway, add Swarm to the same run. Open a todolist with one entry per phase before launching anything.

1. Frame
2. Fan out
3. Aggregate
4. Report

## Phase A: Frame

1. State the done predicate and the artifact or report the swarm must return.
2. Choose the shape. Partition into independent slices, or mix slices with a declared measurement arm (the same probe run on named commits or models to compare numbers, never to build the same implementation twice). Design comparison belongs to **arena**, not swarm. For a mixed shape, declare `first pass`, `rank all`, or `best-of` before spawning, and say what the selection compares.
3. Use [Start a delegate](../../docs/harness/workflow.md#start-a-delegate) for each slice. Choose the role for its work and name the configured CLI, model and effort. For a measurement arm, name the probe and comparison method before launch.
4. Give each worker its own writable output when it writes. When workers verify or measure commits, each brief names the exact SHAs. A measurement brief also names the method (sample count, what one sample is, order). The worker records both in its result.

## Phase B: Fan out

Start independent slices in parallel. Use the native kata agent on this CLI and the delegated CLI route for a slice assigned to the other CLI. If a worker needs a non-default revision, give it the exact commit and work directory. Keep simultaneous writes in separate locations.

Every brief supplies context mode, goal, constraints, slice, verification method and return format. Reports use PASS, ISSUES, or BLOCKED and include evidence. Collect the actual CLI and model for each result. A failed assignment or omitted required slice stays a gap.

If a worker drops out, proceed with N-1 and note it.

## Phase C: Aggregate

Read the terminal results. Drop a result that does not record the SHAs and method its brief names, and respawn that worker once. After a second miss, record a gap. A gap does not count as a pass. For coverage, every required slice needs a result. For a measurement arm, apply the selection rule declared up front to the measured numbers. Use first pass, rank all, or best-of. Do not paste raw worker dumps.

## Phase D: Report

Return one consolidated in-chat report with a result table, issue one-liners, gaps or dropouts, and the selection rule when a measurement arm was used.
