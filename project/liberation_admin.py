from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for

from .auth import login_as_admin_required
from .domain.documents import LiberationDocumentTypes
from .i18n import t
from .repositories.requirements import (
    get_liberation_requires,
    get_missing_liberation_documents,
    remove_liberation_require,
    set_liberation_require,
)
from .services.groups import get_meeting_form_data

bp = Blueprint("liberation_admin", __name__)


@bp.route("/admin/liberation")
@login_as_admin_required
def liberation_admin():
    groups = get_meeting_form_data()["groups"]
    missing_by_group = {
        entry["group_name"]: entry["missing"]
        for entry in get_missing_liberation_documents()
    }
    current_year = date.today().year
    return render_template(
        "liberation_admin.html",
        groups=groups,
        liberation_doc_types=list(LiberationDocumentTypes),
        requirements=get_liberation_requires(),
        missing_by_group=missing_by_group,
        super_group_names={group["id"]: group["pretty_name"] for group in groups},
        year_suggestions=list(range(current_year, current_year - 5, -1)),
    )


@bp.route("/admin/liberation/add", methods=["POST"])
@login_as_admin_required
def liberation_add():
    """Add a liberation requirement for <committee><year>, e.g. digit25.

    The year is free text (Gamma's group-instance data is unreliable, so
    the sitting group is named by hand); a four-digit year is shortened to
    its last two digits to match the naming convention.
    """
    super_group_id = request.form.get("super_group_id")
    year_str = (request.form.get("year") or "").strip()
    doc_type_str = request.form.get("doc_type", "all")

    super_group = next(
        (g for g in get_meeting_form_data()["groups"] if g["id"] == super_group_id),
        None,
    )
    if super_group is None or not year_str or len(year_str) > 20:
        flash(t("flash.liberation_invalid"), "error")
        return redirect(url_for("liberation_admin.liberation_admin"))

    suffix = year_str[-2:] if year_str.isdigit() and len(year_str) == 4 else year_str
    group_name = f"{super_group['name']}{suffix}"
    group_pretty_name = f"{super_group['pretty_name']} {suffix}"

    if doc_type_str == "all":
        doc_types = [dt.value for dt in LiberationDocumentTypes]
    else:
        try:
            doc_types = [LiberationDocumentTypes(doc_type_str).value]
        except ValueError:
            flash(t("flash.liberation_invalid"), "error")
            return redirect(url_for("liberation_admin.liberation_admin"))

    for doc_type in doc_types:
        set_liberation_require(
            super_group_id, group_name, group_pretty_name, doc_type
        )
    flash(t("flash.liberation_requirement_added"), "success")
    return redirect(url_for("liberation_admin.liberation_admin"))


@bp.route("/admin/liberation/remove", methods=["POST"])
@login_as_admin_required
def liberation_remove():
    group_name = request.form.get("group_name", "")
    if group_name and remove_liberation_require(group_name):
        flash(t("flash.liberation_requirement_removed"), "success")
    else:
        flash(t("flash.liberation_invalid"), "error")
    return redirect(url_for("liberation_admin.liberation_admin"))
