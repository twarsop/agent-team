---
name: plan-scope
description: Step 1 of the agent-team planner. Agrees the goal, out-of-scope items and testable acceptance criteria with the user and writes them to the plan file. Used by agent-team-plan; use it directly only to rework a plan's scope.
---

# Plan step 1: scope

Write the **Goal**, **Out of scope** and **Acceptance criteria** sections of the plan.

## How

1. Read the request and skim the code it mentions, so your questions are specific.
2. Ask only what you can't reasonably decide yourself, at most five questions in one batch. Good targets are edge cases, error behaviour, limits, and who or what is affected.
3. Write the acceptance criteria. Each one:
   - describes one observable outcome, not how it's built
   - can be checked by a test, a command or a specific code inspection
   - uses concrete values, for example "returns 429 after 5 requests per hour" rather than "is rate limited"
   - avoids vague words such as "fast", "clean", "robust" or "user-friendly" unless it gives a threshold
4. Under Out of scope, list anything a worker might reasonably assume is included.
5. Show the user the acceptance criteria and get their agreement. They're the contract the whole team works to.

## Done when

The user has agreed the acceptance criteria, and the plan file exists with `Status: draft`.
