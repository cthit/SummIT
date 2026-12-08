from ..domain.meetings import Meeting


def select_meeting(
    meetings: list[Meeting],
    meeting_id: int | None,
    *,
    default_latest: bool = False,
) -> Meeting | None:
    if meeting_id is None:
        if default_latest:
            return max(meetings, key=lambda meeting: meeting.date, default=None)
        return None
    return next(
        (meeting for meeting in meetings if meeting.id == meeting_id),
        None,
    )
