from ..database import get_db


def has_sent_mail(
    mail_type: str, meeting_id: int | None, gamma_owner_id: str | None
) -> bool:
    conn = get_db()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1 FROM SentMails
            WHERE mail_type = %s
              AND meeting_id IS NOT DISTINCT FROM %s
              AND gamma_owner_id IS NOT DISTINCT FROM %s;
            """,
            (mail_type, meeting_id, gamma_owner_id),
        )
        return cur.fetchone() is not None


def record_sent_mail(
    mail_type: str, meeting_id: int | None, gamma_owner_id: str | None
) -> None:
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if gamma_owner_id is not None:
                # Satisfy the FK even for groups that never uploaded
                # anything and never had a requirement set.
                cur.execute(
                    "INSERT INTO DocumentOwners (gamma_owner_id) VALUES (%s) ON CONFLICT DO NOTHING;",
                    (gamma_owner_id,),
                )
                cur.execute(
                    "INSERT INTO Committees (gamma_group_id) VALUES (%s) ON CONFLICT DO NOTHING;",
                    (gamma_owner_id,),
                )
            cur.execute(
                """
                INSERT INTO SentMails (mail_type, meeting_id, gamma_owner_id)
                VALUES (%s, %s, %s)
                ON CONFLICT ON CONSTRAINT sent_mails_unique DO NOTHING;
                """,
                (mail_type, meeting_id, gamma_owner_id),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
