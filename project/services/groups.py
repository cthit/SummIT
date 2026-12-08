import logging
import os

from ..domain.documents import DivisionDocumentTypes
from ..gamma import GammaService as gs

logger = logging.getLogger(__name__)

FALLBACK_GROUPS = [
    ("dev-group-id-styrit", "styrit", "styrIT"),
    ("dev-group-id-digit", "digit", "digIT"),
    ("dev-group-id-devit", "devit", "DevIT"),
]


def get_super_group_map() -> dict[str, tuple[str, str]]:
    return {
        entry.super_group.id: (
            entry.super_group.name,
            entry.super_group.pretty_name,
        )
        for entry in gs.get_all_super_groups()
    }


def get_groups():
    whitelist_str = os.getenv("ACTIVE_GROUPS_WHITELIST", "").strip()
    whitelist = (
        {group_id.strip() for group_id in whitelist_str.split(",") if group_id.strip()}
        if whitelist_str
        else None
    )

    if not whitelist:
        return FALLBACK_GROUPS

    try:
        entries = gs.get_all_super_groups()

        if not entries:
            raise ValueError("No super groups returned from Gamma blob endpoint")

        filtered_groups = [
            (
                entry.super_group.id,
                entry.super_group.name,
                entry.super_group.pretty_name,
            )
            for entry in entries
            if entry.super_group.id in whitelist
            and entry.super_group.type == "committee"
        ]

        if not filtered_groups:
            available_ids = [entry.super_group.id for entry in entries]
            logger.error(
                "No groups matched whitelist. Available group IDs: %s", available_ids
            )
            raise ValueError("No matching groups found in whitelist")

        return filtered_groups

    except Exception:
        logger.exception("Failed to fetch groups from Gamma")

    logger.warning("Using fallback groups")
    return FALLBACK_GROUPS


def get_meeting_form_data():
    groups = get_groups()
    return {
        "groups": [
            {"id": group_id, "name": group_name, "pretty_name": group_pretty_name}
            for group_id, group_name, group_pretty_name in groups
        ],
        "division_doc_types": list(DivisionDocumentTypes),
    }


def get_group_id_to_name_map():
    return {group_id: group_name for group_id, group_name, _ in get_groups()}
