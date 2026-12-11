---
name: plan-decompose
description: Step 3 of the agent-team planner. Splits the work into units with file ownership, dependencies, covered acceptance criteria and self-contained briefs, grouped into waves. Used by agent-team-plan.
---

# Plan step 3: units and waves

Write the **Units** section, leaving out the `Verify:` items (`plan-verify` adds those).

## What makes a good unit

- **Owns its files.** Two units in the same wave never own the same or overlapping paths.
- **Fits one agent pass**, roughly one module or one feature slice. Split anything you'd expect to take several hundred lines across many files.
- **Covers specific acceptance criteria.** Every criterion must end up in some unit's `Covers`.
- **Isn't over-split.** A small task is one unit. Splitting adds coordination cost.

## Waves

- Shared foundations such as types, schema and interfaces go in an early wave, so later units build on stable interfaces.
- A unit that depends on another goes in a later wave. Units in the same wave run in parallel.
- Prefer vertical slices (one behaviour end to end) over horizontal layers when they don't create file overlaps.

## Briefs

Workers have no other context, so each `Brief:` must stand alone:

- what to build and why, in 2–6 sentences
- exact names and signatures of anything other units depend on
- any constraint that isn't obvious from the code

Use `Reads:` for files the worker needs to understand but mustn't change.

## Done when

Every acceptance criterion is in at least one unit's `Covers`, there are no ownership clashes within a wave, and every dependency points to an earlier wave.
