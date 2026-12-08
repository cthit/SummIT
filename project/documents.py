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

from .auth import (
    can_upload_after_deadline,
    has_capability,
    login_required,
)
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
from .services.groups import get_groups
from .services.meetings import select_meeting

logger = logging.getLogger(__name__)
documents = Blueprint("documents", __name__)

ALLOWED_UPLOAD_TYPES = {".pdf": b"%PDF-"}

# To add a type, add it to MeetingDocumentTypes in project/domain/documents.py,
# then add its permission and owner rules here. Values are (permission, owner
# groups, permission-denied message, owner-denied message); None for owner
# groups means any owner is allowed. Add it to the self-upload allowlist below
# if users may upload it as themselves. The database type is created on upload.
# This table drives the upload form and server checks.
MEETING_UPLOAD_POLICIES = {
    MeetingDocumentTypes.MOTION: ("upload:meeting:motion", None, None, None),
    MeetingDocumentTypes.PROPOSITION: (
        "upload:meeting:proposition",
        ("styrit",),
        "flash.proposition_upload_not_allowed",
        "flash.proposition_owner_styrit_only",
    ),
    MeetingDocumentTypes.DAGORDNING: (
        "upload:meeting:agenda",
        ("motespresidit",),
        "flash.agenda_upload_motespresidit_only",
        "flash.agenda_owner_motespresidit_only",
    ),
    MeetingDocumentTypes.INTERPELLATION: (
        "upload:meeting:interpellation",
        None,
        None,
        None,
    ),
    MeetingDocumentTypes.NOMINERINGAR: (
        "upload:meeting:nominations",
        ("motespresidit", "valleb"),
        "flash.nominations_upload_role_only",
        "flash.nominations_owner_role_only",
    ),
    MeetingDocumentTypes.MINUTES: (
        "upload:meeting:minutes",
        ("motespresidit",),
        "flash.minutes_upload_admin_only",
        "flash.minutes_owner_motespresidit_only",
    ),
    MeetingDocumentTypes.OTHER: ("upload:meeting:other", None, None, None),
}


def _meeting_label(meeting):
    lp_int = int(meeting.study_period.lp)
    lp_label = (
        t("meeting.summer") if lp_int == 5 else t("meeting.study_period", lp=lp_int)
    )
    return f"{meeting.date} - {lp_label}"


def _group_ids(user):
    return [group.get("id") for group in user.get("groups", [])]


def _group_for_name(user, group_name):
    group = next(
        (group for group in user.get("groups", []) if group.get("name") == group_name),
        None,
    )
    if group:
        return group
    return next(
        (
            {"id": group_id, "name": name, "prettyName": pretty_name}
            for group_id, name, pretty_name in get_groups()
            if name == group_name
        ),
        None,
    )


def _meeting_upload_owner_groups(user, document_subtype):
    capability, role_names, _, _ = MEETING_UPLOAD_POLICIES[document_subtype]
    if role_names is None or not has_capability(capability):
        return []
    if document_subtype == MeetingDocumentTypes.PROPOSITION:
        group = _group_for_name(user, "styrit")
        return [group] if group and group.get("id") else []
    return [
        group
        for group in user.get("groups", [])
        if group.get("name") in role_names and group.get("id")
    ]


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
    if not requirement:
        return None
    if has_capability("upload:liberation:any_required_group"):
        return requirement
    alumni_names = {group.get("name") for group in g.user.get("alumni", [])}
    return requirement if group_name in alumni_names else None


def _division_upload_groups(user, meeting_id, requires=None):
    if requires is None:
        requires = get_document_requires(meeting_id)

    required_group_ids = set(requires)
    committee_groups = [
        {"id": group_id, "prettyName": pretty_name}
        for group_id, _, pretty_name in get_groups()
        if group_id in required_group_ids
    ]
    if has_capability("upload:division:any_required_group"):
        return committee_groups

    member_group_ids = set(_group_ids(user))
    return [
        group for group in committee_groups if group["id"] in member_group_ids
    ]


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


def _render_upload_form(upload_mode, meetings=None, selected_meeting=None):
    if meetings is None:
        meetings = (
            []
            if upload_mode == DocumentType.LIBERATION
            else fetch_meetings()
        )
    requires = {}
    owner_groups = list(g.user.get("groups", []))
    if upload_mode == DocumentType.DIVISION:
        owner_groups = []
        if selected_meeting:
            requires = get_document_requires(selected_meeting.id)
            owner_groups = _division_upload_groups(
                g.user, selected_meeting.id, requires
            )
    uploaded_types = {}
    if upload_mode == DocumentType.DIVISION and selected_meeting:
        uploaded_documents = fetch_documents_for_meeting(
            selected_meeting.id,
            g.user["id"],
            [group["id"] for group in owner_groups],
        )
        division_types = {doc_type.value for doc_type in DivisionDocumentTypes}
        uploaded_types = {
            owner_id: [
                document["type"]
                for document in documents
                if document["type"] in division_types
            ]
            for owner_id, documents in uploaded_documents.items()
        }
    deadline_passed = bool(
        upload_mode != DocumentType.LIBERATION
        and selected_meeting
        and selected_meeting.deadline
        and datetime.now() > selected_meeting.deadline
    )
    liberation_groups = []
    if upload_mode == DocumentType.LIBERATION:
        requirements = get_liberation_requires()
        if has_capability("upload:liberation:any_required_group"):
            liberation_groups = requirements
        else:
            alumni_by_name = {
                group.get("name")
                for group in g.user.get("alumni", [])
                if group.get("name")
            }
            liberation_groups = [
                requirement
                for requirement in requirements
                if requirement["group_name"] in alumni_by_name
            ]
    available_meeting_doc_types = set()
    meeting_owner_roles = {}
    if upload_mode == DocumentType.MEETING:
        for subtype, (
            capability,
            owner_roles,
            _,
            _,
        ) in MEETING_UPLOAD_POLICIES.items():
            if not has_capability(capability):
                continue
            if owner_roles is None:
                available_meeting_doc_types.add(subtype.value)
                continue
            role_groups = _meeting_upload_owner_groups(g.user, subtype)
            if not role_groups:
                continue
            available_meeting_doc_types.add(subtype.value)
            meeting_owner_roles[subtype.value] = [
                group["name"] for group in role_groups
            ]
            for group in role_groups:
                if all(
                    owner_group.get("id") != group["id"]
                    for owner_group in owner_groups
                ):
                    owner_groups.append(group)
    return render_template(
        "upload.html",
        upload_mode=upload_mode,
        meetings=meetings,
        selected_meeting=selected_meeting,
        user=g.user,
        owner_groups=owner_groups,
        meeting_doc_types=MeetingDocumentTypes,
        available_meeting_doc_types=available_meeting_doc_types,
        meeting_owner_roles=meeting_owner_roles,
        division_doc_types=DivisionDocumentTypes,
        liberation_doc_types=LiberationDocumentTypes,
        requires=requires,
        uploaded_types=uploaded_types,
        deadline_passed=deadline_passed,
        liberation_groups=liberation_groups,
    )


def _upload_error(message, upload_mode, meetings=None, selected_meeting=None):
    flash(message, "error")
    return _render_upload_form(upload_mode, meetings, selected_meeting)


@documents.route("/documents/upload")
@login_required
def upload_choices():
    return render_template(
        "upload_choices.html",
        user=g.user,
        can_upload_any_liberation_group=has_capability(
            "upload:liberation:any_required_group"
        ),
    )


@documents.route("/documents/upload/<upload_mode>", methods=["POST", "GET"])
@login_required
def document_upload(upload_mode):
    try:
        document_type = DocumentType(upload_mode)
    except ValueError:
        abort(404)

    if request.method == "GET":
        meetings = (
            []
            if document_type == DocumentType.LIBERATION
            else fetch_meetings()
        )
        selected_meeting = None
        if document_type != DocumentType.LIBERATION:
            selected_id = request.args.get("meeting_id", type=int)
            selected_meeting = select_meeting(
                meetings,
                selected_id,
                default_latest="meeting_id" not in request.args,
            )
        return _render_upload_form(document_type, meetings, selected_meeting)

    uploaded_file = request.files.get("file")
    meeting_id = request.form.get("meeting_id", type=int)
    if request.form.get("document_type") != upload_mode:
        abort(400)
    document_type_str = upload_mode
    owner_id = request.form.get("owner_id")
    document_subtype_str = _form_document_subtype(request.form, document_type_str)
    liberation_group_name = request.form.get("liberation_group_name")

    meetings = (
        []
        if document_type == DocumentType.LIBERATION
        else fetch_meetings()
    )
    selected_meeting = (
        next((m for m in meetings if m.id == meeting_id), None) if meeting_id else None
    )

    def upload_error(message, error_meetings=meetings, error_meeting=selected_meeting):
        return _upload_error(
            message, document_type, error_meetings, error_meeting
        )

    def upload_success_redirect():
        if document_type == DocumentType.LIBERATION:
            return redirect(url_for("documents.upload_choices"))
        if document_type == DocumentType.DIVISION:
            return redirect(
                url_for(
                    "documents.document_upload",
                    upload_mode="division",
                    meeting_id=selected_meeting.id,
                )
            )
        return redirect(
            url_for("documents.doc", meeting_id=selected_meeting.id)
        )

    if not uploaded_file:
        return upload_error(t("flash.no_file"))

    # Meeting is only required for meeting and division documents.
    # Validate that the submitted id refers to a real meeting: a forged or
    # stale id would otherwise crash upload_document further down.
    if document_type != DocumentType.LIBERATION and not selected_meeting:
        return upload_error(t("flash.invalid_meeting"), meetings, None)

    if document_type != DocumentType.LIBERATION and not owner_id:
        return upload_error(t("flash.no_owner"))

    liberation_requirement = None
    if document_type_str == "liberation":
        liberation_requirement = _authorized_liberation_requirement(
            liberation_group_name
        )
        if liberation_requirement is None:
            return upload_error(t("flash.liberation_not_member"))
        owner_id = liberation_requirement["super_group_id"]

    # Enforce the upload deadline server-side. Meeting admins may still
    # upload late (e.g. the agenda is finalized after the doc deadline);
    # liberation documents are meeting-independent and unaffected.
    if (
        document_type != DocumentType.LIBERATION
        and selected_meeting.deadline
        and datetime.now() > selected_meeting.deadline
        and not can_upload_after_deadline()
    ):
        return upload_error(t("flash.deadline_passed"))

    # Validate that personal (self) uploads are only meeting documents
    if owner_id == "self" and document_type != DocumentType.MEETING:
        return upload_error(t("flash.self_meeting_only"))

    # Validate that personal (self) uploads are only motion or other subtypes
    if owner_id == "self" and document_subtype_str not in [
        "motion",
        "interpellation",
        "other",
    ]:
        return upload_error(t("flash.self_meeting_type_restricted"))

    if not document_subtype_str:
        return upload_error(t("flash.no_subtype"))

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
        return upload_error(t("flash.invalid_subtype"))

    meeting_upload_policy = (
        MEETING_UPLOAD_POLICIES.get(document_subtype)
        if document_type == DocumentType.MEETING
        else None
    )
    if meeting_upload_policy:
        capability, owner_roles, permission_error, owner_error = (
            meeting_upload_policy
        )
        if not has_capability(capability):
            if permission_error:
                return upload_error(t(permission_error))
            abort(403)
        if owner_roles is not None:
            allowed_owner_ids = {
                group["id"]
                for group in _meeting_upload_owner_groups(
                    g.user, document_subtype
                )
            }
            if owner_id not in allowed_owner_ids:
                return upload_error(t(owner_error))

    # Determine the actual owner ID (self or group). A user may only
    # upload on behalf of groups they are actually a member of - the
    # form value cannot be trusted.
    if document_type == DocumentType.LIBERATION:
        actual_owner_id = owner_id
        is_group = True
    elif owner_id == "self":
        actual_owner_id = g.user["id"]
        is_group = False
    elif document_type == DocumentType.DIVISION:
        allowed_group_ids = {
            group["id"] for group in _division_upload_groups(g.user, selected_meeting.id)
        }
        if owner_id not in allowed_group_ids:
            return upload_error(t("flash.division_group_unavailable"))
        actual_owner_id = owner_id
        is_group = True
    elif (
        document_type == DocumentType.MEETING
        and meeting_upload_policy
        and meeting_upload_policy[1] is not None
    ):
        actual_owner_id = owner_id
        is_group = True
    else:
        allowed_group_ids = {grp.get("id") for grp in g.user.get("groups", [])}
        if owner_id not in allowed_group_ids:
            return upload_error(t("flash.not_group_member"))
        actual_owner_id = owner_id
        is_group = True

    # Only PDF files are accepted (#13): check both the extension and the
    # file signature, and sanitize the name before it becomes part of a
    # filesystem path.
    data = uploaded_file.stream.read()
    extension = Path(uploaded_file.filename or "").suffix.lower()
    expected_signature = ALLOWED_UPLOAD_TYPES.get(extension)
    if expected_signature is None or not data.startswith(expected_signature):
        return upload_error(t("flash.pdf_only"))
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
                return upload_error(t("flash.document_replace_denied"))
            if actual_owner_id not in allowed_owner_ids:
                allowed_owner_ids.append(actual_owner_id)
            if document_type == DocumentType.LIBERATION:
                if liberation_group_name not in allowed_liberation_groups:
                    allowed_liberation_groups.append(liberation_group_name)
                if actual_owner_id not in allowed_liberation_owner_ids:
                    allowed_liberation_owner_ids.append(actual_owner_id)
            if not replace_document(
                replacement_id,
                data,
                file_name,
                allowed_owner_ids,
                allowed_liberation_groups,
                allowed_liberation_owner_ids,
            ):
                return upload_error(t("flash.document_replace_denied"))
            flash(t("flash.document_replaced"), "success")
            return upload_success_redirect()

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
        return upload_error(t("flash.duplicate_file"))
    except UploadLimitError as error:
        return upload_error(
            t(
                "flash.upload_limit",
                document_type=error.document_type,
                scope=error.scope,
            )
        )
    except ValueError:
        # "Meeting does not exist." from upload_document
        return upload_error(t("flash.invalid_meeting"))
    flash(t("flash.upload_success"), "success")
    return upload_success_redirect()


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
        meeting_subtype = (
            MeetingDocumentTypes(subtype)
            if kind == DocumentType.MEETING and subtype
            else None
        )
        meeting_upload_policy = MEETING_UPLOAD_POLICIES.get(meeting_subtype)
        if meeting_upload_policy:
            capability, owner_roles, _, _ = meeting_upload_policy
            if not has_capability(capability):
                abort(403)
            if owner_roles is not None:
                allowed_owner_ids = {
                    group["id"]
                    for group in _meeting_upload_owner_groups(
                        g.user, meeting_subtype
                    )
                }
                if owner_id not in allowed_owner_ids:
                    abort(400)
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
