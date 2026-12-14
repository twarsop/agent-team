# Plan format (agent-team-plan/1)

A plan is a single markdown file in the repository's `.agent-team/plans/` folder (reports from runs of a plan sit next to it, named `<plan>-report-<YYYY-MM-DD-HHMM>.md`), named `YYYY-MM-DD-HHMM-<slug>.md` so that plans list in the order they were created. The planner skills write it, `validate_plan.py` checks it, and the governor carries it out. You can also write or edit one by hand.

Keep the headings and line prefixes exactly as shown below, because the validator parses them.

## Template

```markdown
# Plan: <title>

Status: draft
Format: agent-team-plan/1

## Goal
<2–5 sentences: what this change achieves and why.>

## Out of scope
- <things a worker might reasonably assume are included, but aren't>

## Acceptance criteria
- AC-1: <one observable, testable outcome>
- AC-2: <...>

## Repo facts
- build: `<command>` (or `none`)
- test: `<command>`
- lint: `<command>`
- typecheck: `<command>`
- conventions: <short notes, including the closest existing example to copy>

## Verification approach
- levels: <which mix of unit, integration and e2e tests, and where>
- tools: <test framework and commands; whether new test dependencies are allowed>
- environment: <what's available when tests run, and what must be mocked or faked>
- hard-to-test: <how UI, external services, time, randomness or performance are verified, or `none`>
- manual: <manual checks the user will do, or `none`>
- strictness: <lint, typecheck and full-suite requirements; any excluded baseline failures>
- coverage: <expectations, e.g. a test for every criterion including error cases>

## Execution diagram
<!-- Generated from the Units section by validate_plan.py --write-diagram. Don't edit by hand. -->

```mermaid
<generated: one box per wave, its units, dependency arrows, then the final review>
```

## Units

### U1: <short name>
- Wave: 1
- Owns: `path/to/file.py`, `path/to/dir/`
- Reads: `path/they/need/to/understand.py`
- Depends on: none
- Covers: AC-1, AC-2
- Brief: <what to build, for a worker with no other context. Include exact interfaces other units rely on.>
- Verify:
  - run: `<command>` → <concrete expected result, e.g. exits 0, 12 passed>
  - test: [AC-1] <behaviour to write a test for, with expected outcome>
  - check: [AC-2] <something a unit reviewer confirms by reading the code>

### U2: <short name>
- Wave: 2
- Owns: ...
- Depends on: U1
- ...

## Final verification
- run: `<full test suite>` → <expected>
- e2e: [AC-1, AC-2] <end-to-end scenario and expected outcome>
- check: <cross-unit concern, e.g. interfaces match, no duplicated helpers>

## Risks and open questions
- <baseline failures, assumptions, decisions the user may need to make>
```

## Verification approach

The planner agrees this section with the user before writing any verification items. It's the general policy for verifying the work, and testers, unit reviewers and the final reviewer receive it in every brief. Use the topics in the template, one line each, and leave out any that don't apply.

## Execution diagram

A Mermaid flowchart of the units and waves, generated from the Units section by `validate_plan.py <plan> --write-diagram`. Don't draw it by hand: regenerate it whenever units, waves or dependencies change. GitHub and most editors render it as a picture.

## Verification item types

| Type | Who uses it | What it is |
|---|---|---|
| `run` | tester, unit reviewer, final reviewer | A command and its concrete expected result. Pass or fail, no judgement. |
| `test` | tester | A behaviour to turn into an automated test. |
| `check` | unit reviewer, final reviewer | Something confirmed by reading the code. Start it with `manual:` for a check the user does by hand; agents report these rather than doing them. |
| `e2e` | final reviewer | An end-to-end scenario across units (final verification only). |

Use `[AC-n]` or `[AC-n, AC-m]` at the start of an item to say which acceptance criteria it verifies. Prefer `run` items, then `test`, then `check`: the more an item can be checked by machine, the less it depends on judgement.

## Rules (checked by `validate_plan.py`)

1. `Format: agent-team-plan/1`, and `Status:` is `draft` or `ready`.
2. The Goal, Acceptance criteria, Verification approach, Units and Final verification sections exist, and Verification approach has at least one `- ` line.
3. Acceptance criteria are written `- AC-n: text` and their IDs are unique.
4. Every unit (`### Un: name`) has Wave, Owns, Depends on, Covers, Brief and Verify. Wave is a whole number of 1 or more.
5. Every unit has at least one `run` item. Each item is `run`, `test` or `check`. Every `run` item has a backticked command and an expected result after `→` or `->`.
6. A unit's AC tags only refer to criteria that unit Covers.
7. Dependencies exist and are in an earlier wave.
8. Units in the same wave don't own the same or overlapping paths.
9. Every acceptance criterion is covered by at least one unit and tagged by at least one verification item.
10. Final verification has at least one `run` item, and its tags refer to existing criteria.
11. If there's an Execution diagram, it matches what `--write-diagram` would generate from the Units. With `--ready`, the diagram is required.

Warnings, which don't fail validation: a unit with no `test` items, or a missing Risks section.
