---
name: agent-team-run
description: Execute an agent-team plan with the governor and open the live run board. Use when the user asks to run, execute or start a plan with the agent team, in the Claude desktop app or in a normal Claude Code session (not one started with --agent governor). Needs a ready plan in .agent-team/plans/.
---

# Run a plan with the agent team

You set the run up and stay in contact with the user. The `governor` agent does the work, so don't carry out the plan yourself.

## 1. Pick the plan

- If the user named a plan, use it.
- Otherwise list the files in `.agent-team/plans/` whose `Status:` line is `ready` (ignoring `-report-` files), newest first, and ask which one to run. If there are none, suggest `/agent-team-plan` and stop.
- If the user asks to resume or restart an interrupted run, pick its plan the same way. The governor finds the interrupted run itself and carries on from its last checkpoint.
- Validate it with `python3 {{support_dir}}/validate_plan.py <plan> --ready`. If that fails, show the user the errors and stop.

## 2. Open the live board

The user shouldn't have to do anything to see the board.

- **If you can open pages in the Browser pane** (as in the Claude desktop app): start the board as a **background** command, so it keeps running while the team works:

  ```
  python3 {{support_dir}}/run_board.py serve --opened-by-claude --idle-exit 180
  ```

  It prints `Board: http://127.0.0.1:<port>`. Read the port from its output and open that URL in the Browser pane. The board says "No run yet" until the governor starts the run a moment later. That's expected. Because the server is marked as opened by you, the governor won't open another viewer.
- **Otherwise** skip this step. When the governor starts the run, the board opens by itself (in a browser tab, or a tmux pane if the session is inside tmux).

## 3. Hand over to the governor

Start the `governor` agent with:

> Execute the plan at `<plan path>`.

Add anything the user said about how to run it, such as wanting to approve the wave plan first. Don't add your own instructions about how to do the work.

## 4. Relay between the user and the governor

- **If the governor stops to ask something** (which plan, a blocking risk, a decision), put the question to the user word for word. Then pass their answer back to the governor by continuing the same governor agent if you can, or by starting it again with the plan path and the answer.
- **When it finishes,** give the user its report as it is: acceptance criteria met or not, done, not done, manual checks and decisions needed, plus the path of the report file it saved next to the plan. Don't summarise away failures. The board shows the same report.
- **Leave the board open** so the user can look over the final state. It stays up for as long as the user keeps it open, and the server stops by itself a few minutes after they close it.
