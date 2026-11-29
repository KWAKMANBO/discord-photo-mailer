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
            connection.execute("""
                CREATE TABLE IF NOT EXISTS recipients (
                    guild_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    email TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)

    def recipient(self, guild_id: int, user_id: int) -> str | None:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT email FROM recipients WHERE guild_id = ? AND user_id = ?",
                (str(guild_id), str(user_id)),
            ).fetchone()
        return row[0] if row else None

    def register_recipient(self, guild_id: int, user_id: int, email: str) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            cursor = connection.execute(
                """
                INSERT INTO recipients (guild_id, user_id, email) VALUES (?, ?, ?)
                ON CONFLICT (guild_id, user_id) DO NOTHING
                """,
                (str(guild_id), str(user_id), email),
            )
            return cursor.rowcount == 1

    def change_recipient(self, guild_id: int, user_id: int, email: str) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            cursor = connection.execute(
                "UPDATE recipients SET email = ? WHERE guild_id = ? AND user_id = ?",
                (email, str(guild_id), str(user_id)),
            )
            return cursor.rowcount == 1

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
