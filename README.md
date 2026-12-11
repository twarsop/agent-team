# agent-team

A reusable "governor and workers" agent team for development work. It installs into any repository for **Claude Code** and **OpenAI Codex**.

You talk only to the governor. It plans the work into waves, decides how many agents to use, delegates to implementers, testers and reviewers, runs a review/fix loop with round limits, and reports back what was done, what wasn't, and why.

```
You ⇄ Governor (high tier)
        │  plans waves, sizes the team
        ▼
   ┌─ each wave ───────────────────────────────────────────────┐
   │  Implementers ×N → Testers ×N → Unit reviewers ×N        │
   └──────────────────────────────┬────────────────────────────┘
        FAIL → fix wave (≤ max_fix_rounds per unit)  ↺
        all pass ▼
   Final reviewer (high tier, fresh context, full diff)
        FAIL → fix round (≤ max_final_reviews)  ↺
        PASS or limits reached ▼
   Report: done / not done and why / decisions needed
```

## Layout

| Path | What it is |
|---|---|
| `roles/*.md` | Provider-neutral prompts for each role. Edit behaviour here. |
| `team.toml` | Roles, tiers, model mapping and loop limits. |
| `bin/agent-team` | Installer (Python 3.11+, standard library only). |
| `tests/` | Installer tests: `python3 -m unittest discover tests` |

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
- `.agent-team/config.toml`: per-repo overrides (created once and never overwritten)
- `.agent-team/lock.json`: what was generated, so updates and uninstalls are safe

Commit these files so everyone working on the repo gets the team.

## Use it

- **Claude Code:** `claude --agent governor`, then describe the work. With `--default-governor`, a plain `claude` is enough.
- **Codex:** `run the agent team: <task>`. Codex spawns subagents only when asked, so this phrase (or "governor mode") is what starts it.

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
