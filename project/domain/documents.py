import datetime
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class DuplicateDocumentError(ValueError):
    """Raised when the exact same file (name + content) is uploaded again."""


class UploadLimitError(ValueError):
    """Raised when a document type has reached its allowed upload count."""

    def __init__(self, document_type: str, scope: str, document_id: int):
        self.document_type = document_type
        self.scope = scope
        self.document_id = document_id
        super().__init__(document_type, scope)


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
    MINUTES = "minutes"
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
