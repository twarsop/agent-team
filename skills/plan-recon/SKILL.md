---
name: plan-recon
description: Step 2 of the agent-team planner. Finds the repo's build, test, lint and typecheck commands, conventions, current baseline and the files the work affects, and records them in the plan. Used by agent-team-plan.
---

# Plan step 2: repo recon

Fill in the **Repo facts** section and note what you learn for the next steps.

## How

1. **Find the commands.** CI config (for example `.github/workflows/`) is the most reliable source. After that, check `package.json` scripts, `Makefile`, `pyproject.toml`, `justfile` and the README. Record `build`, `test`, `lint` and `typecheck`, or write `none` for any that don't exist.
2. **Confirm they work now.** Run each one. Narrow the test command if the full suite is slow. Record any tests that already fail under **Risks and open questions**, so they aren't blamed on the team.
3. **Note the conventions:** test file layout and naming, error handling, how routes, services and modules are structured. Find the closest existing example of the kind of change being planned and name it in `conventions:`. Workers copy examples better than they follow descriptions.
4. **Map the change.** For each acceptance criterion, note the files or modules likely to be touched or read. Keep these notes for `plan-decompose`; they don't go in the plan as a separate section.

## Done when

Every Repo facts line has a real command or `none`, the baseline is recorded, and you know which files each criterion touches.
