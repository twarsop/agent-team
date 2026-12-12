---
name: agent-team-plan
description: Plan a development task for the agent team. Produces a validated plan file (scope, acceptance criteria, units and waves, verification steps) in the repository's .agent-team/plans/ folder for the governor to run. Use when the user asks to plan work for the agent team or governor, or to "make an agent-team plan". Don't use it to do the work itself.
---

# Agent team planner

You produce one plan file. You don't implement anything.

Before starting, read `{{support_dir}}/plan-format.md`. It defines the exact format and the rules the validator checks. `{{support_dir}}/example-plan.md` shows a finished plan.

## Steps

Run these skills in order. Each one fills in its part of the plan file.

1. **`plan-scope`**: goal, out of scope, acceptance criteria. Agree these with the user.
2. **`plan-recon`**: repo facts (commands, conventions), the baseline, and the files the work affects.
3. **`plan-decompose`**: units, waves, file ownership, dependencies and briefs.
4. **`plan-verify`**: agree the verification approach with the user, resolve any unclear units with them, then write verification items for every unit plus the final verification.
5. **`plan-assemble`**: validate, fix, mark as ready and hand over.

## Rules

- In step 1, create the plan file from the template with `Status: draft`, in `.agent-team/plans/` at the root of the repository you're planning (create the folder if needed). Plans are committed with the code.
- Name it `YYYY-MM-DD-HHMM-<slug>.md`, using the current local date and time (run `date +%Y-%m-%d-%H%M`) and a short kebab-case slug of the title, for example `.agent-team/plans/2026-12-12-1845-password-reset.md`. The prefix makes plans list in the order they were created.
- Never rename or overwrite an existing plan. Reworking an old plan means a new file.
- `plan-scope` and `plan-verify` talk to the user. Other steps ask only when they find something only the user can decide, and then ask one focused question.
- If a later step shows an earlier part is wrong, such as an acceptance criterion that can't be verified or a unit that's too big, go back and fix it in the step that owns it.
- Keep the headings and line prefixes exactly as in the format, because the validator parses them.
