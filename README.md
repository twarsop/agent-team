# agent-team

A reusable "planner, governor and workers" agent team for development work. It installs into any repository for **Claude Code** and **OpenAI Codex**.

Work happens in two stages:

1. **Plan:** a sequence of planner skills turns a request into a validated plan, with acceptance criteria, units of work and the verification steps that define "done".
2. **Execute:** you hand the plan to the governor. It runs the units in waves, delegates to implementers, testers and reviewers, loops on failures up to set limits, and reports back what was done, what wasn't, and why.

Planning is optional. Without a plan, the governor plans the work itself.

## 1. Plan

The `agent-team-plan` skill runs five step skills in order and writes a plan to `.agent-team/plans/<slug>.md`. The governor then carries out that plan instead of planning the work itself.

```mermaid
flowchart LR
    scope["<b>plan-scope</b><br/>goal · out of scope<br/>acceptance criteria"]
    recon["<b>plan-recon</b><br/>commands · conventions<br/>baseline"]
    decomp["<b>plan-decompose</b><br/>units · waves<br/>ownership · briefs"]
    verify["<b>plan-verify</b><br/>run · test · check · e2e<br/>tagged to criteria"]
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

**Verification is the core of the plan.** Each unit carries typed verification items tagged to acceptance criteria:

| Item | Used by | Example |
|---|---|---|
| `run` | tester, reviewers | ``run: `npm test -- reset-tokens` → all tests pass`` |
| `test` | tester | `test: [AC-3] a token used twice returns null the second time` |
| `check` | reviewers | `check: [AC-3] only the token hash is stored` |
| `e2e` | final reviewer | `e2e: [AC-1, AC-4] request reset, follow link, set password, log in` |

A unit passes only when all of its `run` items succeed and its reviewer passes it. The validator makes sure every acceptance criterion is covered by a unit and checked by at least one item.

**Create a plan**

- **Claude Code:** ask it to "plan this for the agent team: …", or use `/agent-team-plan`.
- **Codex:** use `$agent-team-plan`.
- **Check any plan,** including one written by hand: `agent-team validate-plan <plan.md> [--ready]`, or `python3 .agent-team/validate_plan.py <plan.md>` inside a target repo.

See `planner/plan-format.md` for the full format and rules, and `planner/example-plan.md` for a complete example.

## 2. Execute

You talk only to the governor. It decides how many agents to use in each wave, briefs them, runs the review/fix loop and reports back.

```mermaid
flowchart TD
    you(["<b>You</b>"])
    gov["<b>Governor</b><br/>high tier<br/>runs waves · sizes the team"]

    subgraph wave["Each wave · units run in parallel"]
        direction LR
        impl["<b>Implementers ×N</b><br/>standard tier<br/>one per unit"]
        test["<b>Testers ×N</b><br/>standard tier"]
        urev["<b>Unit reviewers ×N</b><br/>standard tier · read-only"]
        impl --> test --> urev
    end

    final["<b>Final reviewer</b><br/>high tier · read-only<br/>fresh context · full diff"]
    report[["<b>Report to you</b><br/>done · not done and why · decisions needed"]]

    you <-->|"plan or task"| gov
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

<sub>Purple is the high tier (Opus by default), green is the standard tier (Sonnet by default), and dashed arrows are the fix loops.</sub>

**Run it**

- **Claude Code:** `claude --agent governor`, then "Execute the plan at `.agent-team/plans/<slug>.md`", or just describe the work. With `--default-governor`, a plain `claude` is enough.
- **Codex:** "Run the agent team on the plan at `.agent-team/plans/<slug>.md`", or "run the agent team: <task>". Codex only spawns subagents when asked, so this phrase (or "governor mode") is what starts it.

## Layout

| Path | What it is |
|---|---|
| `roles/*.md` | Provider-neutral prompts for each role. Edit behaviour here. |
| `team.toml` | Roles, tiers, model mapping and loop limits. |
| `skills/` | The planner skills (`agent-team-plan` plus five step skills). |
| `planner/` | Plan format spec, validator and an example plan. |
| `bin/agent-team` | Installer and plan validator CLI (Python 3.11+, standard library only). |
| `tests/` | Tests: `python3 -m unittest discover tests` |

## Install into a repo

```bash
git clone <this repo> ~/agent-team
~/agent-team/bin/agent-team install path/to/your-repo                       # Claude Code + Codex
~/agent-team/bin/agent-team install path/to/your-repo --providers claude    # just one
~/agent-team/bin/agent-team install path/to/your-repo --default-governor    # make governor the Claude default here
~/agent-team/bin/agent-team install path/to/your-repo --dry-run             # preview
```

This writes:

- `.claude/agents/*.md`: Claude Code subagents (governor, implementer, tester, unit-reviewer, final-reviewer)
- `.codex/agents/*.toml`: Codex custom agents for the workers
- `AGENTS.md`: a marked block telling Codex how to enter governor mode (the rest of the file is left alone)
- `.agent-team/governor.codex.md`: the governor prompt rendered for Codex
- `.claude/skills/` and `.agents/skills/`: the planner skills for Claude Code and Codex
- `.agent-team/plan-format.md`, `validate_plan.py`, `example-plan.md`: the plan format, its validator and an example
- `.agent-team/config.toml`: per-repo overrides (created once and never overwritten)
- `.agent-team/lock.json`: what was generated, so updates and uninstalls are safe

Commit these files so everyone working on the repo gets the team.

## Customise per repo

Edit `.agent-team/config.toml` in the target repo, then re-run `install`:

```toml
[settings]
max_parallel = 6
max_fix_rounds = 2
test_command = "pnpm test"

[tiers.high]
codex_model = "<your preferred top model>"
```

Don't edit generated files directly. The installer detects edits and refuses to overwrite them (`--force` overrides this). `agent-team status <repo>` shows which files are ok, edited or missing.

## Update and remove

- **Update:** pull this repo, then re-run `install` on each target. Only changed files are rewritten, and files from removed roles or providers are deleted.
- **Remove:** `agent-team uninstall <repo>` removes everything it generated, strips the `AGENTS.md` block and the default-agent setting, and keeps `config.toml`.

## How the providers differ

| | Claude Code | Codex |
|---|---|---|
| Governor | Subagent file, started with `--agent` | Main session, via the `AGENTS.md` block |
| Models | `opus` / `sonnet` from the tiers | Codex default unless `codex_model` is set |
| Parallel isolation | Implementers use `isolation: worktree` | Shared working tree. The governor only parallelises units with separate files |
| Read-only reviewers | Enforced by the tool list | Instruction only. Codex agents inherit the parent session's sandbox |
| Worker can't delegate | `Agent` left out of `tools` | Instruction only |

## Adding a provider

Add an output function next to `claude_agent` and `codex_agent` in `bin/agent-team`, plus `DELEGATION` and `MERGE` notes for it. The role prompts stay the same.
