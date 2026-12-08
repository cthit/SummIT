# Minutes keeps its previous group set until that type's upload slice.
POLICY = {
    "authenticated": frozenset({"upload:meeting:motion"}),
    "groups": {
        "motespresidit": frozenset(
            {
                "admin:pages",
                "documents:early_access",
                "uploads:deadline_override",
                "upload:meeting:minutes",
                "upload:division:any_required_group",
                "upload:meeting:proposition",
            }
        ),
        "styrit": frozenset(
            {
                "admin:pages",
                "documents:early_access",
                "uploads:deadline_override",
                "upload:meeting:minutes",
                "upload:meeting:proposition",
            }
        ),
        "revisit": frozenset(
            {
                "documents:early_access",
                "upload:meeting:minutes",
            }
        ),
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
