import logging
from datetime import datetime
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.utils import secure_filename

from .auth import is_admin, login_required
from .domain.documents import (
    DocumentOwner,
    DocumentType,
    DivisionDocumentTypes,
    DuplicateDocumentError,
    LiberationDocumentTypes,
    MeetingDocumentTypes,
    UploadLimitError,
)
from .i18n import t
from .repositories.documents import (
    delete_document,
    fetch_document_by_id,
    fetch_documents_for_meeting,
    find_existing_document,
    replace_document,
    upload_document,
)
from .repositories.meetings import fetch_meetings
from .repositories.requirements import (
    get_document_requires,
    get_liberation_requires,
)
from .services.meetings import select_meeting

logger = logging.getLogger(__name__)
documents = Blueprint("documents", __name__)

ALLOWED_UPLOAD_TYPES = {".pdf": b"%PDF-"}


def _meeting_label(meeting):
    lp_int = int(meeting.study_period.lp)
    lp_label = (
        t("meeting.summer") if lp_int == 5 else t("meeting.study_period", lp=lp_int)
    )
    return f"{meeting.date} - {lp_label}"


def _group_ids(user):
    return [group.get("id") for group in user.get("groups", [])]


def _document_access(user):
    alumni_groups = user.get("alumni", [])
    return (
        [user["id"]] + _group_ids(user),
        [group.get("name") for group in alumni_groups if group.get("name")],
        [
            group.get("superGroup", {}).get("id")
            for group in alumni_groups
            if group.get("superGroup", {}).get("id")
        ],
    )


def _form_document_subtype(form, document_type):
    field = {
        "meeting": "meeting_document_subtype",
        "division": "division_document_subtype",
        "liberation": "liberation_document_subtype",
    }.get(document_type)
    return form.get(field) if field else None


def _authorized_liberation_requirement(group_name):
    requirement = next(
        (
            item
            for item in get_liberation_requires()
            if item["group_name"] == group_name
        ),
        None,
    )
    alumni_names = {group.get("name") for group in g.user.get("alumni", [])}
    return requirement if requirement and group_name in alumni_names else None


@documents.route("/documents")
@login_required
def doc():
    user = g.get("user")

    meetings = fetch_meetings()
    selected_id = request.args.get("meeting_id", type=int)
    selected_meeting = select_meeting(
        meetings,
        selected_id,
        default_latest="meeting_id" not in request.args,
    )
    label = _meeting_label(selected_meeting) if selected_meeting else ""

    # Fetch documents if a meeting is selected
    documents_by_owner = {}
    owner_names = {user["id"]: t("doc.my_documents")}
    if selected_meeting:
        group_ids = _group_ids(user)
        documents_by_owner = fetch_documents_for_meeting(
            selected_meeting.id, user["id"], group_ids
        )
        # Create mapping of group IDs to prettyNames
        for group in user.get("groups", []):
            owner_names[group["id"]] = group["prettyName"]

    return render_template(
        "doc.html",
        user=user,
        meetings=meetings,
        selected_meeting=selected_meeting,
        label=label,
        documents_by_owner=documents_by_owner,
        owner_names=owner_names,
    )


def _render_upload_form(meetings=None, selected_meeting=None):
    if meetings is None:
        meetings = fetch_meetings()
    requires = get_document_requires(selected_meeting.id) if selected_meeting else {}
    deadline_passed = bool(
        selected_meeting
        and selected_meeting.deadline
        and datetime.now() > selected_meeting.deadline
    )
    alumni_by_name = {
        group.get("name"): group
        for group in g.user.get("alumni", [])
        if group.get("name")
    }
    liberation_groups = [
        requirement
        for requirement in get_liberation_requires()
        if requirement["group_name"] in alumni_by_name
    ]
    return render_template(
        "upload.html",
        meetings=meetings,
        selected_meeting=selected_meeting,
        user=g.user,
        meeting_doc_types=MeetingDocumentTypes,
        division_doc_types=DivisionDocumentTypes,
        liberation_doc_types=LiberationDocumentTypes,
        requires=requires,
        deadline_passed=deadline_passed,
        liberation_groups=liberation_groups,
    )


def _upload_error(message, meetings=None, selected_meeting=None):
    flash(message, "error")
    return _render_upload_form(meetings, selected_meeting)


@documents.route("/documents/upload", methods=["POST", "GET"])
@login_required
def document_upload():
    if request.method == "GET":
        meetings = fetch_meetings()
        selected_id = request.args.get("meeting_id", type=int)
        selected_meeting = select_meeting(
            meetings,
            selected_id,
            default_latest="meeting_id" not in request.args,
        )
        return _render_upload_form(meetings, selected_meeting)

    uploaded_file = request.files.get("file")
    meeting_id = request.form.get("meeting_id", type=int)
    document_type_str = request.form.get("document_type")
    owner_id = request.form.get("owner_id")
    document_subtype_str = _form_document_subtype(request.form, document_type_str)
    liberation_group_name = request.form.get("liberation_group_name")

    meetings = fetch_meetings()
    selected_meeting = (
        next((m for m in meetings if m.id == meeting_id), None) if meeting_id else None
    )

    if not uploaded_file:
        return _upload_error(t("flash.no_file"), meetings, selected_meeting)


    # Meeting is only required for meeting and division documents.
    # Validate that the submitted id refers to a real meeting: a forged or
    # stale id would otherwise crash upload_document further down.
    if document_type_str != "liberation" and not selected_meeting:
        return _upload_error(t("flash.invalid_meeting"), meetings)

    if not owner_id:
        return _upload_error(
            t("flash.no_owner"), meetings, selected_meeting
        )

    liberation_requirement = None
    if document_type_str == "liberation":
        liberation_requirement = _authorized_liberation_requirement(
            liberation_group_name
        )
        if liberation_requirement is None:
            return _upload_error(
                t("flash.liberation_not_member"), meetings, selected_meeting
            )
        owner_id = liberation_requirement["super_group_id"]

    try:
        document_type = DocumentType(document_type_str)
    except ValueError:
        return _upload_error(
            t("flash.no_type"), meetings, selected_meeting
        )

    # Enforce the upload deadline server-side. Meeting admins may still
    # upload late (e.g. the agenda is finalized after the doc deadline);
    # liberation documents are meeting-independent and unaffected.
    if (
        document_type != DocumentType.LIBERATION
        and selected_meeting.deadline
        and datetime.now() > selected_meeting.deadline
        and not is_admin()
    ):
        return _upload_error(
            t("flash.deadline_passed"),
            meetings,
            selected_meeting,
        )

    # Validate that personal (self) uploads are only meeting documents
    if owner_id == "self" and document_type != DocumentType.MEETING:
        return _upload_error(
            t("flash.self_meeting_only"),
            meetings,
            selected_meeting,
        )

    # Validate that personal (self) uploads are only motion or other subtypes
    if owner_id == "self" and document_subtype_str not in ["motion", "other"]:
        return _upload_error(
            t("flash.self_motion_only"),
            meetings,
            selected_meeting,
        )

    if not document_subtype_str:
        return _upload_error(
            t("flash.no_subtype"), meetings, selected_meeting
        )

    # Validate the subtype against the known types - upload_document inserts
    # the value into the *DocumentTypes tables, so a raw form string would
    # let form tampering pollute them.
    subtype_enum = {
        DocumentType.MEETING: MeetingDocumentTypes,
        DocumentType.DIVISION: DivisionDocumentTypes,
        DocumentType.LIBERATION: LiberationDocumentTypes,
    }[document_type]
    try:
        document_subtype = subtype_enum(document_subtype_str)
    except ValueError:
        return _upload_error(
            t("flash.invalid_subtype"), meetings, selected_meeting
        )

    if (
        document_type == DocumentType.MEETING
        and document_subtype == MeetingDocumentTypes.MINUTES
        and not is_admin()
    ):
        return _upload_error(
            t("flash.minutes_upload_admin_only"), meetings, selected_meeting
        )

    # Determine the actual owner ID (self or group). A user may only
    # upload on behalf of groups they are actually a member of - the
    # form value cannot be trusted.
    if document_type == DocumentType.LIBERATION:
        actual_owner_id = owner_id
        is_group = True
    elif owner_id == "self":
        actual_owner_id = g.user["id"]
        is_group = False
    else:
        allowed_group_ids = {grp.get("id") for grp in g.user.get("groups", [])}
        if owner_id not in allowed_group_ids:
            return _upload_error(
                t("flash.not_group_member"), meetings, selected_meeting
            )
        actual_owner_id = owner_id
        is_group = True

    # Only PDF files are accepted (#13): check both the extension and the
    # file signature, and sanitize the name before it becomes part of a
    # filesystem path.
    data = uploaded_file.stream.read()
    extension = Path(uploaded_file.filename or "").suffix.lower()
    expected_signature = ALLOWED_UPLOAD_TYPES.get(extension)
    if expected_signature is None or not data.startswith(expected_signature):
        return _upload_error(t("flash.pdf_only"), meetings, selected_meeting)
    file_name = secure_filename(uploaded_file.filename) or "document.pdf"
    replacement_id = request.form.get("replace_document_id", type=int)

    try:
        if replacement_id:
            (
                allowed_owner_ids,
                allowed_liberation_groups,
                allowed_liberation_owner_ids,
            ) = _document_access(g.user)
            existing_id = find_existing_document(
                actual_owner_id,
                meeting_id if document_type != DocumentType.LIBERATION else None,
                document_type,
                document_subtype.value,
                liberation_group_name,
            )
            if existing_id != replacement_id:
                return _upload_error(
                    t("flash.document_replace_denied"),
                    meetings,
                    selected_meeting,
                )
            if not replace_document(
                replacement_id,
                data,
                file_name,
                allowed_owner_ids,
                allowed_liberation_groups,
                allowed_liberation_owner_ids,
            ):
                return _upload_error(
                    t("flash.document_replace_denied"),
                    meetings,
                    selected_meeting,
                )
            flash(t("flash.document_replaced"), "success")
            return redirect(url_for("documents.doc"))

        upload_document(
            data,
            file_name,
            DocumentOwner(actual_owner_id),
            meeting_id if document_type != DocumentType.LIBERATION else None,
            document_type,
            document_subtype.value,
            is_group,
            liberation_group_name=liberation_group_name,
        )
    except DuplicateDocumentError:
        return _upload_error(t("flash.duplicate_file"), meetings, selected_meeting)
    except UploadLimitError as error:
        return _upload_error(
            t(
                "flash.upload_limit",
                document_type=error.document_type,
                scope=error.scope,
            ),
            meetings,
            selected_meeting,
        )
    except ValueError:
        # "Meeting does not exist." from upload_document
        return _upload_error(t("flash.invalid_meeting"), meetings, selected_meeting)
    flash(t("flash.upload_success"), "success")
    return redirect(url_for("documents.doc"))


@documents.route("/documents/upload/check", methods=["POST"])
@login_required
def upload_conflict_check():
    document_type = request.form.get("document_type")
    owner_id = request.form.get("owner_id")
    subtype = _form_document_subtype(request.form, document_type)
    if document_type == "liberation":
        group_name = request.form.get("liberation_group_name")
        requirement = _authorized_liberation_requirement(group_name)
        if requirement is None:
            return jsonify({"conflict": False})
        owner_id = requirement["super_group_id"]
    elif owner_id == "self":
        owner_id = g.user["id"]

    try:
        kind = DocumentType(document_type)
        document_id = find_existing_document(
            owner_id,
            request.form.get("meeting_id", type=int),
            kind,
            subtype,
            request.form.get("liberation_group_name"),
        )
    except (TypeError, ValueError):
        return jsonify({"conflict": False})
    return jsonify({"conflict": bool(document_id), "document_id": document_id})


@documents.route("/documents/download/<int:document_id>")
@login_required
def download_document(document_id):
    user = g.get("user")
    all_owner_ids, _, _ = _document_access(user)

    doc = fetch_document_by_id(document_id, all_owner_ids)
    if not doc:
        abort(404)

    if not Path(doc["file_path"]).is_file():
        logger.error("File missing on disk for document %s", document_id)
        flash(t("flash.file_missing"), "error")
        return redirect(url_for("documents.doc"))

    return send_file(doc["file_path"], as_attachment=True, download_name=doc["name"])


@documents.route("/documents/delete/<int:document_id>")
@login_required
def delete_document_view(document_id):
    user = g.get("user")
    all_owner_ids, _, _ = _document_access(user)

    success = delete_document(document_id, all_owner_ids)
    if success:
        flash(t("flash.document_deleted"), "success")
    else:
        flash(t("flash.document_delete_denied"), "error")

    return redirect(url_for("documents.doc"))
