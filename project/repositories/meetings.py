import datetime
import logging

import psycopg2

from ..database import get_db
from ..domain.meetings import LP, Meeting, StudyPeriod

logger = logging.getLogger(__name__)


def create_meeting(
    meeting_date: datetime.date,
    study_period: StudyPeriod,
    deadline: datetime.datetime | None = None,
) -> Meeting | None:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO Meetings (meeting_date, study_period_id, deadline)
                VALUES (%s, %s, %s)
                RETURNING meeting_id, meeting_date, deadline;
                """,
                (meeting_date, study_period.id, deadline),
            )
            meeting_data = cur.fetchone()
        conn.commit()
        if not meeting_data:
            return None
        return Meeting(
            id=meeting_data[0],
            date=meeting_data[1],
            deadline=meeting_data[2],
            study_period=study_period,
        )
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        return None
    except Exception:
        logger.exception("create_meeting failed")
        conn.rollback()
        raise


def _meeting_from_row(row: tuple) -> Meeting:
    return Meeting(
        id=row[0],
        date=row[1],
        deadline=row[2],
        study_period=StudyPeriod(id=row[3], year=row[4], lp=LP(row[5])),
    )


def fetch_meetings() -> list[Meeting]:
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT meeting_id, meeting_date, deadline, StudyPeriods.study_period_id, study_year, study_period
            FROM Meetings JOIN StudyPeriods ON Meetings.study_period_id=StudyPeriods.study_period_id
            ORDER BY meeting_date DESC;
            """
        )
        meeting_data = cur.fetchall()
    return [_meeting_from_row(row) for row in meeting_data]


def fetch_meeting(meeting_id) -> Meeting | None:
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT meeting_id, meeting_date, deadline, StudyPeriods.study_period_id, study_year, study_period
            FROM Meetings JOIN StudyPeriods ON Meetings.study_period_id=StudyPeriods.study_period_id
            WHERE meeting_id = %s;
            """,
            (meeting_id,),
        )
        meeting_data = cur.fetchone()
    if meeting_data is None:
        return None
    return _meeting_from_row(meeting_data)


def update_meeting_deadline(
    meeting_id: int, deadline: datetime.datetime | None
) -> bool:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE Meetings SET deadline = %s WHERE meeting_id = %s;",
                (deadline, meeting_id),
            )
        conn.commit()
        return True
    except Exception:
        logger.exception("update_meeting_deadline(%s) failed", meeting_id)
        conn.rollback()
        raise


def lookup_study_period(year: int, lp: LP) -> StudyPeriod | None:
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT study_period_id, study_year, study_period
            FROM StudyPeriods
            WHERE study_year = %s AND study_period = %s;
            """,
            (year, int(lp)),
        )
        row = cur.fetchone()
        if not row:
            return None
        return StudyPeriod(id=row[0], year=row[1], lp=LP(row[2]))


def create_study_period(year: int, lp: LP) -> StudyPeriod | None:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO StudyPeriods (study_year, study_period)
                VALUES (%s, %s)
                ON CONFLICT (study_year, study_period) DO NOTHING
                RETURNING study_period_id, study_year, study_period;
                """,
                (year, int(lp)),
            )
            row = cur.fetchone()
        conn.commit()

        if row:
            return StudyPeriod(id=row[0], year=row[1], lp=LP(row[2]))

        return lookup_study_period(year, lp)
    except Exception:
        logger.exception("create_study_period failed")
        conn.rollback()
        raise


def fetch_upcoming_meetings_with_deadline() -> list[Meeting]:
    """Meetings that have a deadline and have not happened yet - the set the
    mail scheduler cares about."""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT meeting_id, meeting_date, deadline, StudyPeriods.study_period_id, study_year, study_period
            FROM Meetings JOIN StudyPeriods ON Meetings.study_period_id=StudyPeriods.study_period_id
            WHERE deadline IS NOT NULL AND meeting_date >= CURRENT_DATE
            ORDER BY meeting_date;
            """
        )
        rows = cur.fetchall()
    return [_meeting_from_row(row) for row in rows]
