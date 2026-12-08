import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from flask import Flask

from project.auth import auth as auth_blueprint
from project import main as main_module
import project.documents as documents_module
from project.documents import documents as documents_blueprint
from project.domain.documents import DuplicateDocumentError
from project.domain.meetings import LP, Meeting, StudyPeriod
from project.i18n import t
from project.liberation_admin import bp as liberation_admin_blueprint
import project.meeting_admin as meeting_admin_module
from project.meeting_admin import meeting_admin as meeting_admin_blueprint
from project.mail import mail as mail_blueprint


@pytest.fixture
def client():
    app = Flask(
        __name__,
        template_folder=str(Path(main_module.__file__).parent / "templates"),
    )
    app.config.update(
        SECRET_KEY="test",
        TESTING=True,
        MAX_CONTENT_LENGTH=16_000_000,
    )
    app.register_blueprint(auth_blueprint)
    app.register_blueprint(main_module.main)
    app.register_blueprint(documents_blueprint)
    app.register_blueprint(meeting_admin_blueprint)
    app.register_blueprint(liberation_admin_blueprint)
    app.register_blueprint(mail_blueprint)
    app.jinja_env.globals["t"] = t

    client = app.test_client()
    with client.session_transaction() as session:
        session["authenticated"] = True
        session["user"] = {
            "id": "member-1",
            "groups": [
                {"id": "committee-1", "name": "committee", "prettyName": "Committee"}
            ],
            "alumni": [],
        }
    return client


@pytest.fixture
def meeting():
    return Meeting(
        id=7,
        date=date(2026, 12, 1),
        study_period=StudyPeriod(id=1, year=2026, lp=LP.LP2),
    )


def _mock_upload_form_dependencies(monkeypatch):
    monkeypatch.setattr(documents_module, "get_document_requires", lambda meeting_id: {})
    monkeypatch.setattr(documents_module, "get_liberation_requires", lambda: [])


def _valid_upload_data(**fields):
    return {
        "file": (BytesIO(b"%PDF-1.7 test document"), "document.pdf"),
        "meeting_id": "7",
        "owner_id": "committee-1",
        "document_type": "meeting",
        "meeting_document_subtype": "motion",
        **fields,
    }


def test_document_page_fetches_only_the_selected_meeting_documents(
    client, meeting, monkeypatch
):
    latest = replace(meeting, id=8, date=date(2026, 12, 8))
    monkeypatch.setattr(
        documents_module, "fetch_meetings", lambda: [latest, meeting]
    )
    fetched = []

    def fetch_documents(meeting_id, user_id, group_ids):
        fetched.append((meeting_id, user_id, group_ids))
        return {}

    monkeypatch.setattr(
        documents_module, "fetch_documents_for_meeting", fetch_documents
    )

    response = client.get("/documents?meeting_id=7")

    assert response.status_code == 200
    assert fetched == [(7, "member-1", ["committee-1"])]


def test_document_page_defaults_to_the_latest_meeting(client, meeting, monkeypatch):
    older = replace(meeting, id=6, date=date(2026, 11, 1))
    latest = replace(meeting, id=8, date=date(2026, 12, 8))
    monkeypatch.setattr(
        documents_module, "fetch_meetings", lambda: [older, latest]
    )
    fetched = []
    monkeypatch.setattr(
        documents_module,
        "fetch_documents_for_meeting",
        lambda meeting_id, user_id, group_ids: fetched.append(meeting_id) or {},
    )

    response = client.get("/documents")

    assert response.status_code == 200
    assert fetched == [8]
    assert re.search(rb'<option value="8"\s+selected>', response.data)


@pytest.mark.parametrize("meeting_id", ["999", "not-an-id"])
def test_document_page_ignores_an_invalid_meeting_id(
    client, meeting, monkeypatch, meeting_id
):
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    def unexpected_document_fetch(*args):
        pytest.fail("Documents must not be fetched for an unknown meeting")

    monkeypatch.setattr(
        documents_module, "fetch_documents_for_meeting", unexpected_document_fetch
    )

    response = client.get(f"/documents?meeting_id={meeting_id}")

    assert response.status_code == 200
    assert b"Selected Meeting:" not in response.data


def test_document_page_handles_no_meetings(client, monkeypatch):
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [])
    monkeypatch.setattr(
        documents_module,
        "fetch_documents_for_meeting",
        lambda *args: pytest.fail("Documents must not be fetched without meetings"),
    )

    response = client.get("/documents")

    assert response.status_code == 200
    assert b"No meetings are available." in response.data


def test_upload_page_defaults_to_the_latest_meeting(client, meeting, monkeypatch):
    _mock_upload_form_dependencies(monkeypatch)
    latest = replace(meeting, id=8, date=date(2026, 12, 8))
    monkeypatch.setattr(
        documents_module, "fetch_meetings", lambda: [meeting, latest]
    )

    response = client.get("/documents/upload")

    assert response.status_code == 200
    assert b'name="meeting_id" value="8"' in response.data


def test_meeting_admin_defaults_to_the_latest_meeting(client, meeting, monkeypatch):
    older = replace(meeting, id=6, date=date(2026, 11, 1))
    latest = replace(meeting, id=8, date=date(2026, 12, 8))
    monkeypatch.setattr(
        meeting_admin_module, "fetch_meetings", lambda: [older, latest]
    )
    with client.session_transaction() as session:
        session["user"] = {
            "id": "admin-1",
            "groups": [
                {"id": "admin-1", "name": "motespresidit", "prettyName": "Admin"}
            ],
            "alumni": [],
        }

    response = client.get("/admin")

    assert response.status_code == 200
    assert re.search(rb'<option value="8"\s+selected>', response.data)


def test_upload_rejects_an_owner_outside_the_users_groups(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    def unexpected_upload(*args, **kwargs):
        pytest.fail("An unauthorized owner must not be able to upload")

    monkeypatch.setattr(documents_module, "upload_document", unexpected_upload)

    response = client.post(
        "/documents/upload",
        data=_valid_upload_data(owner_id="another-committee"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200


def test_upload_rejects_a_forged_meeting_id(client, meeting, monkeypatch):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    def unexpected_upload(*args, **kwargs):
        pytest.fail("An unknown meeting must not be used for an upload")

    monkeypatch.setattr(documents_module, "upload_document", unexpected_upload)

    response = client.post(
        "/documents/upload",
        data=_valid_upload_data(meeting_id="999"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200


def test_upload_enforces_deadline_on_the_server_for_non_admins(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    expired_meeting = replace(meeting, deadline=datetime.now() - timedelta(days=1))
    monkeypatch.setattr(
        documents_module, "fetch_meetings", lambda: [expired_meeting]
    )

    def unexpected_upload(*args, **kwargs):
        pytest.fail("A non-admin upload after the deadline must be rejected")

    monkeypatch.setattr(documents_module, "upload_document", unexpected_upload)

    response = client.post(
        "/documents/upload",
        data=_valid_upload_data(),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200


def test_duplicate_upload_is_reported_without_succeeding(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []

    def duplicate_upload(*args, **kwargs):
        uploads.append((args, kwargs))
        raise DuplicateDocumentError()

    monkeypatch.setattr(documents_module, "upload_document", duplicate_upload)

    response = client.post(
        "/documents/upload",
        data=_valid_upload_data(),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert len(uploads) == 1
    assert b"This exact file has already been uploaded." in response.data


def test_upload_cannot_replace_a_different_existing_document(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module, "find_existing_document", lambda *args: 42
    )

    def unexpected_replace(*args, **kwargs):
        pytest.fail("A replacement ID must match the document in that category")

    monkeypatch.setattr(documents_module, "replace_document", unexpected_replace)

    response = client.post(
        "/documents/upload",
        data=_valid_upload_data(replace_document_id="99"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"Document not found, or you do not have permission" in response.data


def test_download_scopes_lookup_to_the_signed_in_users_owners(
    client, monkeypatch
):
    lookups = []

    def fetch_document(document_id, allowed_owner_ids):
        lookups.append((document_id, allowed_owner_ids))
        return None

    monkeypatch.setattr(documents_module, "fetch_document_by_id", fetch_document)

    response = client.get("/documents/download/42")

    assert response.status_code == 404
    assert lookups == [(42, ["member-1", "committee-1"])]


def test_document_routes_require_login(client):
    with client.session_transaction() as session:
        session.pop("authenticated")
        session.pop("user")

    response = client.get("/documents")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_routes_are_registered_under_their_concern_blueprints(client):
    endpoints = client.application.view_functions

    assert "documents.doc" in endpoints
    assert "meeting_admin.admin" in endpoints
    assert "liberation_admin.liberation_admin" in endpoints
