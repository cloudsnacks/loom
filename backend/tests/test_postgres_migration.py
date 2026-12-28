"""A column is added on Postgres without waiting long for the table's lock."""

import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError

from app import db


def _refused(sqlstate: str) -> OperationalError:
    return OperationalError("ALTER TABLE t", {}, type("Refused", (Exception,), {"sqlstate": sqlstate})())


@patch("app.db.time.sleep")
class TestAlterPostgres(unittest.TestCase):
    def _engine(self, *outcomes: object) -> MagicMock:
        engine = MagicMock()
        execute = engine.begin.return_value.__enter__.return_value.execute
        engine.begin.return_value.__exit__.return_value = False
        execute.side_effect = [x for outcome in outcomes for x in (None, outcome)]
        return engine

    def test_tries_again_while_the_table_is_in_use(self, _sleep: MagicMock) -> None:
        engine = self._engine(_refused("55P03"), _refused("55P03"), None)
        db._alter_postgres(engine, "ALTER TABLE t ADD COLUMN c TEXT")
        self.assertEqual(engine.begin.call_count, 3)
        execute = engine.begin.return_value.__enter__.return_value.execute
        self.assertIn("lock_timeout", str(execute.call_args_list[0].args[0]))

    def test_another_error_is_raised_at_once(self, _sleep: MagicMock) -> None:
        engine = self._engine(_refused("42601"))
        with self.assertRaises(OperationalError):
            db._alter_postgres(engine, "ALTER TABLE t ADD COLUMN c TEXT")
        self.assertEqual(engine.begin.call_count, 1)

    def test_gives_up_in_the_end(self, _sleep: MagicMock) -> None:
        engine = self._engine(*[_refused("55P03")] * db._ALTER_ATTEMPTS)
        with self.assertRaises(OperationalError):
            db._alter_postgres(engine, "ALTER TABLE t ADD COLUMN c TEXT")
