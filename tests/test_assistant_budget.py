"""Regression tests for the Supabase-backed daily assistant budget.

These tests mock the Supabase HTTP boundary; they do not consume real quota or call paid AI APIs.
"""
import ast
import os
import pathlib
import runpy
import unittest
from unittest.mock import patch

import httpx
import main


def make_request(headers=None):
    return main.Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/api/assistant/chat",
        "raw_path": b"/api/assistant/chat",
        "query_string": b"",
        "headers": [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 443),
    })


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload or {}

    def json(self):
        return self.payload


class FakeAsyncClient:
    def __init__(self, response=None, error=None):
        self.response = response or FakeResponse()
        self.error = error
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        self.calls.append({"url": url, "headers": headers, "json": json})
        if self.error:
            raise self.error
        return self.response


class FakeAuthAsyncClient:
    def __init__(self, response=None, error=None):
        self.response = response or httpx.Response(
            200,
            json={"id": "test-user"},
            request=httpx.Request("GET", "https://example.supabase.co/auth/v1/user"),
        )
        self.error = error
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, headers=None):
        self.calls.append({"url": url, "headers": headers})
        if self.error:
            raise self.error
        return self.response


class AssistantBudgetTests(unittest.IsolatedAsyncioTestCase):

    async def test_auth_validation_uses_supabase_user_endpoint(self):
        request = make_request({"authorization": "Bearer session-token"})
        fake = FakeAuthAsyncClient()
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            user_id = await main._require_ai_user(request)
        self.assertEqual(user_id, "test-user")
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(fake.calls[0]["url"], "https://example.supabase.co/auth/v1/user")
        self.assertEqual(fake.calls[0]["headers"]["Authorization"], "Bearer session-token")
        self.assertEqual(fake.calls[0]["headers"]["apikey"], "anon-test-key")

    async def test_auth_validation_rejects_invalid_supabase_session(self):
        request = make_request({"authorization": "Bearer expired-token"})
        fake = FakeAuthAsyncClient(httpx.Response(
            401,
            json={"message": "invalid token"},
            request=httpx.Request("GET", "https://example.supabase.co/auth/v1/user"),
        ))
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._require_ai_user(request)
        self.assertEqual(caught.exception.status_code, 401)

    async def test_auth_validation_fails_closed_when_supabase_is_unavailable(self):
        request = make_request({"authorization": "Bearer session-token"})
        fake = FakeAuthAsyncClient(error=httpx.ConnectError("offline"))
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._require_ai_user(request)
        self.assertEqual(caught.exception.status_code, 503)

    async def test_auth_validation_requires_supabase_configuration(self):
        request = make_request({"authorization": "Bearer session-token"})
        with (
            patch.object(main, "SUPABASE_URL", ""),
            patch.object(main, "SUPABASE_ANON_KEY", ""),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._require_ai_user(request)
        self.assertEqual(caught.exception.status_code, 503)

    def test_personal_key_is_selected_without_using_platform_key(self):
        request = make_request({"x-user-openai-key": "sk-test-personal"})
        with patch.object(main, "OPENAI_API_KEY", "platform-test-key"):
            self.assertEqual(main._assistant_api_key(request), ("sk-test-personal", "personal"))

    def test_platform_key_is_fallback_when_personal_key_absent(self):
        request = make_request()
        with patch.object(main, "OPENAI_API_KEY", "platform-test-key"):
            self.assertEqual(main._assistant_api_key(request), ("platform-test-key", "platform"))

    def test_missing_keys_fail_closed(self):
        request = make_request()
        with patch.object(main, "OPENAI_API_KEY", ""):
            with self.assertRaises(main.HTTPException) as caught:
                main._assistant_api_key(request)
        self.assertEqual(caught.exception.status_code, 503)

    def test_malformed_personal_key_is_rejected(self):
        request = make_request({"x-user-openai-key": "bad key"})
        with self.assertRaises(main.HTTPException) as caught:
            main._assistant_api_key(request)
        self.assertEqual(caught.exception.status_code, 400)

    async def test_budget_rpc_uses_bearer_token_and_empty_arguments(self):
        request = make_request({"authorization": "Bearer session-token"})
        fake = FakeAsyncClient(FakeResponse(200, True))
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            await main._guard_assistant_daily_budget(request)
        self.assertEqual(len(fake.calls), 1)
        call = fake.calls[0]
        self.assertEqual(call["url"], "https://example.supabase.co/rest/v1/rpc/consume_assistant_daily_budget")
        self.assertEqual(call["json"], {})
        self.assertEqual(call["headers"]["Authorization"], "Bearer session-token")
        self.assertEqual(call["headers"]["apikey"], "anon-test-key")

    async def test_user_limit_maps_to_429(self):
        request = make_request({"authorization": "Bearer session-token"})
        fake = FakeAsyncClient(FakeResponse(400, {"message": "USER_LIMIT"}))
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._guard_assistant_daily_budget(request)
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(caught.exception.headers.get("Retry-After"), "86400")

    async def test_global_limit_maps_to_429(self):
        request = make_request({"authorization": "Bearer session-token"})
        fake = FakeAsyncClient(FakeResponse(400, {"message": "GLOBAL_LIMIT"}))
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._guard_assistant_daily_budget(request)
        self.assertEqual(caught.exception.status_code, 429)

    async def test_unexpected_supabase_error_fails_closed(self):
        request = make_request({"authorization": "Bearer session-token"})
        fake = FakeAsyncClient(FakeResponse(500, {"message": "database unavailable"}))
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
            patch.object(main.httpx, "AsyncClient", return_value=fake),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._guard_assistant_daily_budget(request)
        self.assertEqual(caught.exception.status_code, 503)

    async def test_missing_session_fails_before_rpc(self):
        request = make_request()
        with (
            patch.object(main, "SUPABASE_URL", "https://example.supabase.co"),
            patch.object(main, "SUPABASE_ANON_KEY", "anon-test-key"),
        ):
            with self.assertRaises(main.HTTPException) as caught:
                await main._guard_assistant_daily_budget(request)
        self.assertEqual(caught.exception.status_code, 401)

    def test_daily_budget_is_only_reserved_for_platform_key_routes(self):
        tree = ast.parse(pathlib.Path("main.py").read_text(encoding="utf-8"))
        for route_name in ("assistant_chat", "assistant_extract"):
            route = next(
                node for node in tree.body
                if isinstance(node, ast.AsyncFunctionDef) and node.name == route_name
            )
            guarded = [
                node for node in ast.walk(route)
                if isinstance(node, ast.If)
                and any(
                    isinstance(condition, ast.Compare)
                    and isinstance(condition.left, ast.Name)
                    and condition.left.id == "key_source"
                    and any(isinstance(op, ast.Eq) for op in condition.ops)
                    and any(isinstance(value, ast.Constant) and value.value == "platform"
                            for value in condition.comparators)
                    for condition in ast.walk(node.test)
                )
            ]
            self.assertTrue(guarded, f"{route_name} must gate daily budget on platform key")
            self.assertTrue(
                any(
                    isinstance(node, ast.Await)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "_guard_assistant_daily_budget"
                    for node in ast.walk(guarded[0])
                ),
                f"{route_name} must reserve budget for platform key",
            )

    def test_personal_api_key_is_header_only_and_not_persisted(self):
        frontend = pathlib.Path("index.html").read_text(encoding="utf-8")
        start = frontend.index("function aiRequestHeaders")
        end = frontend.index("async function extractLocalDocumentText", start)
        key_flow = frontend[start:end]
        self.assertIn('headers["X-User-OpenAI-Key"]=key', key_flow)
        self.assertNotIn("localStorage", key_flow)
        self.assertNotIn("sessionStorage", key_flow)
        self.assertIn('function clearPersonalAiKey()', key_flow)
        self.assertRegex(key_flow, r'(?:\$\("aiPersonalKey"\)\.value=""|if\(key\)key\.value="")')

    def test_frontend_rejects_whitespace_in_personal_key(self):
        frontend = pathlib.Path("index.html").read_text(encoding="utf-8")
        self.assertIn(r"/\s/.test(key)", frontend)

    def test_isolated_integration_runner_refuses_production_project(self):
        runner = runpy.run_path("tests/integration/test_supabase_assistant_budget.py")
        with patch.dict(os.environ, {
            "SUPABASE_TEST_URL": "https://ieazejttpxhhxcyqblak.supabase.co",
            "SUPABASE_TEST_PROJECT_REF": "ieazejttpxhhxcyqblak",
            "SUPABASE_TEST_ANON_KEY": "test-only",
        }, clear=True):
            with self.assertRaises(SystemExit):
                runner["configuration"]()

    def test_isolated_integration_runner_requires_exact_project_confirmation(self):
        runner = runpy.run_path("tests/integration/test_supabase_assistant_budget.py")
        with patch.dict(os.environ, {
            "SUPABASE_TEST_URL": "https://disposable-project.supabase.co",
            "SUPABASE_TEST_PROJECT_REF": "different-project",
            "SUPABASE_TEST_ANON_KEY": "test-only",
        }, clear=True):
            with self.assertRaises(SystemExit):
                runner["configuration"]()

    def test_isolated_integration_runner_accepts_only_confirmed_test_project(self):
        runner = runpy.run_path("tests/integration/test_supabase_assistant_budget.py")
        expected = ("https://disposable-project.supabase.co", "test-only")
        with patch.dict(os.environ, {
            "SUPABASE_TEST_URL": expected[0],
            "SUPABASE_TEST_PROJECT_REF": "disposable-project",
            "SUPABASE_TEST_ANON_KEY": expected[1],
        }, clear=True):
            self.assertEqual(runner["configuration"](), expected)

    def test_sql_migration_enforces_limits_lock_and_permissions(self):
        sql = pathlib.Path(
            "supabase/migrations/202612020001_assistant_daily_budget.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("v_user_daily_limit constant integer := 10", sql)
        self.assertIn("v_global_daily_limit constant integer := 50", sql)
        self.assertIn("for update", sql.lower())
        self.assertIn("auth.uid()", sql)
        self.assertIn("revoke all on function public.consume_assistant_daily_budget() from public, anon", sql)
        self.assertIn("grant execute on function public.consume_assistant_daily_budget() to authenticated", sql)


if __name__ == "__main__":
    unittest.main()
