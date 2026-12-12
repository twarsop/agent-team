---
name: plan-assemble
description: Step 5 of the agent-team planner. Validates the plan file, fixes problems in the step that owns them, marks it ready and hands it to the user with instructions for starting the governor. Used by agent-team-plan.
---

# Plan step 5: assemble and hand over

## How

1. Run `python3 {{support_dir}}/validate_plan.py <plan-file> --write-diagram`. This generates the plan's Execution diagram from its units and validates the plan. Never draw or edit the diagram yourself.
2. Fix each error in the step that owns it: scope for acceptance criteria, decompose for units, waves and ownership, verify for verification items. Then re-run with `--write-diagram` until it reports `VALID`, so the diagram always reflects the final units. Fix warnings unless there's a good reason not to.
3. Fill in **Risks and open questions**: baseline failures from recon, assumptions you made, and any decisions the user still has to make.
4. Set `Status: ready`, then run `python3 {{support_dir}}/validate_plan.py <plan-file> --ready`.
5. Hand over to the user with:
   - the plan path
   - the Execution diagram (paste its Mermaid block so it renders in the chat), plus the number of acceptance criteria and verification items
   - any open questions they should answer first
   - how to run it: `claude --agent governor`, then "Execute the plan at `<plan-file>`"
   - a reminder that the plan is a new file in the repo, ready to commit with a message like `Add plan: <title>`. Don't commit it yourself.

## Done when

The validator reports `VALID (ready)` and the user has the handover.
