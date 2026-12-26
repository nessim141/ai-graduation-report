import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class SQLiteRepository:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'created',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id),
                    owner TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    document_json TEXT NOT NULL,
                    analysis_json TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS presentations (
                    presentation_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(project_id),
                    document_id TEXT NOT NULL REFERENCES documents(document_id),
                    owner TEXT NOT NULL,
                    title TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'English',
                    sections_json TEXT NOT NULL,
                    prioritization_approved INTEGER NOT NULL DEFAULT 0,
                    plan_json TEXT,
                    plan_approved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_project(self, owner: str, title: str) -> dict[str, Any]:
        project = {
            "project_id": str(uuid.uuid4()),
            "title": title.strip(),
            "status": "created",
            "created_at": self._now(),
        }
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO projects (project_id, owner, title, status, created_at) VALUES (?, ?, ?, ?, ?)",
                (project["project_id"], owner, project["title"], project["status"], project["created_at"]),
            )
        return project

    def list_projects(self, owner: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT project_id, title, status, created_at FROM projects WHERE owner = ? ORDER BY created_at DESC",
                (owner,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_project(self, project_id: str, owner: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT project_id, title, status, created_at FROM projects WHERE project_id = ? AND owner = ?",
                (project_id, owner),
            ).fetchone()
        return dict(row) if row else None

    def create_document(
        self,
        document_id: str,
        project_id: str,
        owner: str,
        filename: str,
        document: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO documents (document_id, project_id, owner, filename, document_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (document_id, project_id, owner, filename, json.dumps(document), self._now()),
            )

    def get_document(self, document_id: str, owner: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT document_id, project_id, owner, filename, document_json, analysis_json
                FROM documents WHERE document_id = ? AND owner = ?
                """,
                (document_id, owner),
            ).fetchone()
        if not row:
            return None
        return {
            "document_id": row["document_id"],
            "project_id": row["project_id"],
            "owner": row["owner"],
            "filename": row["filename"],
            "document": json.loads(row["document_json"]),
            "analysis": json.loads(row["analysis_json"]) if row["analysis_json"] else None,
        }

    def save_analysis(self, document_id: str, owner: str, analysis: dict[str, Any]) -> bool:
        with self._connect() as connection:
            result = connection.execute(
                "UPDATE documents SET analysis_json = ? WHERE document_id = ? AND owner = ?",
                (json.dumps(analysis), document_id, owner),
            )
        return result.rowcount == 1

    def create_presentation(
        self,
        presentation_id: str,
        project_id: str,
        document_id: str,
        owner: str,
        title: str,
        language: str,
        sections: list[dict[str, Any]],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO presentations (
                    presentation_id, project_id, document_id, owner, title, language,
                    sections_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    presentation_id,
                    project_id,
                    document_id,
                    owner,
                    title,
                    language,
                    json.dumps(sections),
                    self._now(),
                ),
            )

    def get_presentation(self, presentation_id: str, owner: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM presentations WHERE presentation_id = ? AND owner = ?",
                (presentation_id, owner),
            ).fetchone()
        if not row:
            return None
        return {
            "presentation_id": row["presentation_id"],
            "project_id": row["project_id"],
            "document_id": row["document_id"],
            "owner": row["owner"],
            "title": row["title"],
            "language": row["language"],
            "sections": json.loads(row["sections_json"]),
            "prioritization_approved": bool(row["prioritization_approved"]),
            "plan": json.loads(row["plan_json"]) if row["plan_json"] else None,
            "plan_approved": bool(row["plan_approved"]),
        }

    def save_presentation_sections(
        self,
        presentation_id: str,
        owner: str,
        sections: list[dict[str, Any]],
        approved: bool | None = None,
    ) -> bool:
        with self._connect() as connection:
            if approved is None:
                result = connection.execute(
                    """
                    UPDATE presentations
                    SET sections_json = ?, prioritization_approved = 0, plan_json = NULL, plan_approved = 0
                    WHERE presentation_id = ? AND owner = ?
                    """,
                    (json.dumps(sections), presentation_id, owner),
                )
            else:
                result = connection.execute(
                    """
                    UPDATE presentations SET sections_json = ?, prioritization_approved = ?
                    WHERE presentation_id = ? AND owner = ?
                    """,
                    (json.dumps(sections), int(approved), presentation_id, owner),
                )
        return result.rowcount == 1

    def save_presentation_plan(
        self,
        presentation_id: str,
        owner: str,
        plan: dict[str, Any],
        approved: bool | None = None,
    ) -> bool:
        with self._connect() as connection:
            if approved is None:
                result = connection.execute(
                    """
                    UPDATE presentations SET plan_json = ?, plan_approved = 0
                    WHERE presentation_id = ? AND owner = ?
                    """,
                    (json.dumps(plan), presentation_id, owner),
                )
            else:
                result = connection.execute(
                    """
                    UPDATE presentations SET plan_json = ?, plan_approved = ?
                    WHERE presentation_id = ? AND owner = ?
                    """,
                    (json.dumps(plan), int(approved), presentation_id, owner),
                )
        return result.rowcount == 1
