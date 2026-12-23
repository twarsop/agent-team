# agent-team

A reusable agent team for development work: a planner, a **Council** that runs and judges the work, and **Crews** that do it. It's built for **Claude Code** and installed once from a central copy, so every repository you work in uses the same version.

Work happens in two stages:

1. **Plan:** a sequence of planner skills turns a request into a validated plan, with acceptance criteria, units of work and the verification steps that define "done".
2. **Execute:** you give the plan to the governor. It runs the units in waves, with a crew for each unit, loops on failures up to set limits, and reports back what was done, what wasn't, and why.

Every run starts with a plan. The governor requires one and doesn't plan the work itself, so what gets built, and how it's verified, is fixed before any agent writes code.

## The team

The agents work in two groups:

| Group | Agents | What it does |
|---|---|---|
| **Council** | governor, final reviewer | Looks at the whole change. The governor runs the plan; the final reviewer independently judges the combined result. They're kept separate on purpose: the final reviewer gets a fresh context and never sees the governor's reasoning. Both run on the Council's model (Opus by default). |
| **Crew** | implementer, tester, unit reviewer | Does the work, one unit at a time. Each unit gets its own crew, which builds, tests and reviews it until it passes. A wave runs one crew per unit, in parallel. All three run on the crew's model (Sonnet by default). |

Models are set per group, so everyone in a group always runs on the same model and effort level. See [Choosing models](#choosing-models).

## Install once

```bash
git clone https://github.com/twarsop/agent-team ~/agent-team
~/agent-team/bin/agent-team install --global
```

That's the whole setup. The agents go in `~/.claude/agents/` and the planner skills in `~/.claude/skills/`, where Claude Code finds them in every repository. Shared support files (the plan format, validator and example) live in `~/.agent-team/`. Nothing is written into your repositories except the plans you create.

Options: `--default-governor` makes the governor Claude Code's default agent, and `--dry-run` previews the changes.

**Updating:** run `git pull` in `~/agent-team`. A git hook rebuilds the global install straight away, so every repository picks up the change. `agent-team update` does the same in one command, and `agent-team status --global` shows the installed version.

## 1. Plan

The `agent-team-plan` skill runs five step skills in order and writes a plan into `.agent-team/plans/` in the repository you're working in, named `YYYY-MM-DD-HHMM-<slug>.md` (for example `.agent-team/plans/2026-12-12-1845-password-reset.md`). Plans are committed with the code as a record of what was planned, and the date-time prefix keeps them in the order they were created. The plan is the governor's required input.

```mermaid
flowchart LR
    scope["<b>plan-scope</b><br/>goal · out of scope<br/>acceptance criteria"]
    recon["<b>plan-recon</b><br/>commands · conventions<br/>baseline"]
    decomp["<b>plan-decompose</b><br/>units · waves<br/>ownership · briefs"]
    verify["<b>plan-verify</b><br/>agrees approach with you<br/>run · test · check · e2e"]
    assemble["<b>plan-assemble</b><br/>validate · fix<br/>mark ready"]
    plan[["<b>plan.md</b>"]]
    gov(["<b>Governor</b>"])

    scope --> recon --> decomp --> verify --> assemble --> plan --> gov
    assemble -.->|errors go back to the owning step| decomp

    classDef step fill:#EEEDFE,stroke:#534AB7,stroke-width:1.5px,color:#26215C
    classDef out fill:#F1EFE8,stroke:#5F5E5A,stroke-width:1.5px,color:#2C2C2A
    class scope,recon,decomp,verify,assemble step
    class plan,gov out
```

**Verification is the core of the plan.** `plan-verify` starts by proposing how the work should be verified and asks you to confirm or change it: test levels, tools, environment and mocking, hard-to-test parts, manual checks, strictness and coverage. It then asks about any individual unit where the right approach is unclear, for example code with no existing tests, a third-party service or a UI. Your answers are recorded in the plan's **Verification approach** section, which every tester, unit reviewer and the final reviewer receives.

Each unit then carries typed verification items tagged to acceptance criteria:

| Item | Used by | Example |
|---|---|---|
| `run` | tester, unit reviewer, final reviewer | ``run: `npm test -- reset-tokens` → all tests pass`` |
| `test` | tester | `test: [AC-3] a token used twice returns null the second time` |
| `check` | unit reviewer, final reviewer | `check: [AC-3] only the token hash is stored` |
| `check: manual:` | you | `check: manual: [AC-1] the email renders in Gmail`. The governor lists these for you rather than counting them. |
| `e2e` | final reviewer | `e2e: [AC-1, AC-4] request reset, follow link, set password, log in` |

A unit passes only when all of its `run` items succeed and its unit reviewer passes it. The validator makes sure every acceptance criterion is covered by a unit and checked by at least one item.

**Create a plan**

- Type `/agent-team-plan` (in the terminal or the desktop app's Code tab) and describe the work, or ask Claude Code to "plan this for the agent team: …".
- **Check any plan,** including one written by hand: `agent-team validate-plan <plan.md> [--ready] [--write-diagram]`, or `python3 .agent-team/validate_plan.py <plan.md>` inside a target repo.

**Every plan includes an Execution diagram**: a Mermaid flowchart of the waves, the units in each and the dependencies between them, ending in the final review. It's generated from the plan's units by `validate_plan.py --write-diagram` rather than drawn by hand, so it always matches the plan, and the validator rejects a ready plan whose diagram is missing or out of date. It renders on GitHub, and the governor shows it when it starts a run.

See `planner/plan-format.md` for the full format and rules, and `planner/2026-12-11-1030-password-reset.md` for a complete example.

## 2. Execute

You talk only to the governor and give it a plan. It validates the plan, decides how many agents to use in each wave, briefs them from the plan, runs the review/fix loop and reports against the plan's acceptance criteria. Without a valid plan it stops and points you to the planner.

```mermaid
flowchart TD
    you(["<b>You</b>"])
    gov["<b>Governor</b><br/>Council<br/>runs waves · sizes the crews"]

    subgraph wave["Each wave · one crew per unit, crews run in parallel"]
        direction LR
        impl["<b>Implementers ×N</b><br/>crew<br/>one per unit"]
        test["<b>Testers ×N</b><br/>crew"]
        urev["<b>Unit reviewers ×N</b><br/>crew · read-only"]
        impl --> test --> urev
    end

    final["<b>Final reviewer</b><br/>Council · read-only<br/>fresh context · full diff"]
    report[["<b>Report to you</b><br/>criteria met or not · not done and why<br/>decisions needed"]]

    you <-->|"plan (required)"| gov
    gov -->|briefs| wave
    wave -.->|"FAIL → fix wave<br/>≤ max_fix_rounds per unit"| gov
    wave -->|all units pass| final
    final -.->|"FAIL → fix round<br/>≤ max_final_reviews"| gov
    final -->|PASS or limits reached| report

    classDef high fill:#EEEDFE,stroke:#534AB7,stroke-width:1.5px,color:#26215C
    classDef std fill:#E1F5EE,stroke:#0F6E56,stroke-width:1.5px,color:#04342C
    classDef neutral fill:#F1EFE8,stroke:#5F5E5A,stroke-width:1.5px,color:#2C2C2A
    class gov,final high
    class impl,test,urev std
    class you,report neutral
    style wave fill:transparent,stroke:#888780,stroke-dasharray:6 4
```

<sub>Purple is the Council (Opus by default), green is a crew (Sonnet by default), and dashed arrows are the fix loops.</sub>

**Run it**

- **Terminal:** start Claude Code with `claude --agent governor`, then say "Execute the plan at `.agent-team/plans/<plan>.md`". With `--default-governor`, a plain `claude` is enough.
- **Desktop app (Code tab), or any normal Claude Code session:** run `/agent-team-run` (optionally followed by the plan path). It validates the plan, opens the live board in the desktop app's Browser pane, hands the plan to the governor and passes the governor's questions and report back to you.

Cloud sessions don't read `~/.claude`, so use a local session for both planning and execution.

### If a run is interrupted

If a run dies partway through (Claude Code closes, the machine restarts, the session hits a limit), start it again the same way. The governor notices that the plan's last run didn't finish and resumes it rather than starting over. The live board carries on with the same run, marked "resumed".

It resumes from a journal kept for each run in `.agent-team/runs/<run>/journal/`:

- **Checkpoints from the governor:** each unit passing, being merged or going into a fix round, each wave finishing, and the final review's result, with short notes.
- **Failed reviews' findings,** saved automatically by the hook, so a fix can carry on with the full details.

On resuming, the governor gets a summary built from the journal and the board's records: each unit's last checkpoint and status, the findings of any failed review, and any agents that were cut off mid-task (it redoes those). It checks the repository's state, then carries on without redoing units that are already passed and merged.

The journal is deleted when a run finishes as done. If a run stops or fails, its journal is kept so it can be resumed later. To start a plan over instead, ask the governor to start fresh (`run_board.py start <plan> --fresh`), which sets the old run aside.

### The final report

When the run ends, the governor's report appears in three places:

- **In your session:** the governor's last message, in the terminal or the desktop app.
- **As a document next to the plan:** `<plan>-report-<YYYY-MM-DD-HHMM>.md` in `.agent-team/plans/`, so it lists right after its plan and can be committed with it. Every run gets a new report; earlier ones are never overwritten. It covers each acceptance criterion as met or not met with evidence, what was done and not done, manual checks for you, and decisions needed. When the run closes, agent-team adds a **Run statistics** section with everything the board recorded, so the stored report is a complete record of the run: start and finish times and duration; for each unit, its result, wave, fix rounds, issues found and still open, tokens, and the model and time for each stage; the final review's attempts and findings; tokens, share and agent time per model; plan usage at the start and end of the run with reset times; and the estimated cost. See [an example report](docs/example-report.md).
- **On the live board:** a Final report section below the overview, outlined in green if the run is done or red if it stopped or failed. The overview stays at the top, with the run's start and finish times.

If a report's statistics look wrong (for example, units that passed showing as not passed), recompute them from the run's records with `python3 ~/.agent-team/run_board.py refresh-report <report file>`. Add `--run <run id>` for a run other than the latest; run ids are the folder names in `.agent-team/runs/`.

![A finished run on the live board: the overview stats stay at the top (31 minutes, 3 of 3 units, 13 issues found and none open, tokens and plan usage), with the final report below: acceptance criteria all met with evidence, what was done, manual checks and run statistics](docs/images/final-report-model-versions.png)

Implementers run in separate git worktrees, so units in the same wave can't overwrite each other's files. The unit reviewers and the final reviewer are read-only, and no crew member can start other agents; both are enforced through each agent's tool list.

## Watch a run live

The board opens by itself as soon as the governor starts a run. There's nothing extra to run.

![The live board during a run: overview stats; token use per model with its version (opus 5.6, sonnet 5.6); then the flow from the governor (Council, directing a crew in wave 2) through wave 1 (done) and wave 2 (U3 fixing an open blocker and major) to the final review (Council)](docs/images/board-model-versions.png)

| Where you're running | Where the board appears |
|---|---|
| Desktop app (Code tab), via `/agent-team-run` or asking Claude to run a plan | In the app's Browser pane, beside your session |
| Terminal, `claude --agent governor` | In a new browser tab. If Claude Code is running inside tmux, it opens in a split pane beside it instead |

If a board is already showing from an earlier run, it switches to the new run rather than opening another one. The board stays open until you close it, even after the run ends, so you can look over the final state and report. The board server stops by itself a few minutes after the run has finished and you've closed the board. In tmux, the pane stays until you close it.

To change where the board opens, set this in the repository's `.agent-team/config.toml`, or set the `AGENT_TEAM_BOARD` environment variable to the same values:

```toml
[board]
open = "auto"   # auto (default), browser, tmux or none
```

You can still open it by hand at any time: `agent-team watch` in a terminal, or `agent-team watch --web` for a browser.

In the terminal (in tmux, or via `agent-team watch`) it looks like this:

```
 agent-team ▸ Add password reset by email
 .agent-team/plans/2026-12-11-1030-password-reset.md · run 2026-12-12-1940 · 24m49 · running
 time 24m49  │  units 2/3 passed  │  issues 2 open · 10 found · 2 fix rounds  │  agents 1 running · 12 done  │  tokens 11.88M  │  5h session 34% (+16% this run)  │  week 40%
   opus 5.6    1.76M tokens   15% of all tokens
   sonnet 5.6  10.12M tokens  85% of all tokens

 GOVERNOR (Council)  ◐ directing 1 crew agent in wave 2 opus 5.6  13 briefs · 2 fix rounds · 1.76M tokens
   last checkpoint: U3 fixing · 2m50 ago · round 1: revoke sessions on reset; equalise timing for unknown emails

 WAVE 1 · 2 crews ✔ done
   U1   Reset token service        build ✔ sonnet 5.6 2m48      test ✔ sonnet 5.6 1m32       review ✔ sonnet 5.6 1m03      2 minor notes
   U2   Rate limiter for reset re… build ✔ sonnet 5.6 1m44      test ✔ sonnet 5.6 0m58       review ✔ sonnet 5.6 0m49     fix 1/3  2 blocker/major found, none open · 1 minor note

 WAVE 2 · 1 crew ● in progress
   U3   Reset endpoints            build ◐ sonnet 5.6 1m01      test ·                       review ·                     fix 1/3  2 open (1 blocker, 1 major) · fixing

 FINAL REVIEW (Council) · waiting

 now 1 running: sonnet 5.6 ×1    finished 12: sonnet 5.6 ×12
```

The web board shows the same information as cards. The flow runs from the **governor**, through one column per wave with a card per unit, to the **final review**. The governor and final review are marked as the Council. The governor's card shows what it's doing right now (for example "directing 3 crew agents in wave 2" or "writing the report"), its model and time, the briefs and fix rounds it has directed, its own tokens, and its latest checkpoint. It always uses a dark theme, and stacks into a single column in a narrow pane.

Across the top, an overview shows:

- **Time** the run has taken so far
- **Units passed** against the total, with a progress bar and the current wave
- **Agents** running now and finished
- **Issues** still open, plus the total found and the number of fix rounds so far
- **Tokens** for the whole run, including the governor's own
- **Session (5h)** and **Week**: how much of your plan's usage limits you've used, how much this run added, and when each limit resets, plus an estimated cost for the run

Below that is a small card for each model, showing its tokens and its share of the run's total. Models aren't colour-coded: on the board, colour marks the Council, progress and results. The stored report keeps the full per-model breakdown. Each unit card shows its own token total, its fix round against the limit (for example `fix 1/3`), and its issues: the blockers and majors still open from its latest review, marked *fixing* while a fix is under way, or once it passes, how many it found and fixed and any minor notes. The final review shows the same, with its attempt count.

For each unit it shows which stage is running (build, test, review), the model and version each agent is actually running on (such as `opus 5.6`, read from the agent's own transcript rather than your config), how long it's taken, a tick or cross for each stage, and the fix round. A unit passes (green border) when its build, test and review are all ticked, and a wave passes when all its units pass. 

How it works:

- **The governor opens and closes the board.** It starts a run when it begins a plan and finishes it with its report, and it starts every brief with a `Unit: U3` line.
- **Issues come from the reviews.** The hook counts each review's `[blocker]`, `[major]` and `[minor]` findings, the format the unit reviewers and the final reviewer are told to use. Rounds are checked against the run's limits, taken from your settings when the run starts.
- **Tokens come from transcripts.** Claude Code keeps a transcript for every agent, recording each request's token usage and model. The board totals them, including agents that are still running, so the figures update as the work happens.
- **Plan usage comes from the status line.** Claude Code only passes plan usage (on Pro, Max and Ultra plans) and session cost to a status line command, so the global install sets agent-team's status line. It records those figures and then runs your previous status line unchanged, or shows a short agent-team line if you didn't have one. To turn this off, set `statusline = false` under `[board]` in `~/.agent-team/config.toml` and run `agent-team rebuild`. Without it, or in sessions where the status line doesn't run, the Session and Week tiles show a dash.
- **Claude Code hooks feed it.** The install adds hooks to your Claude Code settings that fire whenever the governor starts or finishes a worker. They record the unit, role and model to `.agent-team/runs/<run>/events.jsonl` in the repository. That folder is git-ignored. The hooks do nothing outside an active run, ignore non-agent-team agents, and never block a tool call. Your other settings and hooks are left as they are, and `uninstall` removes only these hooks.
- **Hooks work in both setups.** They also fire for agents started by a subagent, so the board updates when the governor runs as a subagent (in the desktop app or through `/agent-team-run`) as well as when it's the main session in the terminal. They need a local session; cloud sessions don't read `~/.claude/settings.json`.
- **Viewing only.** Both boards read the event log, so you can start, stop or restart them at any time. If you're not in the repository, use `--repo <path>`. For a one-off terminal snapshot, use `--once`. The web board listens only on `127.0.0.1`, starting at port 4787 and moving to the next free port if that's taken.

## Layout

| Path | What it is |
|---|---|
| `roles/*.md` | Prompts for each role. Edit behaviour here. |
| `team.toml` | Roles, their groups, each group's model, and loop limits. |
| `skills/` | The planner skills (`agent-team-plan` plus five step skills) and `agent-team-run`. |
| `planner/` | Plan format spec, validator and an example plan. |
| `board/` | The live run board: terminal and web views (`run_board.py`, `board.html`) and the hook that feeds them (`run_hook.py`). |
| `bin/agent-team` | Installer, updater and plan validator CLI (Python 3.11+, standard library only). |
| `tests/` | Tests: `python3 -m unittest discover tests` |

## Per-repo settings

To change settings for one repository, add `.agent-team/config.toml` to it. The governor reads it every time it starts, so there's nothing to reinstall:

```toml
[settings]
max_parallel = 6
max_fix_rounds = 2
max_final_reviews = 2
test_command = "pnpm test"
```

For defaults that apply everywhere, edit `~/.agent-team/config.toml` and run `agent-team rebuild`.

### Choosing models

Models are set per group, not per agent: everyone in the Council runs on one model, and everyone in a crew on another. The defaults:

```toml
[groups.council]     # governor and final reviewer
model = "opus"
effort = "high"

[groups.crew]        # implementer, tester and unit reviewer
model = "sonnet"
effort = "medium"
```

To change one, put just that part in `~/.agent-team/config.toml` and run `agent-team rebuild`. For example, to run crews on Opus too:

```toml
[groups.crew]
model = "opus"
```

`model` can be `opus`, `sonnet`, `haiku`, `fable`, a full model ID, or `inherit` (use the session's model). `effort` is `low`, `medium` or `high`.

Don't edit generated files directly. The installer detects edits and refuses to overwrite them (`--force` overrides this). Change the source in this repo instead.

## Optional: install into a repository

If a team wants the agents committed with a project, so anyone who clones it gets them without a global install, you can still install into a repository:

```bash
~/agent-team/bin/agent-team install path/to/repo
```

This writes the same files into the repo (`.claude/agents/`, `.claude/skills/` and `.agent-team/`), pinned to the version you installed. Re-run it to update. Claude Code prefers repo-level agents over global ones with the same name, so a repo install overrides the global one in that repo.

## Remove

`agent-team uninstall --global` (or `uninstall <repo>`) removes every generated file, the default-agent setting and the git hook. It keeps your `config.toml`.
