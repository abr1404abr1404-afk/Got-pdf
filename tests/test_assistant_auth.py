import ast
import pathlib
import unittest


SOURCE = pathlib.Path("main.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
FUNCTION = next(
    node for node in TREE.body
    if isinstance(node, ast.FunctionDef) and node.name == "_extract_bearer_token"
)


class AuthTestException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


MODULE = ast.Module(body=[FUNCTION], type_ignores=[])
ast.fix_missing_locations(MODULE)
NAMESPACE = {"HTTPException": AuthTestException}
exec(compile(MODULE, "main.py", "exec"), NAMESPACE)
extract_bearer_token = NAMESPACE["_extract_bearer_token"]


class AssistantAuthTests(unittest.TestCase):
    def test_extracts_bearer_token(self):
        self.assertEqual(extract_bearer_token("Bearer example-token"), "example-token")

    def test_bearer_scheme_is_case_insensitive(self):
        self.assertEqual(extract_bearer_token("bEaReR example-token"), "example-token")

    def test_rejects_missing_authorization(self):
        with self.assertRaises(AuthTestException) as caught:
            extract_bearer_token(None)
        self.assertEqual(caught.exception.status_code, 401)

    def test_rejects_non_bearer_authorization(self):
        with self.assertRaises(AuthTestException) as caught:
            extract_bearer_token("Basic example-token")
        self.assertEqual(caught.exception.status_code, 401)

    def test_rejects_empty_bearer_value(self):
        with self.assertRaises(AuthTestException) as caught:
            extract_bearer_token("Bearer   ")
        self.assertEqual(caught.exception.status_code, 401)

    def test_chat_and_extract_routes_require_verified_account_first(self):
        for route_name in ("assistant_chat", "assistant_extract"):
            route = next(
                node for node in TREE.body
                if isinstance(node, ast.AsyncFunctionDef) and node.name == route_name
            )
            statements = route.body[1:] if (
                route.body and isinstance(route.body[0], ast.Expr)
                and isinstance(route.body[0].value, ast.Constant)
                and isinstance(route.body[0].value.value, str)
            ) else route.body
            first = statements[0]
            self.assertIsInstance(first, ast.Expr)
            self.assertIsInstance(first.value, ast.Await)
            self.assertIsInstance(first.value.value, ast.Call)
            self.assertEqual(first.value.value.func.id, "_require_ai_user")


if __name__ == "__main__":
    unittest.main()
