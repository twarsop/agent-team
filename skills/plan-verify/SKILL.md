---
name: plan-verify
description: Step 4 of the agent-team planner. Agrees with the user how the work should be verified, both in general and for any unit where it's unclear, then writes the Verification approach, each unit's run/test/check items and the Final verification, so testers, unit reviewers and the final reviewer verify against the plan rather than their own judgement. Used by agent-team-plan.
---

# Plan step 4: verification

Verification defines "done" for the whole team: testers implement the `test` items, the unit reviewers and the final reviewer confirm the `check` items, and everyone runs the `run` items. Get the user's input on it before writing anything, because they know things the repo doesn't show: what they trust, what's slow or flaky, and what environments really exist.

This step has three parts: agree the general approach, resolve unclear units, then write the items.

## 1. Agree the general approach

Use what `plan-recon` found to propose a default for each topic below, then ask the user to confirm or change it. Ask in one batch, with your proposal filled in, so they can answer "yes" or change just one line. Leave out any topic the change doesn't involve.

- **Test levels:** which mix of unit, integration and end-to-end tests the change should have, and where each level is worth it.
- **Tools and commands:** the test framework and commands to use, and whether workers may add new test dependencies.
- **Environment:** what's available when tests run (a real database, containers, a dev server, network access), and what must be mocked or faked, such as payment providers or email.
- **External and hard-to-test parts:** how to verify UI, third-party APIs, time-based behaviour, randomness or performance. For example: a fake service, a recorded fixture, a manual check, or out of scope.
- **Manual verification:** whether any manual checks are acceptable. If they are, who does them and when, since agents can't do them.
- **Strictness:** whether lint, typecheck and the full existing suite must pass, and whether any tests that already fail (from recon's baseline) are excluded.
- **Coverage expectations:** for example, a test for every acceptance criterion including its error cases, or a coverage threshold if the repo uses one.

Example of the batch:

> Here's how I propose we verify this. Change anything that's wrong:
> 1. Test levels: unit tests for the token service; integration tests for the endpoints using Supertest; one e2e flow for the full reset.
> 2. Environment: tests use the Postgres test container (`docker compose up -d db`); the mailer is faked, with no real emails.
> 3. Manual: none.
> 4. Strictness: lint, typecheck and the full suite must pass. The 2 tests already failing in `legacy/` are excluded.
> 5. New dependencies: none needed.

Record the agreed answers in the plan's **Verification approach** section, one line per topic (see the plan format). Testers, unit reviewers and the final reviewer get this section in their briefs.

## 2. Resolve unclear units

Draft verification for every unit using the agreed approach. Then look for units where you can't write concrete items with confidence:

- there are no existing tests or test patterns near the code
- the behaviour depends on something you can't run here (hardware, a paid service, a production-only system)
- "correct" is a matter of judgement, such as wording, layout or UX
- several reasonable ways of testing would give quite different confidence or cost
- an acceptance criterion could be read in more than one way when you try to test it

For each such unit, ask the user one focused question: say what's unclear, give 2–3 concrete options with a recommendation, and say what each option would mean for the plan. Batch these into one message when there are several. Don't ask about units where the general approach already gives a clear answer.

If an answer shows that an acceptance criterion can't be verified as written, go back to `plan-scope` and rewrite the criterion with the user.

## 3. Write the items

### Per unit

1. **`run`:** at least one per unit. Use the agreed commands narrowed to the unit, plus lint and typecheck where required. Give a concrete expected result, such as "exits 0" or "all tests pass".
   `- run: \`npm test -- reset-tokens\` → all tests pass`
2. **`test`:** for each acceptance criterion the unit covers, describe the behaviours to test, at the agreed test level, with expected outcomes. Include the error and edge cases, not just the happy path.
   `- test: [AC-3] a token used twice returns null the second time`
3. **`check`:** only for what tests can't show well, such as security properties, following a convention, no breaking change to a public API, or docs updated. If the user agreed to manual checks, write them as `check` items that start with `manual:`, so the governor reports them for the user rather than counting them as done.
   `- check: [AC-3] only the token hash is stored`

Prefer `run`, then `test`, then `check`. The more an item can be checked by machine, the less it relies on judgement.

Tag items with the acceptance criteria they verify, as `[AC-n]` or `[AC-n, AC-m]`. A unit may only tag criteria it covers.

### Final verification

- `run` the full test suite and the build, as strict as agreed.
- Add an `e2e` scenario for each user-facing criterion, crossing unit boundaries, with the expected outcome, unless the user agreed e2e is out of scope.
- Add `check` items for integration concerns: units use each other's interfaces as briefed, there's no duplicated logic, and naming and error handling are consistent.

## Done when

- The user has agreed the Verification approach, and it's recorded in the plan.
- Every unit you were unsure about has been resolved with the user.
- Every acceptance criterion is tagged by at least one item.
