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
