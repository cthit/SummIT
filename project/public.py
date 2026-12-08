import logging
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, abort, render_template, request, send_file

from .auth import can_view_early_documents
from .repositories.documents import (
    fetch_public_meeting_document,
    fetch_public_meeting_documents,
)
from .repositories.meetings import fetch_meetings
from .services.groups import get_groups
from .services.meetings import select_meeting

logger = logging.getLogger(__name__)
public = Blueprint("public", __name__)


@public.route("/meetings")
def meeting_overview():
    meetings = fetch_meetings()
    selected_meeting = select_meeting(
        meetings,
        request.args.get("meeting_id", type=int),
        default_latest="meeting_id" not in request.args,
    )
    early_access = can_view_early_documents()
    current_time = datetime.now()
    documents = (
        fetch_public_meeting_documents(
            selected_meeting.id, early_access, current_time
        )
        if selected_meeting
        else []
    )
    release_at = (
        selected_meeting.deadline + timedelta(days=1)
        if selected_meeting and selected_meeting.deadline
        else None
    )
    release_pending = bool(
        selected_meeting
        and not early_access
        and (release_at is None or current_time < release_at)
    )
    division_documents = [
        document for document in documents if document["category"] == "division"
    ]
    group_names = (
        {group_id: pretty_name for group_id, _, pretty_name in get_groups()}
        if division_documents
        else {}
    )

    return render_template(
        "public/meeting_overview.html",
        meetings=meetings,
        selected_meeting=selected_meeting,
        meeting_documents=[
            document for document in documents if document["category"] == "meeting"
        ],
        division_documents=division_documents,
        group_names=group_names,
        release_at=release_at,
        release_pending=release_pending,
    )


@public.route("/meetings/<int:meeting_id>/documents/<int:document_id>")
def download_meeting_document(meeting_id: int, document_id: int):
    document = fetch_public_meeting_document(
        meeting_id, document_id, can_view_early_documents(), datetime.now()
    )
    if not document:
        abort(404)

    file_path = Path(document["file_path"])
    if not file_path.is_file():
        logger.error("File missing on disk for public document %s", document_id)
        abort(404)

    return send_file(
        file_path,
        as_attachment=True,
        download_name=document["name"],
    )
