---
name: plan-assemble
description: Step 5 of the agent-team planner. Validates the plan file, fixes problems in the step that owns them, marks it ready and hands it to the user with instructions for starting the governor. Used by agent-team-plan.
---

# Plan step 5: assemble and hand over

## How

1. Run `python3 {{support_dir}}/validate_plan.py <plan-file>`.
2. Fix each error in the step that owns it: scope for acceptance criteria, decompose for units, waves and ownership, verify for verification items. Then re-run until it reports `VALID`. Fix warnings unless there's a good reason not to.
3. Fill in **Risks and open questions**: baseline failures from recon, assumptions you made, and any decisions the user still has to make.
4. Set `Status: ready`, then run `python3 {{support_dir}}/validate_plan.py <plan-file> --ready`.
5. Hand over to the user with:
   - the plan path
   - a summary of units per wave, the number of acceptance criteria and the number of verification items
   - any open questions they should answer first
   - how to run it: `claude --agent governor`, then "Execute the plan at `<plan-file>`"
   - a reminder that the plan is a new file in the repo, ready to commit with a message like `Add plan: <title>`. Don't commit it yourself.

## Done when

The validator reports `VALID (ready)` and the user has the handover.
