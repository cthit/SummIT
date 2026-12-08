import logging

from ..database import get_db

logger = logging.getLogger(__name__)


def get_missing_document_requires(meeting_id: int) -> dict[str, list[str]]:
    """Required division documents each group has NOT yet uploaded for the
    meeting's study period. Same shape as get_document_requires."""
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT dr.gamma_owner_id, dt.type_name
            FROM DocumentRequire dr
            JOIN DivisionDocumentTypes dt ON dr.document_type_id = dt.type_id
            JOIN Meetings m ON dr.meeting_id = m.meeting_id
            WHERE dr.meeting_id = %s
              AND NOT EXISTS (
                SELECT 1
                FROM DivisionDocuments dd
                JOIN Documents d ON d.document_id = dd.document_id
                WHERE dd.type_id = dr.document_type_id
                  AND dd.study_period_id = m.study_period_id
                  AND d.gamma_owner_id = dr.gamma_owner_id
              );
            """,
            (meeting_id,),
        )
        rows = cur.fetchall()

    result: dict[str, list[str]] = {}
    for group_id, doc_type in rows:
        result.setdefault(group_id, []).append(doc_type)
    return result


def get_liberation_requires() -> list[dict]:
    """Liberation requirements, one entry per required yearly group:
    [{super_group_id, group_name, group_pretty_name, doc_types}].

    group_name identifies the responsible sitting group (digit25);
    super_group_id is the owner id its uploads are stored under.
    """
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT lr.gamma_owner_id, lr.group_name,
                   lr.group_pretty_name, lt.type_name
            FROM LiberationRequire lr
            JOIN LiberationDocumentTypes lt ON lr.document_type_id = lt.type_id
            ORDER BY lr.group_name;
            """
        )
        rows = cur.fetchall()

    by_group: dict[str, dict] = {}
    for super_id, group_name, pretty_name, doc_type in rows:
        entry = by_group.setdefault(
            group_name,
            {
                "super_group_id": super_id,
                "group_name": group_name,
                "group_pretty_name": pretty_name,
                "doc_types": [],
            },
        )
        entry["doc_types"].append(doc_type)
    return list(by_group.values())


def set_liberation_require(
    super_group_id: str,
    group_name: str,
    group_pretty_name: str,
    doc_type_name: str,
) -> bool:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # The super-group owns the uploads; make sure it exists as an
            # owner so the FK holds
            cur.execute(
                "INSERT INTO DocumentOwners (gamma_owner_id) VALUES (%s) ON CONFLICT DO NOTHING;",
                (super_group_id,),
            )
            cur.execute(
                "INSERT INTO Committees (gamma_group_id) VALUES (%s) ON CONFLICT DO NOTHING;",
                (super_group_id,),
            )

            # Get or create the type row (rows are otherwise created lazily
            # on first upload)
            cur.execute(
                "SELECT type_id FROM LiberationDocumentTypes WHERE type_name = %s;",
                (doc_type_name,),
            )
            row = cur.fetchone()
            if not row:
                cur.execute(
                    "INSERT INTO LiberationDocumentTypes (type_name) VALUES (%s) RETURNING type_id;",
                    (doc_type_name,),
                )
                row = cur.fetchone()

            cur.execute(
                """
                INSERT INTO LiberationRequire
                    (gamma_owner_id, group_name, group_pretty_name, document_type_id)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (group_name, document_type_id) DO NOTHING;
                """,
                (super_group_id, group_name, group_pretty_name, row[0]),
            )
        conn.commit()
        return True
    except Exception:
        logger.exception("set_liberation_require failed")
        conn.rollback()
        raise


def remove_liberation_require(group_name: str) -> bool:
    """Remove all liberation requirements for one yearly group."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM LiberationRequire WHERE group_name = %s;",
                (group_name,),
            )
            removed = cur.rowcount > 0
        conn.commit()
        return removed
    except Exception:
        logger.exception("remove_liberation_require failed")
        conn.rollback()
        raise


def get_missing_liberation_documents() -> list[dict]:
    """Requirements with what is still missing, one entry per yearly group:
    [{super_group_id, group_name, group_pretty_name, missing}].

    Uploads are matched by the super-group owner id, since that is how
    documents are stored.
    """
    requires = get_liberation_requires()
    if not requires:
        return []

    super_ids = list({r["super_group_id"] for r in requires})
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.gamma_owner_id, lr.group_name, lt.type_name
            FROM Documents d
            JOIN LiberationDocuments ld ON d.document_id = ld.document_id
            JOIN LiberationDocumentTypes lt ON ld.type_id = lt.type_id
            JOIN LiberationRequire lr
              ON lr.group_name = ld.group_name
             AND lr.document_type_id = ld.type_id
            WHERE d.gamma_owner_id = ANY(%s);
            """,
            (super_ids,),
        )
        uploaded = cur.fetchall()

    uploaded_by_owner: dict[str, set[str]] = {}
    for owner_id, group_name, type_name in uploaded:
        uploaded_by_owner.setdefault(group_name, set()).add(type_name)

    result = []
    for req in requires:
        uploaded_types = uploaded_by_owner.get(req["group_name"], set())
        missing = [t for t in req["doc_types"] if t not in uploaded_types]
        if missing:
            result.append({**req, "missing": missing})
    return result


def get_document_requires(meeting_id: int) -> dict[str, list[str]]:
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT dt.type_name, dr.gamma_owner_id
            FROM DocumentRequire dr
            JOIN DivisionDocumentTypes dt ON dr.document_type_id = dt.type_id
            WHERE dr.meeting_id = %s;
            """,
            (meeting_id,),
        )
        rows = cur.fetchall()

    # Return dict: {group_id: [doc_type1, doc_type2, ...]}
    result = {}
    for doc_type, group_id in rows:
        if group_id not in result:
            result[group_id] = []
        result[group_id].append(doc_type)
    return result


def set_document_require(meeting_id: int, group_id: str, doc_type_name: str) -> bool:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Ensure document owner exists
            cur.execute(
                "INSERT INTO DocumentOwners (gamma_owner_id) VALUES (%s) ON CONFLICT DO NOTHING;",
                (group_id,),
            )
            cur.execute(
                "INSERT INTO Committees (gamma_group_id) VALUES (%s) ON CONFLICT DO NOTHING;",
                (group_id,),
            )

            # Get type_id
            cur.execute(
                "SELECT type_id FROM DivisionDocumentTypes WHERE type_name = %s;",
                (doc_type_name,),
            )
            row = cur.fetchone()
            if not row:
                # Create the type if it doesn't exist
                cur.execute(
                    "INSERT INTO DivisionDocumentTypes (type_name) VALUES (%s) RETURNING type_id;",
                    (doc_type_name,),
                )
                row = cur.fetchone()

            type_id = row[0]

            # Insert requirement
            cur.execute(
                "INSERT INTO DocumentRequire (document_type_id, meeting_id, gamma_owner_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING;",
                (type_id, meeting_id, group_id),
            )
        conn.commit()
        return True
    except Exception:
        logger.exception("set_document_require failed")
        conn.rollback()
        raise


def remove_document_require(meeting_id: int, group_id: str, doc_type_name: str) -> bool:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Get type_id
            cur.execute(
                "SELECT type_id FROM DivisionDocumentTypes WHERE type_name = %s;",
                (doc_type_name,),
            )
            row = cur.fetchone()
            if not row:
                return False

            type_id = row[0]

            # Delete requirement
            cur.execute(
                "DELETE FROM DocumentRequire WHERE document_type_id = %s AND meeting_id = %s AND gamma_owner_id = %s;",
                (type_id, meeting_id, group_id),
            )
        conn.commit()
        return True
    except Exception:
        logger.exception("remove_document_require failed")
        conn.rollback()
        raise
