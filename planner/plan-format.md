# Plan format (agent-team-plan/1)

A plan is a single markdown file in the repository's `plans/` folder, named `YYYY-MM-DD-HHMM-<slug>.md` so that plans list in the order they were created. The planner skills write it, `validate_plan.py` checks it, and the governor carries it out. You can also write or edit one by hand.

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
  - check: [AC-2] <something a reviewer confirms by reading the code>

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

## Verification item types

| Type | Who uses it | What it is |
|---|---|---|
| `run` | tester, reviewers | A command and its concrete expected result. Pass or fail, no judgement. |
| `test` | tester | A behaviour to turn into an automated test. |
| `check` | unit reviewer, final reviewer | Something confirmed by reading the code. |
| `e2e` | final reviewer | An end-to-end scenario across units (final verification only). |

Use `[AC-n]` or `[AC-n, AC-m]` at the start of an item to say which acceptance criteria it verifies. Prefer `run` items, then `test`, then `check`: the more an item can be checked by machine, the less it depends on judgement.

## Rules (checked by `validate_plan.py`)

1. `Format: agent-team-plan/1`, and `Status:` is `draft` or `ready`.
2. The Goal, Acceptance criteria, Units and Final verification sections exist.
3. Acceptance criteria are written `- AC-n: text` and their IDs are unique.
4. Every unit (`### Un: name`) has Wave, Owns, Depends on, Covers, Brief and Verify. Wave is a whole number of 1 or more.
5. Every unit has at least one `run` item. Each item is `run`, `test` or `check`. Every `run` item has a backticked command and an expected result after `→` or `->`.
6. A unit's AC tags only refer to criteria that unit Covers.
7. Dependencies exist and are in an earlier wave.
8. Units in the same wave don't own the same or overlapping paths.
9. Every acceptance criterion is covered by at least one unit and tagged by at least one verification item.
10. Final verification has at least one `run` item, and its tags refer to existing criteria.

Warnings, which don't fail validation: a unit with no `test` items, or a missing Risks section.
