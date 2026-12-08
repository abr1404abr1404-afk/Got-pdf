#!/usr/bin/env python3
"""Opt-in integration checks for the assistant quota RPC on a disposable Supabase project.

This script never creates users, stores credentials, or calls a paid AI provider.
It sends only authenticated RPC requests to the explicitly configured test project.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from urllib.parse import urlparse

import httpx

PRODUCTION_PROJECT_REF = "ieazejttpxhhxcyqblak"
RPC_PATH = "/rest/v1/rpc/consume_assistant_daily_budget"


def configuration() -> tuple[str, str]:
    base_url = os.environ.get("SUPABASE_TEST_URL", "").strip().rstrip("/")
    anon_key = os.environ.get("SUPABASE_TEST_ANON_KEY", "").strip()
    confirm_ref = os.environ.get("SUPABASE_TEST_PROJECT_REF", "").strip()
    parsed = urlparse(base_url)
    actual_ref = (parsed.hostname or "").split(".")[0]
    if parsed.scheme != "https" or not actual_ref or not base_url:
        raise SystemExit("Set SUPABASE_TEST_URL to the HTTPS URL of a disposable test project.")
    if actual_ref == PRODUCTION_PROJECT_REF:
        raise SystemExit("Refusing to run quota integration tests against the production project.")
    if confirm_ref != actual_ref:
        raise SystemExit("SUPABASE_TEST_PROJECT_REF must exactly match the project ref in SUPABASE_TEST_URL.")
    if not anon_key:
        raise SystemExit("Set SUPABASE_TEST_ANON_KEY for the disposable test project.")
    return base_url, anon_key


async def invoke(client: httpx.AsyncClient, base_url: str, anon_key: str, token: str) -> tuple[int, str]:
    response = await client.post(
        base_url + RPC_PATH,
        headers={
            "apikey": anon_key,
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        json={},
    )
    message = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            message = str(payload.get("message", ""))
    except ValueError:
        pass
    return response.status_code, message


async def run_user_limit(base_url: str, anon_key: str) -> None:
    token = os.environ.get("SUPABASE_TEST_USER_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set SUPABASE_TEST_USER_TOKEN to a disposable authenticated test-user JWT.")
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as client:
        results = await asyncio.gather(*[
            invoke(client, base_url, anon_key, token) for _ in range(11)
        ])
    accepted = sum(status == 200 for status, _ in results)
    limited = sum(status >= 400 and "USER_LIMIT" in message for status, message in results)
    if accepted != 10 or limited != 1:
        raise SystemExit(
            f"USER_LIMIT phase failed: expected 10 accepted and 1 USER_LIMIT; got {accepted} and {limited}."
        )
    print("PASS user-limit: 10 accepted, 1 USER_LIMIT; no AI provider was called.")


async def run_global_limit(base_url: str, anon_key: str) -> None:
    raw_tokens = os.environ.get("SUPABASE_TEST_USER_TOKENS", "")
    try:
        tokens = json.loads(raw_tokens)
    except json.JSONDecodeError as exc:
        raise SystemExit("SUPABASE_TEST_USER_TOKENS must be a JSON array of six test-user JWTs.") from exc
    if not isinstance(tokens, list) or len(tokens) != 6 or any(not isinstance(t, str) or not t.strip() for t in tokens):
        raise SystemExit("Provide exactly six non-empty JWTs for six distinct disposable test accounts.")
    if len(set(tokens)) != 6:
        raise SystemExit("The six global-limit tokens must belong to distinct test accounts.")
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0)) as client:
        tasks = [
            invoke(client, base_url, anon_key, token)
            for token in tokens
            for _ in range(10)
        ]
        results = await asyncio.gather(*tasks)
    accepted = sum(status == 200 for status, _ in results)
    limited = sum(status >= 400 and "GLOBAL_LIMIT" in message for status, message in results)
    other_errors = len(results) - accepted - limited
    if accepted != 50 or limited != 10 or other_errors:
        raise SystemExit(
            "GLOBAL_LIMIT phase failed: expected 50 accepted and 10 GLOBAL_LIMIT; "
            f"got accepted={accepted}, global_limited={limited}, other_errors={other_errors}."
        )
    print("PASS global-limit: 50 accepted across six users, 10 GLOBAL_LIMIT; no AI provider was called.")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("user-limit", "global-limit"), required=True)
    args = parser.parse_args()
    base_url, anon_key = configuration()
    if args.phase == "user-limit":
        await run_user_limit(base_url, anon_key)
    else:
        await run_global_limit(base_url, anon_key)


if __name__ == "__main__":
    asyncio.run(main())
