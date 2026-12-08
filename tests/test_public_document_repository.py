from datetime import datetime

import project.repositories.documents as documents_repository


class Cursor:
    def __init__(self):
        self.query = ""
        self.params = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def execute(self, query, params):
        self.query = query
        self.params = params

    def fetchall(self):
        return [
            (
                42,
                "agenda.pdf",
                "/uploads/agenda.pdf",
                "group-1",
                "meeting",
                "dagordning",
            )
        ]

    def fetchone(self):
        return (
            42,
            "agenda.pdf",
            "/uploads/agenda.pdf",
            "group-1",
            "meeting",
            "dagordning",
        )


class Connection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor


def test_public_document_queries_enforce_release_scope(monkeypatch):
    cursor = Cursor()
    monkeypatch.setattr(documents_repository, "get_db", lambda: Connection(cursor))
    current_time = datetime(2026, 12, 8, 18, 30)

    documents = documents_repository.fetch_public_meeting_documents(
        7, False, current_time
    )

    assert documents == [
        {
            "id": 42,
            "name": "agenda.pdf",
            "owner_id": "group-1",
            "category": "meeting",
            "type": "dagordning",
        }
    ]
    assert cursor.params == [7, False, current_time]
    assert "deadline + INTERVAL '1 day' <= %s" in cursor.query
    assert "JOIN MeetingDocuments" in cursor.query
    assert "JOIN DivisionDocuments" in cursor.query
    assert "LiberationDocuments" not in cursor.query


def test_admin_public_document_lookup_requests_its_file_path(monkeypatch):
    cursor = Cursor()
    monkeypatch.setattr(documents_repository, "get_db", lambda: Connection(cursor))
    current_time = datetime(2026, 12, 8, 18, 30)

    document = documents_repository.fetch_public_meeting_document(
        7, 42, True, current_time
    )

    assert document == {
        "id": 42,
        "name": "agenda.pdf",
        "owner_id": "group-1",
        "category": "meeting",
        "type": "dagordning",
        "file_path": "/uploads/agenda.pdf",
    }
    assert cursor.params == [7, True, current_time, 42]
