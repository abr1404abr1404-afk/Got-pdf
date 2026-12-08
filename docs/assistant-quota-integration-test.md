# Assistant quota: isolated Supabase integration test

These checks exercise the real PostgREST RPC and PostgreSQL row locking. They are deliberately separate from normal CI unit tests, which mock the HTTP boundary.

The backend accepts an optional `X-User-OpenAI-Key` header for one request only. The browser UI keeps it in memory, sends it only when explicitly enabled, and clears it after the request or when the dialog closes. It is not stored in local/session storage. `ASSISTANT_DAILY_BUDGET_ENABLED` defaults to `false`; do not enable it until the migration and isolated integration phases below have passed. The quota applies only to platform-funded requests, not personal-key requests.

## Safety requirements

- Use a **dedicated disposable Supabase test project**, never the Got-pdf production project.
- The runner refuses the known production project ref `ieazejttpxhhxcyqblak` and requires an explicit matching project ref.
- Apply `supabase/migrations/202612020001_assistant_daily_budget.sql` to the disposable project first.
- Create disposable test accounts in that project and obtain their short-lived access tokens through the project's normal sign-in flow.
- Do not use ChatGPT credentials, production user sessions, production database credentials, or paid AI provider keys. The test calls only the quota RPC and never calls OpenAI.
- A project maintainer/guardian should configure the test environment and run these checks. Never paste tokens into chat, commit them, or add them to source control.

## Environment

Set these variables only in the isolated test runner:

- `SUPABASE_TEST_URL`: HTTPS URL of the disposable project.
- `SUPABASE_TEST_PROJECT_REF`: exact project ref from that URL.
- `SUPABASE_TEST_ANON_KEY`: anon/public key for the disposable project.
- For the per-user phase: `SUPABASE_TEST_USER_TOKEN`, a JWT for one disposable test account.
- For the global phase: `SUPABASE_TEST_USER_TOKENS`, a JSON array containing JWTs for six distinct disposable test accounts.

Install the already-used HTTP dependency with `python -m pip install httpx`.

## Run phases

### 1. Per-user cap

Start with a clean test project/day (no rows for the current UTC date in either quota table), then run:

```bash
python tests/integration/test_supabase_assistant_budget.py --phase user-limit
```

Expected: 10 accepted reservations and exactly one `USER_LIMIT` response from 11 concurrent requests by the same account.

### 2. Global cap and concurrency

Reset only the disposable test project's current-day counters before this phase. Then run:

```bash
python tests/integration/test_supabase_assistant_budget.py --phase global-limit
```

Expected: exactly 50 accepted reservations and 10 `GLOBAL_LIMIT` responses from 60 concurrent requests (10 per account across six accounts). No account may reserve more than its 10-request cap.

For a fresh disposable project, applying the migration and creating six new accounts is the simplest reset. If reusing the test project, an authorized project maintainer can clear only today's test counters in the Supabase SQL editor:

```sql
delete from public.assistant_daily_usage
where usage_date = (now() at time zone 'utc')::date;

delete from public.assistant_daily_totals
where usage_date = (now() at time zone 'utc')::date;
```

Run the reset only in the disposable test project. Never run it in production.

## What this proves (and does not prove)

A passing run proves the deployed test project's Auth JWT validation, PostgREST RPC permissions, daily per-user/global limits, and concurrent global serialization. It does not test paid AI-provider behavior, production deployment, or the browser UI. Keep PR #34 unmerged until the isolated run and a separate production-safe release review are complete.
