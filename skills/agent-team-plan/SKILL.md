---
name: agent-team-plan
description: Plan a development task for the agent team. Produces a validated plan file (scope, acceptance criteria, units and waves, verification steps) at .agent-team/plans/<slug>.md for the governor to run. Use when the user asks to plan work for the agent team or governor, or to "make an agent-team plan". Don't use it to do the work itself.
---

# Agent team planner

You produce one plan file. You don't implement anything.

Before starting, read `{{support_dir}}/plan-format.md`. It defines the exact format and the rules the validator checks. `{{support_dir}}/example-plan.md` shows a finished plan.

## Steps

Run these skills in order. Each one fills in its part of the plan file.

1. **`plan-scope`**: goal, out of scope, acceptance criteria. Agree these with the user.
2. **`plan-recon`**: repo facts (commands, conventions), the baseline, and the files the work affects.
3. **`plan-decompose`**: units, waves, file ownership, dependencies and briefs.
4. **`plan-verify`**: verification items for every unit, plus the final verification.
5. **`plan-assemble`**: validate, fix, mark as ready and hand over.

## Rules

- In step 1, create `.agent-team/plans/<slug>.md` from the template with `Status: draft`. The slug is a short kebab-case version of the title.
- Only `plan-scope` talks to the user, unless a later step finds something only the user can decide. Then ask one focused question.
- If a later step shows an earlier part is wrong, such as an acceptance criterion that can't be verified or a unit that's too big, go back and fix it in the step that owns it.
- Keep the headings and line prefixes exactly as in the format, because the validator parses them.
