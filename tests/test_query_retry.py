"""Tests for the read retry: a stale pooled connection must not surface.

Offline: a fake query object stands in for Supabase.
"""

import ssl
import unittest

import httpx

from db.queries import _read


class FakeQuery:
    """Fails `failures` times, then returns a result."""

    def __init__(self, failures=0, error=None, result="data"):
        self.failures = failures
        self.error = error or httpx.ConnectError("stale socket")
        self.result = result
        self.calls = 0

    def execute(self):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        return self.result


class ReadRetry(unittest.TestCase):
    def test_a_healthy_read_runs_once(self):
        query = FakeQuery()
        self.assertEqual(_read(query), "data")
        self.assertEqual(query.calls, 1)

    def test_one_dropped_connection_is_retried(self):
        query = FakeQuery(failures=1)
        self.assertEqual(_read(query), "data")
        self.assertEqual(query.calls, 2)

    def test_the_ssl_eof_we_actually_saw_is_retried(self):
        error = ssl.SSLError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred")
        query = FakeQuery(failures=1, error=error)
        self.assertEqual(_read(query), "data")
        self.assertEqual(query.calls, 2)

    def test_a_read_error_is_retried(self):
        query = FakeQuery(failures=1, error=httpx.ReadError("connection reset"))
        self.assertEqual(_read(query), "data")

    def test_it_gives_up_rather_than_looping(self):
        query = FakeQuery(failures=99)
        with self.assertRaises(httpx.ConnectError):
            _read(query)
        self.assertEqual(query.calls, 2)

    def test_a_rejected_query_is_raised_at_once(self):
        """A bad column is a real error: retrying would only hide it."""
        query = FakeQuery(failures=1, error=ValueError("column does not exist"))
        with self.assertRaises(ValueError):
            _read(query)
        self.assertEqual(query.calls, 1)

    def test_attempts_is_adjustable(self):
        query = FakeQuery(failures=2)
        self.assertEqual(_read(query, attempts=3), "data")
        self.assertEqual(query.calls, 3)


class WritesAreNotRetried(unittest.TestCase):
    """add_log ACCUMULATES grams, so a blind write retry could log twice."""

    def test_no_write_goes_through_the_retry(self):
        from pathlib import Path
        source = Path("db/queries.py").read_text()
        for name in ("insert_food", "upsert_food", "insert_log", "update_log",
                     "delete_log", "delete_logs_for_recipe", "add_quick_pick",
                     "remove_quick_pick"):
            body = source.split(f"def {name}(")[1].split("\ndef ")[0]
            self.assertNotIn("_read(", body, f"{name} must not retry")

    def test_every_read_does_go_through_it(self):
        from pathlib import Path
        source = Path("db/queries.py").read_text()
        for name in ("get_all_foods", "get_all_recipes", "get_recipe_with_items",
                     "get_recipes_with_items", "get_recent_logs", "get_logs_for_date",
                     "get_logs_between", "get_log", "get_quick_picks"):
            body = source.split(f"def {name}(")[1].split("\ndef ")[0]
            self.assertIn("_read(", body, f"{name} must retry")


if __name__ == "__main__":
    unittest.main()
