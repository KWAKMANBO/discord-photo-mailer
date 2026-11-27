from contextlib import closing
from pathlib import Path
import sqlite3


class JobStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    message_id TEXT PRIMARY KEY NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('sending', 'sent', 'failed', 'uncertain'))
                )
            """)

    def status(self, message_id: int) -> str | None:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT status FROM jobs WHERE message_id = ?", (str(message_id),)
            ).fetchone()
        return row[0] if row else None

    def claim(self, message_id: int) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            cursor = connection.execute(
                "INSERT INTO jobs VALUES (?, 'sending') ON CONFLICT(message_id) DO NOTHING",
                (str(message_id),),
            )
            return cursor.rowcount == 1

    def finish(self, message_id: int, status: str) -> None:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "UPDATE jobs SET status = ? WHERE message_id = ? AND status = 'sending'",
                (status, str(message_id)),
            )
