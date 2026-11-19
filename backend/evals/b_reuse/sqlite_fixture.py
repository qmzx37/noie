"""Existing RAM fixture adapter; not a PostgreSQL transaction substitute."""
from sqlalchemy import text
from sqlalchemy.orm import Session


class SQLiteSession(Session):
    def execute(self, statement, *args, **kwargs):
        if str(statement) == 'SET TRANSACTION READ ONLY':
            # PostgreSQL-only statement; all underlying policy/source queries remain real SQLite SQL.
            return super().execute(text('SELECT 1'))
        return super().execute(statement, *args, **kwargs)
