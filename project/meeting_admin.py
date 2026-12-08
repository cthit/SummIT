import io
import logging
import os
import zipfile
from datetime import date, datetime, time
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from .auth import login_as_admin_required
from .domain.documents import DivisionDocumentTypes
from .domain.meetings import LP, infer_study_period_from_date
from .i18n import t
from .repositories.documents import (
    delete_meeting_and_documents,
    fetch_downloadable_documents_for_meeting,
)
from .repositories.meetings import (
    create_meeting,
    create_study_period,
    fetch_meetings,
    lookup_study_period,
    update_meeting_deadline,
)
from .repositories.requirements import (
    get_document_requires,
    remove_document_require,
    set_document_require,
)
from .services.groups import (
    FALLBACK_GROUPS,
    get_group_id_to_name_map,
    get_meeting_form_data,
)
from .services.meetings import select_meeting

logger = logging.getLogger(__name__)
meeting_admin = Blueprint("meeting_admin", __name__)


def _abbreviate_doc_type(doc_type: str) -> str:
    abbrev_map = {
        "kvartal verksamhetsrapport": "kvrapport",
        "kvartal ekonomiskrapport": "kerapport",
        "budget": "budget",
        "verksamhetsplan": "vplan",
        "verksamhetsberattelse": "vberettelse",
        "ekonomiskberattelse": "eberettelse",
    }
    return abbrev_map.get(doc_type.lower(), doc_type[:8])


@meeting_admin.route("/admin")
@login_as_admin_required
def admin():
    meetings = fetch_meetings()
    selected_meeting = select_meeting(
        meetings,
        request.args.get("meeting_id", type=int),
        default_latest="meeting_id" not in request.args,
    )
    return render_template(
        "admin.html", meetings=meetings, selected_meeting=selected_meeting
    )


@meeting_admin.route("/admin/download-meeting/<int:meeting_id>")
@login_as_admin_required
def download_meeting_documents(meeting_id):
    # Get the meeting
    meetings = fetch_meetings()
    meeting = next((m for m in meetings if m.id == meeting_id), None)
    if not meeting:
        abort(404)

    # Get whitelist groups
    whitelist_str = os.getenv("ACTIVE_GROUPS_WHITELIST", "").strip()
    whitelist_group_ids = (
        [id.strip() for id in whitelist_str.split(",") if id.strip()]
        if whitelist_str
        else []
    )

    # Fallback to fallback groups if no whitelist
    if not whitelist_group_ids:
        whitelist_group_ids = [group_id for group_id, _, _ in FALLBACK_GROUPS]

    # Fetch downloadable documents
    documents = fetch_downloadable_documents_for_meeting(
        meeting_id, whitelist_group_ids
    )

    if not documents:
        flash(t("flash.no_meeting_documents"), "error")
        return redirect(url_for("meeting_admin.admin"))

    # Create zip file
    group_id_to_name = get_group_id_to_name_map()

    # Generate zip filename
    lp_name = (
        "summer" if meeting.study_period.lp == 5 else f"lp{meeting.study_period.lp}"
    )
    date_str = meeting.date.strftime("%Y%m%d")
    zip_filename = f"meeting_{lp_name}_{date_str}.zip"

    year_short = meeting.study_period.year % 100

    zip_buffer = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for doc_id, doc_name, file_path, owner_id, doc_type, doc_subtype in documents:
            path = Path(file_path)
            if not path.is_file():
                logger.warning(
                    "Document %s skipped from zip: file missing on disk (%s)",
                    doc_id,
                    file_path,
                )
                continue

            if doc_type == "meeting":
                # Meeting documents can come from individual members - keep
                # the uploaded name instead of a group-based one
                base_name = (
                    f"{_abbreviate_doc_type(doc_subtype)}_{Path(doc_name).stem}"
                )
            else:
                doc_type_abbr = _abbreviate_doc_type(doc_subtype)
                group_name = group_id_to_name.get(owner_id, "unknown").lower()
                base_name = f"{doc_type_abbr}_{group_name}{year_short}_{lp_name}_{meeting.study_period.year}"

            # Two documents of the same type must not overwrite each other
            filename_inside_zip = f"{base_name}{path.suffix}"
            if filename_inside_zip in used_names:
                filename_inside_zip = f"{base_name}_{doc_id}{path.suffix}"
            used_names.add(filename_inside_zip)

            zip_file.writestr(filename_inside_zip, path.read_bytes())

    zip_buffer.seek(0)
    return send_file(
        zip_buffer,
        mimetype="application/zip",
        as_attachment=True,
        download_name=zip_filename,
    )


@meeting_admin.route("/admin/meeting-requirements/<int:meeting_id>")
@login_as_admin_required
def get_meeting_requirements_json(meeting_id):
    form_data = get_meeting_form_data()
    return jsonify(
        {
            "groups": form_data["groups"],
            "doc_types": [
                [dt.value, dt.name.replace("_", " ").title()]
                for dt in form_data["division_doc_types"]
            ],
            "requires": get_document_requires(meeting_id),
        }
    )


@meeting_admin.route("/admin/infer-study-period")
@login_as_admin_required
def infer_study_period_json():
    """Preview endpoint so the create-meeting form can show the inferred
    study period without duplicating the boundary rules in JS."""
    date_str = request.args.get("date", "")
    try:
        d = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({"error": "invalid date"}), 400
    year, lp = infer_study_period_from_date(d)
    label = "Summer" if lp == LP.SUMMER else f"LP{int(lp)}"
    return jsonify({"year": year, "lp": int(lp), "label": f"{label} {year}"})


@meeting_admin.route("/admin/create-meeting", methods=["GET", "POST"])
@login_as_admin_required
def create_meeting_page():
    form_data = get_meeting_form_data()

    if request.method == "GET":
        return render_template("create_meeting.html", **form_data, current_requires={})

    meeting_date_str = request.form.get("meeting_date")
    deadline_str = request.form.get("deadline")

    if not meeting_date_str or not deadline_str:
        flash(t("flash.required_fields"), "error")
        return redirect(url_for("meeting_admin.admin"))

    try:
        meeting_date = date.fromisoformat(meeting_date_str)
        # The deadline is always 23:59 (server-local Swedish time) on the
        # chosen day
        deadline = datetime.combine(date.fromisoformat(deadline_str), time(23, 59))
    except ValueError:
        flash(t("flash.invalid_date_or_deadline"), "error")
        return redirect(url_for("meeting_admin.admin"))

    if deadline.date() > meeting_date:
        flash(t("flash.deadline_after_meeting"), "error")
        return redirect(url_for("meeting_admin.admin"))

    # Year and study period are derived from the date (issues #6/#7)
    y, lp = infer_study_period_from_date(meeting_date)

    sp = lookup_study_period(y, lp)
    if sp is None:
        sp = create_study_period(y, lp)
        if sp is None:
            flash(t("flash.study_period_failed"), "error")
            return redirect(url_for("meeting_admin.admin"))

    meeting = create_meeting(meeting_date, sp, deadline)
    if not meeting:
        # create_meeting returns None only on a duplicate meeting date
        flash(t("flash.meeting_exists", date=meeting_date), "error")
        return redirect(url_for("meeting_admin.admin"))

    # Save requirements
    for group in form_data["groups"]:
        for doc_type in DivisionDocumentTypes:
            checkbox_name = f"{group['id']}_{doc_type.value}"
            if request.form.get(checkbox_name):
                set_document_require(meeting.id, group["id"], doc_type.value)

    flash(t("flash.meeting_created"), "success")
    return redirect(url_for("meeting_admin.admin"))


@meeting_admin.route("/admin/delete-meeting/<int:meeting_id>")
@login_as_admin_required
def delete_meeting(meeting_id):
    success = delete_meeting_and_documents(meeting_id)
    if success:
        flash(t("flash.meeting_deleted"), "success")
    else:
        flash(t("flash.meeting_delete_failed"), "error")

    return redirect(url_for("meeting_admin.admin"))


@meeting_admin.route("/admin/manage-meeting/<int:meeting_id>", methods=["GET", "POST"])
@login_as_admin_required
def manage_meeting(meeting_id):
    meetings = fetch_meetings()
    meeting = next((m for m in meetings if m.id == meeting_id), None)
    if not meeting:
        flash(t("flash.meeting_not_found"), "error")
        return redirect(url_for("meeting_admin.admin"))

    form_data = get_meeting_form_data()

    if request.method == "POST":
        deadline_str = request.form.get("deadline")
        if not deadline_str:
            flash(t("flash.deadline_required"), "error")
            return redirect(
                url_for("meeting_admin.manage_meeting", meeting_id=meeting_id)
            )
        try:
            deadline = datetime.combine(
                date.fromisoformat(deadline_str), time(23, 59)
            )
        except ValueError:
            flash(t("flash.invalid_deadline"), "error")
            return redirect(
                url_for("meeting_admin.manage_meeting", meeting_id=meeting_id)
            )
        if deadline.date() > meeting.date:
            flash(t("flash.deadline_after_meeting"), "error")
            return redirect(
                url_for("meeting_admin.manage_meeting", meeting_id=meeting_id)
            )
        if not update_meeting_deadline(meeting_id, deadline):
            flash(t("flash.deadline_update_failed"), "error")
            return redirect(url_for("meeting_admin.admin"))

        # Clear all requirements for this meeting first
        existing = get_document_requires(meeting_id)
        for group_id, doc_types in existing.items():
            for doc_type in doc_types:
                remove_document_require(meeting_id, group_id, doc_type)

        # Add new requirements from form
        for group in form_data["groups"]:
            for doc_type in DivisionDocumentTypes:
                checkbox_name = f"{group['id']}_{doc_type.value}"
                if request.form.get(checkbox_name):
                    set_document_require(meeting_id, group["id"], doc_type.value)

        flash(t("flash.meeting_updated"), "success")
        return redirect(url_for("meeting_admin.admin"))

    # GET request - show form
    current_requires = get_document_requires(meeting_id)

    return render_template(
        "create_meeting.html",
        meeting=meeting,
        **form_data,
        current_requires=current_requires,
    )
