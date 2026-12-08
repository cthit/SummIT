import datetime
from dataclasses import dataclass
from enum import IntEnum


class LP(IntEnum):
    LP1 = 1
    LP2 = 2
    LP3 = 3
    LP4 = 4
    SUMMER = 5


@dataclass(frozen=True, slots=True)
class StudyPeriod:
    id: int
    year: int
    lp: LP


@dataclass(frozen=True, slots=True)
class Meeting:
    id: int
    date: datetime.date
    study_period: StudyPeriod
    deadline: datetime.datetime | None = None


def infer_study_period_from_date(meeting_date: datetime.date) -> tuple[int, LP]:
    """Map a date to (study_year, lp).

    study_year is the calendar year in which the study period STARTS, so
    early-January dates belong to the previous year's LP2. This keeps a
    December and a January meeting on the same StudyPeriod row, which
    division documents hang off.

    Boundaries are approximations of the Chalmers academic calendar
    (real dates shift a few days per year):
    LP1 Sep-Oct, LP2 Nov-Jan 15, LP3 Jan 16-Mar, LP4 Apr-Jun 15,
    SUMMER Jun 16-Aug.
    """
    month, day = meeting_date.month, meeting_date.day
    if month in (9, 10):
        return meeting_date.year, LP.LP1
    if month in (11, 12):
        return meeting_date.year, LP.LP2
    if month == 1:
        if day <= 15:
            return meeting_date.year - 1, LP.LP2
        return meeting_date.year, LP.LP3
    if month in (2, 3):
        return meeting_date.year, LP.LP3
    if month in (4, 5) or (month == 6 and day <= 15):
        return meeting_date.year, LP.LP4
    return meeting_date.year, LP.SUMMER
