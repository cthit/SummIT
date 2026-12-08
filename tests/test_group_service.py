from types import SimpleNamespace

import project.services.groups as groups_service


def test_group_list_excludes_non_committees(monkeypatch):
    monkeypatch.setenv("ACTIVE_GROUPS_WHITELIST", "committee-1,society-8bit")
    entries = [
        SimpleNamespace(
            super_group=SimpleNamespace(
                id="committee-1",
                name="committee",
                pretty_name="Committee",
                type="committee",
            )
        ),
        SimpleNamespace(
            super_group=SimpleNamespace(
                id="society-8bit",
                name="8-bit",
                pretty_name="8-bit",
                type="society",
            )
        ),
    ]
    monkeypatch.setattr(groups_service.gs, "get_all_super_groups", lambda: entries)

    assert groups_service.get_groups() == [
        ("committee-1", "committee", "Committee")
    ]


def test_super_group_map_returns_name_and_pretty_name_by_id(monkeypatch):
    entries = [
        SimpleNamespace(
            super_group=SimpleNamespace(
                id="committee-1",
                name="committee",
                pretty_name="Committee",
            )
        )
    ]
    monkeypatch.setattr(groups_service.gs, "get_all_super_groups", lambda: entries)

    assert groups_service.get_super_group_map() == {
        "committee-1": ("committee", "Committee")
    }
