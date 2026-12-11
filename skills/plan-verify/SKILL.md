---
name: plan-verify
description: Step 4 of the agent-team planner. Defines how each unit and the whole change will be verified (run, test, check and e2e items tagged to acceptance criteria), so testers and reviewers verify against the plan rather than their own judgement. Used by agent-team-plan.
---

# Plan step 4: verification

Add the `Verify:` items to every unit and write the **Final verification** section. The governor's agents treat these as the definition of done: testers implement the `test` items, reviewers confirm the `check` items, and everyone runs the `run` items.

## Per unit

1. **`run`:** at least one per unit. Use the repo's real commands narrowed to the unit, plus lint and typecheck where they exist. Give a concrete expected result, such as "exits 0" or "all tests pass".
   `- run: \`npm test -- reset-tokens\` → all tests pass`
2. **`test`:** for each acceptance criterion the unit covers, describe the behaviours to test, with expected outcomes. Include the error and edge cases, not just the happy path.
   `- test: [AC-3] a token used twice returns null the second time`
3. **`check`:** only for what tests can't show well, such as security properties, following a convention, no breaking change to a public API, or docs updated.
   `- check: [AC-3] only the token hash is stored`

Prefer `run`, then `test`, then `check`. The more an item can be checked by machine, the less it relies on judgement.

Tag items with the acceptance criteria they verify, as `[AC-n]` or `[AC-n, AC-m]`. A unit may only tag criteria it covers.

## Final verification

- `run` the full test suite and the build.
- Add an `e2e` scenario for each user-facing criterion, crossing unit boundaries, with the expected outcome.
- Add `check` items for integration concerns: units use each other's interfaces as briefed, there's no duplicated logic, and naming and error handling are consistent.

## Done when

Every acceptance criterion is tagged by at least one item. If a criterion can't be verified by any item, it's badly written: go back to `plan-scope` and rewrite it with the user.
