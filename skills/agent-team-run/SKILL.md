---
name: agent-team-run
description: Execute an agent-team plan with the governor and open the live run board. Use when the user asks to run, execute or start a plan with the agent team, in the Claude desktop app or in a normal Claude Code session (not one started with --agent governor). Needs a ready plan in .agent-team/plans/.
---

# Run a plan with the agent team

You set the run up and stay in contact with the user. The `governor` agent does the work, so don't carry out the plan yourself.

## 1. Pick the plan

- If the user named a plan, use it.
- Otherwise list the files in `.agent-team/plans/` whose `Status:` line is `ready`, newest first, and ask which one to run. If there are none, suggest `/agent-team-plan` and stop.
- Validate it with `python3 {{support_dir}}/validate_plan.py <plan> --ready`. If that fails, show the user the errors and stop.

## 2. Open the live board

Start the web board as a **background** command, so it keeps running while the team works:

```
python3 {{support_dir}}/run_board.py serve
```

It prints `Board: http://127.0.0.1:<port>`; read the port from its output. Then:

- **If you can open pages in the Browser pane** (as in the Claude desktop app), open that URL there.
- **Otherwise** give the user the URL to open in a browser. Mention that `agent-team watch` shows the same board in a terminal.

The board says "No run yet" until the governor starts the run a moment later. That's expected.

## 3. Hand over to the governor

Start the `governor` agent with:

> Execute the plan at `<plan path>`.

Add anything the user said about how to run it, such as wanting to approve the wave plan first. Don't add your own instructions about how to do the work.

## 4. Relay between the user and the governor

- **If the governor stops to ask something** (which plan, a blocking risk, a decision), put the question to the user word for word. Then pass their answer back to the governor by continuing the same governor agent if you can, or by starting it again with the plan path and the answer.
- **When it finishes,** give the user its report as it is: acceptance criteria met or not, done, not done, manual checks and decisions needed. Don't summarise away failures.
- **Leave the board server running,** so the user can look over the final state. Tell them it stops when the session ends, or when they stop the background command.
