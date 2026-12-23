# Report: Add password reset by email

- Plan: [2026-12-11-1030-password-reset.md](../planner/2026-12-11-1030-password-reset.md)
- Status: done
- Finished: 2026-12-12 20:14

## Acceptance criteria
| Criterion | Result | Evidence |
|---|---|---|
| AC-1: registered email gets one reset email and 202 | met | `npm test -- password-reset` passed; e2e reset flow |
| AC-2: unknown email gets 202, nothing sent | met | test: unknown email, mailer not called |
| AC-3: token expires after 30 minutes, single use | met | U1 tests with fake timers |
| AC-4: valid token updates password, revokes sessions | met | U3 tests; e2e log-in with new password |
| AC-5: 6th request in an hour gets 429 | met | U2 rate-limit test |

## Done
- **U1** reset token service: hashed, single-use, 30-minute tokens.
- **U2** rate limiter: fixed after review found emails weren't normalised and the limit was off by one.
- **U3** endpoints: fixed after review found a missing session revocation (blocker) and a timing difference between known and unknown emails (major).
- Full suite and build pass; final review passed.

## Not done
None.

## Manual checks for you
- Check the reset email renders correctly in Gmail and Outlook.

## Decisions needed
None.

## Run statistics

_Added by agent-team from the run's live board. Times are local._

### Overview

| Measure | Value |
|---|---|
| Status | done |
| Started | 2026-12-12 19:43 |
| Finished | 2026-12-12 20:14 |
| Time | 31m02 |
| Units passed | 3 of 3, in 2 waves |
| Final review | passed, attempt 1 of 2 |
| Fix rounds | 2 |
| Issues found | 13 (1 blocker, 3 major, 9 minor) |
| Issues still open | 0 |
| Agents | 16 finished |
| Agent time | 30m23 in total across agents |
| Tokens | 13.34M (output 392.7k, input 9.8k, cache read 11.82M, cache write 1.11M) |
| Estimated cost | ≈ $4.90 at list prices |

### Units

| Unit | Wave | Result | Fix rounds | Issues found | Open | Tokens | Build | Test | Review |
|---|---|---|---|---|---|---|---|---|---|
| U1 Reset token service | 1 | passed | 0 | 2 minor | none | 2.48M | ✔ sonnet 5.6 2m48 | ✔ sonnet 5.6 1m32 | ✔ sonnet 5.6 1m03 |
| U2 Rate limiter for reset requests | 1 | passed | 1 | 2 major, 2 minor | none | 3.66M | ✔ sonnet 5.6 1m44 | ✔ sonnet 5.6 0m58 | ✔ sonnet 5.6 0m49 |
| U3 Reset endpoints | 2 | passed | 1 | 1 blocker, 1 major, 3 minor | none | 4.99M | ✔ sonnet 5.6 2m00 | ✔ sonnet 5.6 1m10 | ✔ sonnet 5.6 0m55 |

### Final review

| Attempts | Result | Issues found | Open | Model and time |
|---|---|---|---|---|
| 1 of 2 | passed | 2 minor | none | ✔ opus 5.6 4m00 |

### Models

| Model | Tokens | Share | Output | Input | Cache read | Cache write | Agents | Agent time | Roles |
|---|---|---|---|---|---|---|---|---|---|
| opus 5.6 | 2.21M | 17% | 53.2k | 1.6k | 1.95M | 202.6k | 1 | 4m00 | final-reviewer, governor |
| sonnet 5.6 | 11.13M | 83% | 339.5k | 8.2k | 9.87M | 910.0k | 15 | 26m23 | implementer, tester, unit-reviewer |

### Plan usage

| Limit | At start | At end | Used by this run | Resets |
|---|---|---|---|---|
| Session (5-hour) | 18.0% | 33.5% | +15.5% | 2026-12-12 22:21 |
| Week (7-day) | 37.0% | 40.0% | +3.0% | 2026-12-15 20:04 |
