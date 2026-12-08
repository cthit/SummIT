import datetime
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class DocumentType(StrEnum):
    MEETING = "meeting"
    DIVISION = "division"
    LIBERATION = "liberation"


class MeetingDocumentTypes(StrEnum):
    MOTION = "motion"
    PROPOSITION = "proposition"
    DAGORDNING = "dagordning"
    INTERPELLATION = "interpellation"
    NOMINERINGAR = "nomineringar"
    OTHER = "other"


class DivisionDocumentTypes(StrEnum):
    KVARTAL_VERKSAMHETSRAPPORT = "kvartal verksamhetsrapport"
    KVARTAL_EKONOMISKRAPPORT = "kvartal ekonomiskrapport"
    BUDGET = "budget"
    VERKSAMHETSPLAN = "verksamhetsplan"


YEAR_SCOPED_DIVISION_TYPES = frozenset(
    {
        DivisionDocumentTypes.BUDGET.value,
        DivisionDocumentTypes.VERKSAMHETSPLAN.value,
    }
)


class LiberationDocumentTypes(StrEnum):
    VERKSAMETSBERATTELSE = "verksamhetsberattelse"
    EKONOMISKBERATTELSE = "ekonomiskberattelse"


@dataclass(frozen=True, slots=True)
class DocumentOwner:
    _id: str


@dataclass(frozen=True, slots=True)
class Document:
    _id: int
    name: str
    owner: DocumentOwner
    file_path: Path
    uploaded: datetime.datetime
