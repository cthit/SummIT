"""To grant a permission, add it to ``authenticated`` for everyone signed in,
or to the group's set in ``POLICY``. Use the group's lowercase name.

To add a group not listed yet, create a new entry under ``groups``. For
example, to let ``sexit`` upload after the deadline, add::

    "sexit": frozenset({"uploads:deadline_override"}),

For a new meeting upload type, follow the instructions in documents.py
"""

POLICY = {
    "authenticated": frozenset(
        {
            "upload:meeting:motion",
            "upload:meeting:interpellation",
            "upload:meeting:other",
        }
    ),
    "groups": {
        "motespresidit": frozenset(
            {
                "admin:pages",
                "documents:early_access",
                "uploads:deadline_override",
                "upload:meeting:agenda",
                "upload:meeting:minutes",
                "upload:division:any_required_group",
                "upload:meeting:proposition",
                "upload:meeting:nominations",
                "upload:liberation:any_required_group",
            }
        ),
        "styrit": frozenset(
            {
                "admin:pages",
                "documents:early_access",
                "uploads:deadline_override",
                "upload:meeting:proposition",
            }
        ),
        "revisit": frozenset(
            {
                "documents:early_access",
            }
        ),
        "valleb": frozenset({"upload:meeting:nominations"}),
    },
}


def effective_capabilities(user, authenticated):
    if not authenticated:
        return frozenset()

    capabilities = set(POLICY["authenticated"])
    for group in (user or {}).get("groups", []):
        capabilities.update(POLICY["groups"].get(group.get("name"), ()))
    return frozenset(capabilities)


def has_capability(user, authenticated, capability):
    return capability in effective_capabilities(user, authenticated)
