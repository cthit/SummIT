import datetime
import hashlib
import logging
from pathlib import Path

from ..database import get_db
from ..domain.documents import (
    Document,
    DocumentOwner,
    DocumentType,
    DuplicateDocumentError,
    DivisionDocumentTypes,
    LiberationDocumentTypes,
    MeetingDocumentTypes,
    UploadLimitError,
    YEAR_SCOPED_DIVISION_TYPES,
)

logger = logging.getLogger(__name__)
UPLOAD_BASE: Path = Path("/") / "data" / "uploads"

_PUBLIC_MEETING_DOCUMENTS_CTE = """
WITH eligible_meeting AS (
    SELECT meeting_id, study_period_id
    FROM Meetings
    WHERE meeting_id = %s
      AND (
        %s
        OR (
          deadline IS NOT NULL
          AND deadline + INTERVAL '1 day' <= %s
        )
      )
), public_documents AS (
    SELECT d.document_id, d.document_name, d.file_path, d.gamma_owner_id,
           'meeting'::text AS category, mdt.type_name
    FROM eligible_meeting m
    JOIN MeetingDocuments md ON md.meeting_id = m.meeting_id
    JOIN Documents d ON d.document_id = md.document_id
    JOIN MeetingDocumentTypes mdt ON mdt.type_id = md.type_id
    WHERE d.file_path IS NOT NULL

    UNION ALL

    SELECT d.document_id, d.document_name, d.file_path, d.gamma_owner_id,
           'division'::text AS category, ddt.type_name
    FROM eligible_meeting m
    JOIN DivisionDocuments dd ON dd.study_period_id = m.study_period_id
    JOIN Documents d ON d.document_id = dd.document_id
    JOIN DivisionDocumentTypes ddt ON ddt.type_id = dd.type_id
    WHERE d.file_path IS NOT NULL
)
"""


def upload_document(
    the_file: bytes,
    file_name: str,
    document_owner: DocumentOwner,
    meeting_id: int | None,
    document_type: DocumentType,
    document_subtype: str,
    is_group: bool = False,
    liberation_group_name: str | None = None,
) -> Document:
    conn = get_db()
    file_hash = hashlib.md5(the_file)
    file_path = UPLOAD_BASE / (f"{file_hash.hexdigest()}_{file_name}")

    # Check before touching the database: Documents.file_path is UNIQUE, so
    # a second row for the same file would fail anyway - but failing here
    # gives the route a clean, user-explainable error instead of a rollback.
    if file_path.is_file():
        raise DuplicateDocumentError(
            "This exact file has already been uploaded."
        )

    create_document_owner(document_owner, is_group)

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO Documents (document_name, gamma_owner_id, file_path)
                VALUES (%s, %s, %s)
                RETURNING document_id, uploaded;
                """,
                (file_name, document_owner._id, str(file_path)),
            )
            document_id, timestamp = cur.fetchone()

            if document_type == DocumentType.MEETING:
                # Use provided subtype
                cur.execute(
                    """
                    INSERT INTO MeetingDocumentTypes (type_name) VALUES (%s)
                    ON CONFLICT (type_name) DO NOTHING;
                    """,
                    (document_subtype,),
                )
                cur.execute(
                    "SELECT type_id FROM MeetingDocumentTypes WHERE type_name = %s;",
                    (document_subtype,),
                )
                type_id = cur.fetchone()[0]
                cur.execute(
                    """
                    INSERT INTO MeetingDocuments (document_id, type_id, meeting_id)
                    VALUES (%s, %s, %s);
                    """,
                    (document_id, type_id, meeting_id),
                )
            elif document_type == DocumentType.DIVISION:
                # Get study_period_id from meeting
                cur.execute(
                    "SELECT study_period_id FROM Meetings WHERE meeting_id = %s;",
                    (meeting_id,),
                )
                row = cur.fetchone()
                if row is None:
                    raise ValueError("Meeting does not exist.")
                study_period_id = row[0]
                # Use provided subtype
                cur.execute(
                    """
                    INSERT INTO DivisionDocumentTypes (type_name) VALUES (%s)
                    ON CONFLICT (type_name) DO NOTHING;
                    """,
                    (document_subtype,),
                )
                cur.execute(
                    "SELECT type_id FROM DivisionDocumentTypes WHERE type_name = %s;",
                    (document_subtype,),
                )
                type_id = cur.fetchone()[0]
                existing_id = find_existing_document(
                    document_owner._id,
                    meeting_id,
                    document_type,
                    document_subtype,
                )
                if existing_id:
                    scope = (
                        "year"
                        if document_subtype in YEAR_SCOPED_DIVISION_TYPES
                        else "LP"
                    )
                    raise UploadLimitError(document_subtype, scope, existing_id)
                cur.execute(
                    """
                    INSERT INTO DivisionDocuments (document_id, type_id, study_period_id)
                    VALUES (%s, %s, %s);
                    """,
                    (document_id, type_id, study_period_id),
                )
            elif document_type == DocumentType.LIBERATION:
                # Liberation documents are not bound to any meeting or study period
                cur.execute(
                    """
                    INSERT INTO LiberationDocumentTypes (type_name) VALUES (%s)
                    ON CONFLICT (type_name) DO NOTHING;
                    """,
                    (document_subtype,),
                )
                cur.execute(
                    "SELECT type_id FROM LiberationDocumentTypes WHERE type_name = %s;",
                    (document_subtype,),
                )
                type_id = cur.fetchone()[0]
                if liberation_group_name is None:
                    raise ValueError("Liberation group is required.")
                existing_id = find_existing_document(
                    document_owner._id,
                    None,
                    document_type,
                    document_subtype,
                    liberation_group_name,
                )
                if existing_id:
                    raise UploadLimitError(
                        document_subtype, "committee year", existing_id
                    )
                cur.execute(
                    """
                    INSERT INTO LiberationDocuments
                        (document_id, type_id, group_name)
                    VALUES (%s, %s, %s);
                    """,
                    (document_id, type_id, liberation_group_name),
                )

        document = Document(
            _id=document_id,
            name=file_name,
            owner=document_owner,
            file_path=file_path,
            uploaded=timestamp,
        )
        with file_path.open("wb") as f:
            f.write(the_file)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return document


def find_existing_document(
    owner_id: str,
    meeting_id: int | None,
    document_type: DocumentType,
    document_subtype: str,
    liberation_group_name: str | None = None,
) -> int | None:
    """Find the document occupying the selected category slot."""
    conn = get_db()
    with conn.cursor() as cur:
        if document_type == DocumentType.MEETING:
            cur.execute(
                """
                SELECT d.document_id
                FROM Documents d
                JOIN MeetingDocuments md ON md.document_id = d.document_id
                JOIN MeetingDocumentTypes mdt ON mdt.type_id = md.type_id
                WHERE d.gamma_owner_id = %s AND md.meeting_id = %s
                  AND mdt.type_name = %s;
                """,
                (owner_id, meeting_id, document_subtype),
            )
        elif document_type == DocumentType.DIVISION:
            cur.execute(
                """
                SELECT d.document_id
                FROM Documents d
                JOIN DivisionDocuments dd ON dd.document_id = d.document_id
                JOIN DivisionDocumentTypes ddt ON ddt.type_id = dd.type_id
                JOIN StudyPeriods sp ON sp.study_period_id = dd.study_period_id
                WHERE d.gamma_owner_id = %s
                  AND ddt.type_name = %s
                  AND (
                    (ddt.type_name IN ('budget', 'verksamhetsplan')
                     AND sp.study_year = (
                       SELECT sp2.study_year
                       FROM Meetings m2
                       JOIN StudyPeriods sp2 ON sp2.study_period_id = m2.study_period_id
                       WHERE m2.meeting_id = %s
                     ))
                    OR (ddt.type_name NOT IN ('budget', 'verksamhetsplan')
                        AND sp.study_period_id = (
                          SELECT study_period_id FROM Meetings WHERE meeting_id = %s
                        ))
                  );
                """,
                (
                    owner_id,
                    document_subtype,
                    meeting_id,
                    meeting_id,
                ),
            )
        elif document_type == DocumentType.LIBERATION:
            cur.execute(
                """
                SELECT d.document_id
                FROM Documents d
                JOIN LiberationDocuments ld ON ld.document_id = d.document_id
                JOIN LiberationDocumentTypes ldt ON ldt.type_id = ld.type_id
                WHERE d.gamma_owner_id = %s
                  AND ld.group_name = %s
                  AND ldt.type_name = %s;
                """,
                (owner_id, liberation_group_name, document_subtype),
            )
        else:
            return None
        row = cur.fetchone()
    return row[0] if row else None


def create_document_owner(document_owner: DocumentOwner, is_group: bool = False):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO DocumentOwners (gamma_owner_id)
                VALUES (%s)
                ON CONFLICT (gamma_owner_id) DO NOTHING;
                """,
                (document_owner._id,),
            )
            if is_group:
                cur.execute(
                    """
                    INSERT INTO Committees (gamma_group_id)
                    VALUES (%s)
                    ON CONFLICT (gamma_group_id) DO NOTHING;
                    """,
                    (document_owner._id,),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO Members (gamma_user_id)
                    VALUES (%s)
                    ON CONFLICT (gamma_user_id) DO NOTHING;
                    """,
                    (document_owner._id,),
                )
    except Exception:
        conn.rollback()
        raise


def fetch_liberation_documents(user_id: str, group_ids: list[str]) -> dict:
    """Fetch all liberation documents accessible to the user and their groups."""
    conn = get_db()
    all_owner_ids = [user_id] + group_ids

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.gamma_owner_id, ldt.type_name
            FROM Documents d
            JOIN LiberationDocuments ld ON d.document_id = ld.document_id
            JOIN LiberationDocumentTypes ldt ON ld.type_id = ldt.type_id
            WHERE d.gamma_owner_id = ANY(%s)
            ORDER BY d.uploaded DESC;
            """,
            (all_owner_ids,),
        )
        liberation_docs = cur.fetchall()

    # Group documents by owner
    documents_by_owner = {}
    for doc in liberation_docs:
        doc_id, doc_name, owner_id, doc_type = doc
        if owner_id not in documents_by_owner:
            documents_by_owner[owner_id] = []
        documents_by_owner[owner_id].append(
            {"id": doc_id, "name": doc_name, "type": doc_type}
        )

    return documents_by_owner


def fetch_documents_for_meeting(
    meeting_id: int, user_id: str, group_ids: list[str]
) -> dict:
    conn = get_db()
    all_owner_ids = [user_id] + group_ids

    with conn.cursor() as cur:
        # Fetch meeting documents
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.gamma_owner_id, mdt.type_name
            FROM Documents d
            JOIN MeetingDocuments md ON d.document_id = md.document_id
            JOIN MeetingDocumentTypes mdt ON md.type_id = mdt.type_id
            WHERE md.meeting_id = %s AND d.gamma_owner_id = ANY(%s)
            ORDER BY d.uploaded DESC;
            """,
            (meeting_id, all_owner_ids),
        )
        meeting_docs = cur.fetchall()

        # Fetch division documents for the meeting's study period
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.gamma_owner_id, ddt.type_name
            FROM Documents d
            JOIN DivisionDocuments dd ON d.document_id = dd.document_id
            JOIN DivisionDocumentTypes ddt ON dd.type_id = ddt.type_id
            JOIN Meetings m ON dd.study_period_id = m.study_period_id
            WHERE m.meeting_id = %s AND d.gamma_owner_id = ANY(%s)
            ORDER BY d.uploaded DESC;
            """,
            (meeting_id, all_owner_ids),
        )
        division_docs = cur.fetchall()

        # Fetch liberation documents (not tied to any meeting or study period)
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.gamma_owner_id, ldt.type_name
            FROM Documents d
            JOIN LiberationDocuments ld ON d.document_id = ld.document_id
            JOIN LiberationDocumentTypes ldt ON ld.type_id = ldt.type_id
            WHERE d.gamma_owner_id = ANY(%s)
            ORDER BY d.uploaded DESC;
            """,
            (all_owner_ids,),
        )
        liberation_docs = cur.fetchall()

    # Group documents by owner
    documents_by_owner = {}
    for doc in meeting_docs + division_docs + liberation_docs:
        doc_id, doc_name, owner_id, doc_type = doc
        if owner_id not in documents_by_owner:
            documents_by_owner[owner_id] = []
        documents_by_owner[owner_id].append(
            {"id": doc_id, "name": doc_name, "type": doc_type}
        )

    return documents_by_owner


def fetch_downloadable_documents_for_meeting(
    meeting_id: int, whitelist_group_ids: list[str]
) -> list[tuple]:
    """
    Fetch all documents for a meeting: the meeting documents themselves
    (any owner - motions come from individual members), plus division and
    liberation documents from whitelisted groups.
    Returns list of tuples:
    (document_id, document_name, file_path, owner_id, doc_type, doc_subtype)
    """
    conn = get_db()
    documents = []

    with conn.cursor() as cur:
        # Fetch the meeting's own documents (motions, agenda, ...)
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.file_path, d.gamma_owner_id, 'meeting'::text, mdt.type_name
            FROM Documents d
            JOIN MeetingDocuments md ON d.document_id = md.document_id
            JOIN MeetingDocumentTypes mdt ON md.type_id = mdt.type_id
            WHERE md.meeting_id = %s
            ORDER BY d.uploaded DESC;
            """,
            (meeting_id,),
        )
        documents.extend(cur.fetchall())

        # Fetch division documents for the meeting's study period
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.file_path, d.gamma_owner_id, 'division'::text, ddt.type_name
            FROM Documents d
            JOIN DivisionDocuments dd ON d.document_id = dd.document_id
            JOIN DivisionDocumentTypes ddt ON dd.type_id = ddt.type_id
            JOIN Meetings m ON dd.study_period_id = m.study_period_id
            WHERE m.meeting_id = %s AND d.gamma_owner_id = ANY(%s)
            ORDER BY d.uploaded DESC;
            """,
            (meeting_id, whitelist_group_ids),
        )
        documents.extend(cur.fetchall())

        # Fetch liberation documents
        cur.execute(
            """
            SELECT d.document_id, d.document_name, d.file_path, d.gamma_owner_id, 'liberation'::text, ldt.type_name
            FROM Documents d
            JOIN LiberationDocuments ld ON d.document_id = ld.document_id
            JOIN LiberationDocumentTypes ldt ON ld.type_id = ldt.type_id
            WHERE d.gamma_owner_id = ANY(%s)
            ORDER BY d.uploaded DESC;
            """,
            (whitelist_group_ids,),
        )
        documents.extend(cur.fetchall())

    return documents


def fetch_document_by_id(document_id: int, allowed_owner_ids: list[str]) -> dict | None:
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT document_id, document_name, file_path, gamma_owner_id
            FROM Documents
            WHERE document_id = %s AND gamma_owner_id = ANY(%s);
            """,
            (document_id, allowed_owner_ids),
        )
        row = cur.fetchone()

    if not row:
        return None

    return {"id": row[0], "name": row[1], "file_path": row[2], "owner_id": row[3]}


def _fetch_public_meeting_documents(
    meeting_id: int,
    is_admin: bool,
    current_time: datetime.datetime,
    document_id: int | None = None,
) -> list[dict]:
    query = _PUBLIC_MEETING_DOCUMENTS_CTE + """
    SELECT document_id, document_name, file_path, gamma_owner_id, category, type_name
    FROM public_documents
    """
    params: list[object] = [meeting_id, is_admin, current_time]
    if document_id is not None:
        query += " WHERE document_id = %s;"
        params.append(document_id)
    else:
        query += """
        ORDER BY category, type_name, gamma_owner_id, document_name;
        """

    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(query, params)
        rows = [cur.fetchone()] if document_id is not None else cur.fetchall()

    documents = []
    for row in rows:
        if row is None:
            continue
        document = {
            "id": row[0],
            "name": row[1],
            "owner_id": row[3],
            "category": row[4],
            "type": row[5],
        }
        if document_id is not None:
            document["file_path"] = row[2]
        documents.append(document)
    return documents


def fetch_public_meeting_documents(
    meeting_id: int, is_admin: bool, current_time: datetime.datetime
) -> list[dict]:
    return _fetch_public_meeting_documents(meeting_id, is_admin, current_time)


def fetch_public_meeting_document(
    meeting_id: int,
    document_id: int,
    is_admin: bool,
    current_time: datetime.datetime,
) -> dict | None:
    documents = _fetch_public_meeting_documents(
        meeting_id, is_admin, current_time, document_id
    )
    return documents[0] if documents else None


def delete_document(document_id: int, allowed_owner_ids: list[str]) -> bool:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Get file path first
            cur.execute(
                "SELECT file_path FROM Documents WHERE document_id = %s AND gamma_owner_id = ANY(%s);",
                (document_id, allowed_owner_ids),
            )
            row = cur.fetchone()
            if not row:
                return False

            file_path = Path(row[0])

            # Delete from related document tables first (foreign key constraints)
            cur.execute(
                "DELETE FROM MeetingDocuments WHERE document_id = %s;", (document_id,)
            )
            cur.execute(
                "DELETE FROM DivisionDocuments WHERE document_id = %s;", (document_id,)
            )
            cur.execute(
                "DELETE FROM LiberationDocuments WHERE document_id = %s;",
                (document_id,),
            )

            # Now delete from Documents
            cur.execute(
                "DELETE FROM Documents WHERE document_id = %s AND gamma_owner_id = ANY(%s);",
                (document_id, allowed_owner_ids),
            )

        conn.commit()
    except Exception:
        logger.exception("delete_document(%s) failed", document_id)
        conn.rollback()
        raise

    # Remove the file only after the delete is committed - a failed commit
    # must not leave a Documents row pointing at a deleted file.
    if file_path.is_file():
        file_path.unlink()
    return True


def replace_document(
    document_id: int,
    the_file: bytes,
    file_name: str,
    allowed_owner_ids: list[str],
    allowed_liberation_groups: list[str] | None = None,
    allowed_liberation_owner_ids: list[str] | None = None,
) -> bool:
    """Replace an owned document without changing its category metadata."""
    conn = get_db()
    file_hash = hashlib.md5(the_file)
    new_file_path = UPLOAD_BASE / (f"{file_hash.hexdigest()}_{file_name}")
    new_file_created = False

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.file_path, ld.group_name
                FROM Documents d
                LEFT JOIN LiberationDocuments ld ON ld.document_id = d.document_id
                WHERE d.document_id = %s
                  AND (
                      (
                          d.gamma_owner_id = ANY(%s)
                          AND (
                              ld.document_id IS NULL
                              OR ld.group_name = ANY(%s)
                          )
                      )
                      OR (
                          ld.document_id IS NOT NULL
                          AND d.gamma_owner_id = ANY(%s)
                          AND ld.group_name = ANY(%s)
                      )
                  );
                """,
                (
                    document_id,
                    allowed_owner_ids,
                    allowed_liberation_groups or [],
                    allowed_liberation_owner_ids or [],
                    allowed_liberation_groups or [],
                ),
            )
            row = cur.fetchone()
            if not row:
                return False

            old_file_path = Path(row[0])
            if new_file_path == old_file_path:
                raise DuplicateDocumentError(
                    "This exact file is already the current document."
                )

            cur.execute(
                """
                SELECT 1
                FROM Documents
                WHERE file_path = %s AND document_id <> %s;
                """,
                (str(new_file_path), document_id),
            )
            if cur.fetchone():
                raise DuplicateDocumentError(
                    "This exact file has already been uploaded."
                )

            new_file_path.parent.mkdir(parents=True, exist_ok=True)
            new_file_path.write_bytes(the_file)
            new_file_created = True

            cur.execute(
                """
                UPDATE Documents
                SET document_name = %s, file_path = %s
                WHERE document_id = %s;
                """,
                (file_name, str(new_file_path), document_id),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        if new_file_created and new_file_path.is_file():
            new_file_path.unlink()
        raise

    if old_file_path.is_file():
        old_file_path.unlink()
    return True


def delete_meeting_and_documents(meeting_id: int) -> bool:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Get all meeting documents
            cur.execute(
                "SELECT d.document_id, d.file_path FROM Documents d JOIN MeetingDocuments md ON d.document_id = md.document_id WHERE md.meeting_id = %s;",
                (meeting_id,),
            )
            meeting_doc_rows = cur.fetchall()

            # Get all division documents (via study_period_id)
            cur.execute(
                "SELECT d.document_id, d.file_path FROM Documents d JOIN DivisionDocuments dd ON d.document_id = dd.document_id JOIN Meetings m ON dd.study_period_id = m.study_period_id WHERE m.meeting_id = %s;",
                (meeting_id,),
            )
            division_doc_rows = cur.fetchall()

            # Delete meeting documents
            for doc_id, _ in meeting_doc_rows:
                cur.execute(
                    "DELETE FROM MeetingDocuments WHERE document_id = %s;", (doc_id,)
                )
                cur.execute("DELETE FROM Documents WHERE document_id = %s;", (doc_id,))

            # Delete division documents
            for doc_id, _ in division_doc_rows:
                cur.execute(
                    "DELETE FROM DivisionDocuments WHERE document_id = %s;", (doc_id,)
                )
                cur.execute("DELETE FROM Documents WHERE document_id = %s;", (doc_id,))

            # Delete document requires
            cur.execute(
                "DELETE FROM DocumentRequire WHERE meeting_id = %s;", (meeting_id,)
            )

            # Delete sent-mail records (the FK also cascades; explicit for
            # symmetry with the rest of this function)
            cur.execute(
                "DELETE FROM SentMails WHERE meeting_id = %s;", (meeting_id,)
            )

            # Delete meeting
            cur.execute("DELETE FROM Meetings WHERE meeting_id = %s;", (meeting_id,))

        conn.commit()
    except Exception:
        logger.exception("delete_meeting_and_documents(%s) failed", meeting_id)
        conn.rollback()
        raise

    # Remove files only after the DB state is committed - a failed commit
    # must not orphan rows pointing at deleted files.
    for _, file_path in meeting_doc_rows + division_doc_rows:
        if file_path and Path(file_path).is_file():
            Path(file_path).unlink()
    return True
