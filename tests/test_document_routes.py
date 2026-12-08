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
import project.meeting_admin as meeting_admin_module
import project.public as public_module
from project.documents import documents as documents_blueprint
from project.domain.documents import DocumentType, DuplicateDocumentError
from project.domain.meetings import LP, Meeting, StudyPeriod
from project.i18n import t
from project.liberation_admin import bp as liberation_admin_blueprint
from project.meeting_admin import meeting_admin as meeting_admin_blueprint
from project.mail import mail as mail_blueprint
from project.public import public as public_blueprint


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
    app.register_blueprint(public_blueprint)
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


def _set_admin_user(client, group_name="motespresidit"):
    with client.session_transaction() as session:
        session["user"] = {
            "id": "admin-1",
            "groups": [
                {"id": "admin-group", "name": group_name, "prettyName": "Admin"}
            ],
            "alumni": [],
        }
        session["admin"] = group_name in {"motespresidit", "styrit"}


@pytest.fixture
def meeting():
    return Meeting(
        id=7,
        date=date(2026, 12, 1),
        study_period=StudyPeriod(id=1, year=2026, lp=LP.LP2),
    )


def _mock_upload_form_dependencies(monkeypatch):
    monkeypatch.setattr(
        documents_module,
        "get_document_requires",
        lambda meeting_id: {"committee-1": ["budget"]},
    )
    monkeypatch.setattr(documents_module, "get_liberation_requires", lambda: [])
    monkeypatch.setattr(
        documents_module,
        "get_groups",
        lambda: [
            ("committee-1", "committee", "Committee"),
            ("styrit-group", "styrit", "styrIT"),
        ],
    )
    monkeypatch.setattr(
        documents_module, "fetch_documents_for_meeting", lambda *args: {}
    )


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

    response = client.get("/documents/upload/division")

    assert response.status_code == 200
    assert b'name="meeting_id" value="8"' in response.data


def test_upload_page_only_shows_the_selected_document_workflow(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    response = client.get("/documents/upload/division")

    assert response.status_code == 200
    assert b'value="division"' in response.data
    assert b"division_document_subtype" in response.data
    assert b"meeting_document_subtype" not in response.data
    assert b"liberation_group_name" not in response.data


def test_division_upload_page_shows_required_and_submitted_documents(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "get_document_requires",
        lambda meeting_id: {"committee-1": ["budget", "verksamhetsplan"]},
    )
    fetched = []

    def fetch_uploaded(meeting_id, user_id, group_ids):
        fetched.append((meeting_id, user_id, group_ids))
        return {"committee-1": [{"id": 41, "name": "budget.pdf", "type": "budget"}]}

    monkeypatch.setattr(
        documents_module, "fetch_documents_for_meeting", fetch_uploaded
    )

    response = client.get("/documents/upload/division")

    assert response.status_code == 200
    assert fetched == [(7, "member-1", ["committee-1"])]
    assert b"data-requirement-title=" in response.data
    assert b"data-uploaded=" in response.data
    assert b"verksamhetsplan" in response.data


def test_liberation_upload_does_not_require_a_meeting(
    client, monkeypatch
):
    with client.session_transaction() as session:
        user = session["user"]
        user["alumni"] = [{"name": "digit25"}]
        session["user"] = user
    monkeypatch.setattr(
        documents_module,
        "fetch_meetings",
        lambda: pytest.fail("Liberation uploads are not tied to meetings"),
    )
    monkeypatch.setattr(
        documents_module,
        "get_liberation_requires",
        lambda: [
            {
                "group_name": "digit25",
                "group_pretty_name": "digIT 25",
                "super_group_id": "committee-1",
            }
        ],
    )

    response = client.get("/documents/upload/liberation")

    assert response.status_code == 200
    assert b"digIT 25" in response.data
    assert b"meetingSelect" not in response.data
    assert b'name="owner_id"' not in response.data


def test_motespres_upload_choices_include_liberation_without_alumni(
    client,
):
    _set_admin_user(client, "motespresidit")

    response = client.get("/documents/upload")

    assert response.status_code == 200
    assert b"Submit liberation documents" in response.data


def test_liberation_upload_uses_the_eligible_group_without_an_owner_field(
    client, monkeypatch
):
    with client.session_transaction() as session:
        user = session["user"]
        user["alumni"] = [{"name": "digit25"}]
        session["user"] = user
    monkeypatch.setattr(
        documents_module,
        "fetch_meetings",
        lambda: pytest.fail("Liberation uploads are not tied to meetings"),
    )
    monkeypatch.setattr(
        documents_module,
        "get_liberation_requires",
        lambda: [
            {
                "group_name": "digit25",
                "group_pretty_name": "digIT 25",
                "super_group_id": "committee-1",
            }
        ],
    )
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/liberation",
        data={
            "file": (BytesIO(b"%PDF-1.7 test document"), "document.pdf"),
            "document_type": "liberation",
            "liberation_group_name": "digit25",
            "liberation_document_subtype": "verksamhetsberattelse",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/documents/upload")
    args, _ = uploads[0]
    assert args[2]._id == "committee-1"
    assert args[3] is None
    assert args[4].value == "liberation"


def test_motespres_can_upload_for_any_configured_liberation_requirement(
    client, monkeypatch
):
    _set_admin_user(client, "motespresidit")
    requirements = [
        {
            "group_name": "digit25",
            "group_pretty_name": "digIT 25",
            "super_group_id": "committee-1",
        },
        {
            "group_name": "styrit25",
            "group_pretty_name": "styrIT 25",
            "super_group_id": "styrit-group",
        },
    ]
    monkeypatch.setattr(
        documents_module, "get_liberation_requires", lambda: requirements
    )
    monkeypatch.setattr(
        documents_module,
        "fetch_meetings",
        lambda: pytest.fail("Liberation uploads are not tied to meetings"),
    )

    form_response = client.get("/documents/upload/liberation")
    assert form_response.status_code == 200
    assert b"digIT 25" in form_response.data
    assert b"styrIT 25" in form_response.data

    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )
    response = client.post(
        "/documents/upload/liberation",
        data={
            "file": (BytesIO(b"%PDF-1.7 test document"), "document.pdf"),
            "document_type": "liberation",
            "liberation_group_name": "styrit25",
            "liberation_document_subtype": "verksamhetsberattelse",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert uploads[0][0][2]._id == "styrit-group"
    assert uploads[0][0][3] is None


def test_motespres_liberation_override_does_not_bypass_configured_requirements(
    client, monkeypatch
):
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(
        documents_module,
        "get_liberation_requires",
        lambda: [
            {
                "group_name": "digit25",
                "group_pretty_name": "digIT 25",
                "super_group_id": "committee-1",
            }
        ],
    )
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: pytest.fail("Requirement must be configured"),
    )

    response = client.post(
        "/documents/upload/liberation",
        data={
            "file": (BytesIO(b"%PDF-1.7 test document"), "document.pdf"),
            "document_type": "liberation",
            "liberation_group_name": "not-configured",
            "liberation_document_subtype": "verksamhetsberattelse",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"not eligible to upload for the selected committee year" in response.data


def test_upload_mode_cannot_be_changed_in_the_submitted_form(
    client, meeting, monkeypatch
):
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    response = client.post(
        "/documents/upload/division",
        data=_valid_upload_data(document_type="meeting"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 400


def test_division_upload_returns_to_progress_for_the_selected_meeting(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append(args),
    )

    response = client.post(
        "/documents/upload/division",
        data={
            "file": (BytesIO(b"%PDF-1.7 section report"), "report.pdf"),
            "meeting_id": "7",
            "owner_id": "committee-1",
            "document_type": "division",
            "division_document_subtype": "budget",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith(
        "/documents/upload/division?meeting_id=7"
    )
    assert uploads[0][4] == DocumentType.DIVISION


def test_motespres_division_form_excludes_societies_and_unrequired_groups(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(
        documents_module,
        "get_document_requires",
        lambda meeting_id: {
            "committee-1": ["budget"],
            "committee-2": ["budget"],
            "society-8bit": ["budget"],
        },
    )
    monkeypatch.setattr(
        documents_module,
        "get_groups",
        lambda: [
            ("committee-1", "committee", "Committee 1"),
            ("committee-2", "committee", "Committee 2"),
            ("committee-3", "committee", "Committee 3"),
        ],
    )
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    fetched = []

    def fetch_documents(meeting_id, user_id, group_ids):
        fetched.append((meeting_id, user_id, group_ids))
        return {"committee-2": [{"type": "budget"}]}

    monkeypatch.setattr(
        documents_module, "fetch_documents_for_meeting", fetch_documents
    )

    response = client.get("/documents/upload/division")

    assert response.status_code == 200
    assert b'value="committee-1"' in response.data
    assert b'value="committee-2"' in response.data
    assert b'value="society-8bit"' not in response.data
    assert b'value="committee-3"' not in response.data
    assert fetched == [
        (7, "admin-1", ["committee-1", "committee-2"])
    ]


@pytest.mark.parametrize(
    ("group", "owner_id", "allowed"),
    [
        ("member", "committee-1", True),
        ("member", "committee-2", False),
        ("motespresidit", "committee-2", True),
        ("motespresidit", "society-8bit", False),
    ],
)
def test_division_upload_owner_must_be_a_member_or_required_committee(
    client, meeting, monkeypatch, group, owner_id, allowed
):
    _mock_upload_form_dependencies(monkeypatch)
    if group == "motespresidit":
        _set_admin_user(client, group)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "get_document_requires",
        lambda meeting_id: {
            "committee-1": ["budget"],
            "committee-2": ["budget"],
            "society-8bit": ["budget"],
        },
    )
    monkeypatch.setattr(
        documents_module,
        "get_groups",
        lambda: [
            ("committee-1", "committee", "Committee 1"),
            ("committee-2", "committee", "Committee 2"),
        ],
    )
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/division",
        data=_valid_upload_data(
            owner_id=owner_id,
            document_type="division",
            division_document_subtype="budget",
        ),
        content_type="multipart/form-data",
    )

    if allowed:
        assert response.status_code == 302
        assert len(uploads) == 1
        assert uploads[0][0][2]._id == owner_id
    else:
        assert response.status_code == 200
        assert b"This group is not eligible" in response.data
        assert uploads == []


def test_upload_choices_separate_document_tasks(client):
    response = client.get("/documents/upload")

    assert response.status_code == 200
    assert b"/documents/upload/division" in response.data
    assert b"/documents/upload/meeting" in response.data


def test_meeting_upload_form_hides_role_restricted_types_from_members(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    response = client.get("/documents/upload/meeting")

    assert response.status_code == 200
    for subtype in ("proposition", "dagordning", "nomineringar", "minutes"):
        assert f'<option value="{subtype}">'.encode() not in response.data
    assert b'<option value="interpellation">' in response.data


def test_styrit_meeting_upload_form_shows_proposition_with_styrit_owner(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "styrit")
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    response = client.get("/documents/upload/meeting")

    assert response.status_code == 200
    assert b'<option value="proposition">' in response.data
    assert b'<option value="admin-group" data-group-name="styrit">' in response.data
    for subtype in ("dagordning", "nomineringar", "minutes"):
        assert f'<option value="{subtype}">'.encode() not in response.data


def test_motespres_meeting_upload_form_offers_styrit_as_proposition_owner(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    response = client.get("/documents/upload/meeting")

    assert response.status_code == 200
    assert b'<option value="proposition">' in response.data
    assert b'<option value="styrit-group" data-group-name="styrit">' in response.data
    for subtype in ("dagordning", "nomineringar", "minutes"):
        assert f'<option value="{subtype}">'.encode() in response.data


def test_valleb_meeting_form_only_shows_role_owned_nominations(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "valleb")
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    response = client.get("/documents/upload/meeting")

    assert response.status_code == 200
    assert b'<option value="nomineringar">' in response.data
    for subtype in ("dagordning", "minutes", "proposition"):
        assert f'<option value="{subtype}">'.encode() not in response.data


def test_homepage_is_a_task_hub_for_signed_in_users(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b"View meeting documents" in response.data
    assert b"Submit documents" in response.data
    assert response.data.count(b'href="/documents/upload"') == 1
    assert b'href="/documents/upload/division"' not in response.data
    assert b'href="/documents/upload/liberation"' not in response.data
    assert b"View my uploads" in response.data
    assert b"Submit a motion" not in response.data


def test_homepage_shows_administration_only_for_admin_page_groups(client):
    for group in ("motespresidit", "styrit"):
        _set_admin_user(client, group)
        response = client.get("/")
        assert response.status_code == 200
        assert b'href="/admin/pages"' in response.data

    _set_admin_user(client, "revisit")
    response = client.get("/")
    assert response.status_code == 200
    assert b'href="/admin/pages"' not in response.data


def test_admin_header_shortcuts_are_visible_only_to_admin_page_groups(client):
    for group in ("motespresidit", "styrit"):
        _set_admin_user(client, group)
        response = client.get("/profile")
        assert response.status_code == 200
        assert b'href="/admin/pages"' in response.data
        assert b"Admin pages" in response.data

    _set_admin_user(client, "revisit")
    response = client.get("/profile")
    assert response.status_code == 200
    assert b'href="/admin/pages"' not in response.data


def test_admin_pages_route_lists_available_admin_pages(client):
    _set_admin_user(client, "motespresidit")

    response = client.get("/admin/pages")

    assert response.status_code == 200
    assert b"Meeting administration" in response.data
    assert b"Liberation administration" in response.data


def test_anonymous_homepage_links_to_public_documents_and_login(client):
    with client.session_transaction() as session:
        session.clear()

    response = client.get("/")

    assert response.status_code == 200
    assert b"View meeting documents" in response.data
    assert b"Login" in response.data
    assert b"Submit documents" not in response.data


def test_login_returns_authenticated_users_to_the_task_hub(client):
    response = client.get("/login")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")


def test_upload_conflict_check_route_is_not_captured_as_an_upload_mode(
    client, monkeypatch
):
    monkeypatch.setattr(
        documents_module, "find_existing_document", lambda *args: None
    )

    response = client.post(
        "/documents/upload/check",
        data={
            "document_type": "meeting",
            "meeting_document_subtype": "motion",
            "owner_id": "committee-1",
            "meeting_id": "7",
        },
    )

    assert response.status_code == 200
    assert response.json == {"conflict": False, "document_id": None}


def test_meeting_admin_defaults_to_the_latest_meeting(client, meeting, monkeypatch):
    older = replace(meeting, id=6, date=date(2026, 11, 1))
    latest = replace(meeting, id=8, date=date(2026, 12, 8))
    monkeypatch.setattr(
        meeting_admin_module, "fetch_meetings", lambda: [older, latest]
    )
    _set_admin_user(client)

    response = client.get("/admin")

    assert response.status_code == 200
    assert re.search(rb'<option value="8"\s+selected>', response.data)


def test_meeting_deadline_cannot_be_cleared(client, meeting, monkeypatch):
    _set_admin_user(client)
    monkeypatch.setattr(meeting_admin_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        meeting_admin_module,
        "get_meeting_form_data",
        lambda: {"groups": [], "division_doc_types": []},
    )
    monkeypatch.setattr(
        meeting_admin_module,
        "update_meeting_deadline",
        lambda *args: pytest.fail("A meeting deadline cannot be cleared"),
    )

    response = client.post("/admin/manage-meeting/7", data={"deadline": ""})

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/manage-meeting/7")


def test_public_meeting_overview_lists_meeting_and_division_documents(
    client, meeting, monkeypatch
):
    meeting = replace(meeting, deadline=datetime.now() - timedelta(days=2))
    documents = [
        {
            "id": 31,
            "name": "agenda.pdf",
            "owner_id": "member-1",
            "category": "meeting",
            "type": "dagordning",
        },
        {
            "id": 32,
            "name": "report.pdf",
            "owner_id": "division-1",
            "category": "division",
            "type": "kvartal verksamhetsrapport",
        },
    ]
    monkeypatch.setattr(public_module, "fetch_meetings", lambda: [meeting])
    fetched = []

    def fetch_documents(meeting_id, admin, current_time):
        fetched.append((meeting_id, admin))
        return documents

    monkeypatch.setattr(
        public_module, "fetch_public_meeting_documents", fetch_documents
    )
    monkeypatch.setattr(
        public_module,
        "get_groups",
        lambda: [("division-1", "division", "Division One")],
    )

    response = client.get("/meetings")

    assert response.status_code == 200
    assert fetched == [(meeting.id, False)]
    assert b"agenda.pdf" in response.data
    assert b"report.pdf" in response.data
    assert b"Division One" in response.data


def test_public_meeting_overview_works_anonymously_without_meetings(
    client, monkeypatch
):
    with client.session_transaction() as session:
        session.clear()
    monkeypatch.setattr(public_module, "fetch_meetings", lambda: [])
    monkeypatch.setattr(
        public_module,
        "fetch_public_meeting_documents",
        lambda *args: pytest.fail("No meeting query should run without meetings"),
    )

    response = client.get("/meetings")

    assert response.status_code == 200
    assert b"No meetings are available." in response.data


def test_public_meeting_overview_hides_documents_until_release(
    client, meeting, monkeypatch
):
    meeting = replace(meeting, deadline=datetime.now() + timedelta(days=1))
    monkeypatch.setattr(public_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        public_module, "fetch_public_meeting_documents", lambda *args: []
    )

    response = client.get("/meetings")

    assert response.status_code == 200
    assert b"Documents will be public from" in response.data


def test_public_meeting_without_deadline_keeps_documents_private(
    client, meeting, monkeypatch
):
    monkeypatch.setattr(public_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        public_module, "fetch_public_meeting_documents", lambda *args: []
    )

    response = client.get("/meetings")

    assert response.status_code == 200
    assert b"Documents are not public because this meeting has no deadline." in response.data


@pytest.mark.parametrize("admin_group", ["motespresidit", "styrit", "revisit"])
def test_admin_can_view_documents_before_the_release_time(
    client, meeting, monkeypatch, admin_group
):
    meeting = replace(meeting, deadline=datetime.now() + timedelta(days=1))
    _set_admin_user(client, admin_group)
    monkeypatch.setattr(public_module, "fetch_meetings", lambda: [meeting])
    fetched = []

    def fetch_documents(meeting_id, admin, current_time):
        fetched.append(admin)
        return [
            {
                "id": 41,
                "name": "minutes.pdf",
                "owner_id": "admin-group",
                "category": "meeting",
                "type": "minutes",
            }
        ]

    monkeypatch.setattr(
        public_module, "fetch_public_meeting_documents", fetch_documents
    )

    response = client.get("/meetings")

    assert response.status_code == 200
    assert fetched == [True]
    assert b"minutes.pdf" in response.data


@pytest.mark.parametrize("admin_group", ["motespresidit", "styrit"])
def test_admin_page_groups_can_open_meeting_admin(
    client, monkeypatch, admin_group
):
    _set_admin_user(client, admin_group)
    monkeypatch.setattr(meeting_admin_module, "fetch_meetings", lambda: [])

    response = client.get("/admin")

    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/admin", "/admin/liberation", "/admin/pages"])
def test_revisit_cannot_open_admin_pages(client, path):
    _set_admin_user(client, "revisit")

    response = client.get(path)

    assert response.status_code == 401


def test_public_document_download_respects_repository_visibility(
    client, monkeypatch
):
    with client.session_transaction() as session:
        session.clear()
    checks = []

    def denied_document(meeting_id, document_id, admin, current_time):
        checks.append((meeting_id, document_id, admin))
        return None

    monkeypatch.setattr(
        public_module, "fetch_public_meeting_document", denied_document
    )

    response = client.get("/meetings/7/documents/44")

    assert response.status_code == 404
    assert checks == [(7, 44, False)]


def test_public_document_download_serves_visible_file(client, tmp_path, monkeypatch):
    file_path = tmp_path / "agenda.pdf"
    file_path.write_bytes(b"%PDF-1.7 test")
    monkeypatch.setattr(
        public_module,
        "fetch_public_meeting_document",
        lambda *args: {
            "id": 44,
            "name": "agenda.pdf",
            "file_path": str(file_path),
        },
    )

    response = client.get("/meetings/7/documents/44")

    assert response.status_code == 200
    assert response.data == b"%PDF-1.7 test"


def test_upload_rejects_an_owner_outside_the_users_groups(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    def unexpected_upload(*args, **kwargs):
        pytest.fail("An unauthorized owner must not be able to upload")

    monkeypatch.setattr(documents_module, "upload_document", unexpected_upload)

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(owner_id="another-committee"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200


def test_non_admin_cannot_upload_minutes(client, meeting, monkeypatch):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: pytest.fail("Minutes uploads require an admin"),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(meeting_document_subtype="minutes"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"Only motespresidit may upload meeting minutes." in response.data


@pytest.mark.parametrize("admin_group", ["motespresidit"])
def test_only_motespresidit_can_upload_minutes(
    client, meeting, monkeypatch, admin_group
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, admin_group)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id="admin-group", meeting_document_subtype="minutes"
        ),
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert uploads[0][0][5] == "minutes"


@pytest.mark.parametrize(
    ("group", "subtype", "allowed"),
    [
        ("motespresidit", "dagordning", True),
        ("styrit", "dagordning", False),
        ("motespresidit", "nomineringar", True),
        ("valleb", "nomineringar", True),
        ("styrit", "nomineringar", False),
        ("motespresidit", "minutes", True),
        ("styrit", "minutes", False),
        ("revisit", "minutes", False),
    ],
)
def test_restricted_meeting_uploads_follow_role_policy(
    client, meeting, monkeypatch, group, subtype, allowed
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, group)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id="admin-group", meeting_document_subtype=subtype
        ),
        content_type="multipart/form-data",
    )

    if allowed:
        assert response.status_code == 302
        assert uploads[0][0][2]._id == "admin-group"
        assert uploads[0][0][5] == subtype
    else:
        assert response.status_code == 200
        assert uploads == []


def test_motespres_cannot_upload_agenda_as_another_group(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "motespresidit")
    with client.session_transaction() as session:
        session["user"]["groups"].append(
            {"id": "committee-1", "name": "committee", "prettyName": "Committee"}
        )
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: pytest.fail("Agendas must be owned by motespresidit"),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id="committee-1", meeting_document_subtype="dagordning"
        ),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"Agendas must be uploaded as motespresidit." in response.data


def test_upload_rejects_a_forged_meeting_id(client, meeting, monkeypatch):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])

    def unexpected_upload(*args, **kwargs):
        pytest.fail("An unknown meeting must not be used for an upload")

    monkeypatch.setattr(documents_module, "upload_document", unexpected_upload)

    response = client.post(
        "/documents/upload/meeting",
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
        "/documents/upload/meeting",
        data=_valid_upload_data(),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("group", "can_upload_late"),
    [
        ("motespresidit", True),
        ("styrit", True),
        ("revisit", False),
    ],
)
def test_deadline_override_uses_its_own_capability(
    client, meeting, monkeypatch, group, can_upload_late
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, group)
    expired_meeting = replace(meeting, deadline=datetime.now() - timedelta(days=1))
    monkeypatch.setattr(
        documents_module, "fetch_meetings", lambda: [expired_meeting]
    )
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(owner_id="admin-group"),
        content_type="multipart/form-data",
    )

    if can_upload_late:
        assert response.status_code == 302
        assert len(uploads) == 1
    else:
        assert response.status_code == 200
        assert b"The upload deadline for this meeting has passed." in response.data
        assert uploads == []


@pytest.mark.parametrize(
    ("owner_id", "expected_owner_id", "is_group"),
    [
        ("self", "member-1", False),
        ("committee-1", "committee-1", True),
    ],
)
def test_authenticated_user_can_upload_motion_personally_or_for_a_group(
    client, meeting, monkeypatch, owner_id, expected_owner_id, is_group
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(owner_id=owner_id),
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert uploads[0][0][2]._id == expected_owner_id
    assert uploads[0][0][4] == DocumentType.MEETING
    assert uploads[0][0][5] == "motion"
    assert uploads[0][0][6] is is_group


@pytest.mark.parametrize(
    ("owner_id", "expected_owner_id", "is_group"),
    [
        ("self", "member-1", False),
        ("committee-1", "committee-1", True),
    ],
)
@pytest.mark.parametrize("subtype", ["interpellation", "other"])
def test_authenticated_user_can_upload_open_types_personally_or_for_a_group(
    client, meeting, monkeypatch, owner_id, expected_owner_id, is_group, subtype
):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id=owner_id, meeting_document_subtype=subtype
        ),
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert uploads[0][0][2]._id == expected_owner_id
    assert uploads[0][0][5] == subtype
    assert uploads[0][0][6] is is_group


def test_unauthorized_user_cannot_upload_a_proposition(client, meeting, monkeypatch):
    _mock_upload_form_dependencies(monkeypatch)
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: pytest.fail("User may not upload propositions"),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(meeting_document_subtype="proposition"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"Only motespresidit or styrit may upload propositions." in response.data


def test_motespres_can_upload_a_proposition_owned_by_styrit(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id="styrit-group", meeting_document_subtype="proposition"
        ),
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert uploads[0][0][2]._id == "styrit-group"
    assert uploads[0][0][5] == "proposition"
    assert uploads[0][0][6] is True


def test_styrit_proposition_is_always_owned_by_styrit(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "styrit")
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    uploads = []
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: uploads.append((args, kwargs)),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id="admin-group", meeting_document_subtype="proposition"
        ),
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert uploads[0][0][2]._id == "admin-group"
    assert uploads[0][0][5] == "proposition"
    assert uploads[0][0][6] is True


def test_styrit_cannot_upload_a_proposition_for_another_owner(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "styrit")
    with client.session_transaction() as session:
        session["user"]["groups"].append(
            {"id": "another-group", "name": "other", "prettyName": "Other"}
        )
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "upload_document",
        lambda *args, **kwargs: pytest.fail("Propositions must belong to styrit"),
    )

    response = client.post(
        "/documents/upload/meeting",
        data=_valid_upload_data(
            owner_id="another-group", meeting_document_subtype="proposition"
        ),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"Propositions must be uploaded as styrit." in response.data


@pytest.mark.parametrize(
    ("group", "owner_id", "expected_status"),
    [
        ("committee", "committee-1", 403),
        ("motespresidit", "styrit-group", 200),
        ("styrit", "another-group", 400),
        ("styrit", "admin-group", 200),
    ],
)
def test_proposition_conflict_check_enforces_styrit_owner(
    client, monkeypatch, group, owner_id, expected_status
):
    if group in {"styrit", "motespresidit"}:
        _set_admin_user(client, group)
        if group == "styrit" and owner_id != "admin-group":
            with client.session_transaction() as session:
                session["user"]["groups"].append(
                    {"id": owner_id, "name": "other", "prettyName": "Other"}
                )
    monkeypatch.setattr(
        documents_module,
        "get_groups",
        lambda: [("styrit-group", "styrit", "styrIT")],
    )
    monkeypatch.setattr(
        documents_module, "find_existing_document", lambda *args: None
    )

    response = client.post(
        "/documents/upload/check",
        data={
            "document_type": "meeting",
            "meeting_document_subtype": "proposition",
            "owner_id": owner_id,
            "meeting_id": "7",
        },
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    ("group", "subtype", "owner_id", "expected_status"),
    [
        ("styrit", "dagordning", "admin-group", 403),
        ("motespresidit", "dagordning", "committee-1", 400),
        ("valleb", "nomineringar", "admin-group", 200),
    ],
)
def test_restricted_meeting_conflict_check_enforces_role_policy(
    client, monkeypatch, group, subtype, owner_id, expected_status
):
    _set_admin_user(client, group)
    monkeypatch.setattr(
        documents_module, "find_existing_document", lambda *args: None
    )

    response = client.post(
        "/documents/upload/check",
        data={
            "document_type": "meeting",
            "meeting_document_subtype": subtype,
            "owner_id": owner_id,
            "meeting_id": "7",
        },
    )

    assert response.status_code == expected_status


def test_motespres_liberation_conflict_check_uses_configured_group_owner(
    client, monkeypatch
):
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(
        documents_module,
        "get_liberation_requires",
        lambda: [
            {
                "group_name": "digit25",
                "group_pretty_name": "digIT 25",
                "super_group_id": "committee-1",
            }
        ],
    )
    lookups = []
    monkeypatch.setattr(
        documents_module,
        "find_existing_document",
        lambda *args: lookups.append(args) or None,
    )

    response = client.post(
        "/documents/upload/check",
        data={
            "document_type": "liberation",
            "liberation_document_subtype": "verksamhetsberattelse",
            "liberation_group_name": "digit25",
        },
    )

    assert response.status_code == 200
    assert lookups[0][0] == "committee-1"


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
        "/documents/upload/meeting",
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
        "/documents/upload/meeting",
        data=_valid_upload_data(replace_document_id="99"),
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert b"Document not found, or you do not have permission" in response.data


def test_motespres_can_replace_a_required_division_group_document(
    client, meeting, monkeypatch
):
    _mock_upload_form_dependencies(monkeypatch)
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(documents_module, "fetch_meetings", lambda: [meeting])
    monkeypatch.setattr(
        documents_module,
        "get_document_requires",
        lambda meeting_id: {"committee-2": ["budget"]},
    )
    monkeypatch.setattr(
        documents_module,
        "get_groups",
        lambda: [("committee-2", "committee", "Committee 2")],
    )
    monkeypatch.setattr(
        documents_module, "find_existing_document", lambda *args: 42
    )
    replacements = []
    monkeypatch.setattr(
        documents_module,
        "replace_document",
        lambda *args: replacements.append(args) or True,
    )

    response = client.post(
        "/documents/upload/division",
        data={
            "file": (BytesIO(b"%PDF-1.7 replacement"), "replacement.pdf"),
            "meeting_id": "7",
            "owner_id": "committee-2",
            "document_type": "division",
            "division_document_subtype": "budget",
            "replace_document_id": "42",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert replacements[0][3] == ["admin-1", "admin-group", "committee-2"]


def test_motespres_can_replace_a_configured_liberation_group_document(
    client, monkeypatch
):
    _set_admin_user(client, "motespresidit")
    monkeypatch.setattr(
        documents_module,
        "get_liberation_requires",
        lambda: [
            {
                "group_name": "digit25",
                "group_pretty_name": "digIT 25",
                "super_group_id": "committee-2",
            }
        ],
    )
    monkeypatch.setattr(
        documents_module, "find_existing_document", lambda *args: 42
    )
    replacements = []
    monkeypatch.setattr(
        documents_module,
        "replace_document",
        lambda *args: replacements.append(args) or True,
    )

    response = client.post(
        "/documents/upload/liberation",
        data={
            "file": (BytesIO(b"%PDF-1.7 replacement"), "replacement.pdf"),
            "document_type": "liberation",
            "liberation_group_name": "digit25",
            "liberation_document_subtype": "verksamhetsberattelse",
            "replace_document_id": "42",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    assert replacements[0][3] == ["admin-1", "admin-group", "committee-2"]
    assert replacements[0][4] == ["digit25"]
    assert replacements[0][5] == ["committee-2"]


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
    assert "public.meeting_overview" in endpoints
    assert "meeting_admin.admin" in endpoints
    assert "liberation_admin.liberation_admin" in endpoints
