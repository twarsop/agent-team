# Plan: Add password reset by email

Status: ready
Format: agent-team-plan/1

## Goal
Let users who've forgotten their password reset it with a single-use link sent by email. This cuts support tickets for locked-out accounts. It reuses the existing mailer and token utilities.

## Out of scope
- SMS or authenticator-based recovery
- Changing password strength rules
- UI styling beyond the existing form components

## Acceptance criteria
- AC-1: POST /auth/reset-request with a registered email sends one reset email and returns 202
- AC-2: POST /auth/reset-request with an unknown email also returns 202 and sends nothing, so accounts can't be enumerated
- AC-3: A reset token expires after 30 minutes and can be used only once
- AC-4: POST /auth/reset with a valid token and a new password updates the password and invalidates existing sessions
- AC-5: Reset requests are limited to 5 per email per hour; the 6th returns 429

## Repo facts
- build: `npm run build`
- test: `npm test`
- lint: `npm run lint`
- typecheck: `npm run typecheck`
- conventions: Express routers in `src/routes/`, services in `src/services/`, Jest tests next to the code as `*.test.ts`. Copy the structure of `src/routes/verify-email.ts`.

## Verification approach
- levels: unit tests for the token service and rate limiter; integration tests for the endpoints with Supertest; one e2e flow for the full reset
- tools: Jest and Supertest, already in the repo; no new test dependencies
- environment: tests use the Postgres test container (`docker compose up -d db`); the mailer is faked, with no real emails sent
- hard-to-test: token expiry uses Jest fake timers rather than real waiting
- manual: check the reset email renders correctly in Gmail and Outlook
- strictness: lint, typecheck and the full suite must pass; no excluded failures
- coverage: a test for every criterion, including its error cases

## Execution diagram
<!-- Generated from the Units section by validate_plan.py --write-diagram. Don't edit by hand. -->

```mermaid
flowchart LR
    subgraph W1["Wave 1"]
        U1["<b>U1</b> Reset token service<br/>AC-3"]
        U2["<b>U2</b> Rate limiter for reset requests<br/>AC-5"]
    end
    subgraph W2["Wave 2"]
        U3["<b>U3</b> Reset endpoints<br/>AC-1, AC-2, AC-4, AC-5"]
    end
    FINAL(["Final review"])
    U1 --> U3
    U2 --> U3
    W2 --> FINAL
    classDef unit fill:#E1F5EE,stroke:#0F6E56,color:#04342C
    classDef final fill:#EEEDFE,stroke:#534AB7,color:#26215C
    class U1,U2,U3 unit
    class FINAL final
```

## Units

### U1: Reset token service
- Wave: 1
- Owns: `src/services/reset-tokens.ts`, `src/services/reset-tokens.test.ts`, `migrations/2026_12_add_reset_tokens.sql`
- Reads: `src/services/tokens.ts`, `src/db/`
- Depends on: none
- Covers: AC-3
- Brief: Add a `reset_tokens` table (token hash, user id, expires_at, used_at) and a service exporting `createResetToken(userId): Promise<string>` and `consumeResetToken(token): Promise<userId | null>`. Store only a SHA-256 hash of the token. Tokens expire after 30 minutes and are single-use.
- Verify:
  - run: `npm test -- reset-tokens` → all tests pass
  - run: `npm run typecheck` → exits 0
  - test: [AC-3] a token consumed twice returns the user id the first time and null the second
  - test: [AC-3] a token older than 30 minutes returns null
  - check: [AC-3] only the token hash is stored, never the raw token

### U2: Rate limiter for reset requests
- Wave: 1
- Owns: `src/middleware/reset-rate-limit.ts`, `src/middleware/reset-rate-limit.test.ts`
- Reads: `src/middleware/rate-limit.ts`
- Depends on: none
- Covers: AC-5
- Brief: Add middleware limiting reset requests to 5 per normalised email per rolling hour, returning 429 after that. Reuse the existing rate-limit store.
- Verify:
  - run: `npm test -- reset-rate-limit` → all tests pass
  - test: [AC-5] the 6th request for the same email within an hour gets 429; a different email is unaffected
  - check: [AC-5] emails are normalised (trimmed, lower-cased) before counting

### U3: Reset endpoints
- Wave: 2
- Owns: `src/routes/password-reset.ts`, `src/routes/password-reset.test.ts`, `src/templates/reset-email.html`
- Reads: `src/routes/verify-email.ts`, `src/services/mailer.ts`, `src/services/sessions.ts`
- Depends on: U1, U2
- Covers: AC-1, AC-2, AC-4, AC-5
- Brief: Add POST /auth/reset-request (uses U2's middleware; always returns 202; sends an email containing the reset link only for registered emails) and POST /auth/reset (consumes the token through U1, sets the new password through the existing password service, and revokes all of the user's sessions).
- Verify:
  - run: `npm test -- password-reset` → all tests pass
  - run: `npm run lint` → exits 0
  - test: [AC-1] a registered email gets 202 and the mailer is called once with a link containing a token
  - test: [AC-2] an unknown email gets 202 and the mailer isn't called
  - test: [AC-4] a valid token updates the password and revokes sessions; an invalid token gets 400
  - check: [AC-2] response time and body don't differ between known and unknown emails
  - check: [AC-5] the rate-limit middleware is applied to /auth/reset-request

## Final verification
- run: `npm test` → full suite passes
- run: `npm run build` → exits 0
- e2e: [AC-1, AC-3, AC-4] request a reset, follow the emailed link, set a new password, log in with it; reusing the link fails
- check: U3 uses U1's and U2's interfaces as defined, with no duplicated token or rate-limit logic
- check: manual: [AC-1] the reset email renders correctly in Gmail and Outlook

## Risks and open questions
- The mailer has no test double yet; U3 may need to add a small one.
- Assumes sessions are server-side and can be revoked per user (true for `src/services/sessions.ts` today).
