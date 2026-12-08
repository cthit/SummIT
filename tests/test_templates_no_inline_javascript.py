import re
from pathlib import Path


TEMPLATE_DIR = Path(__file__).parents[1] / "project" / "templates"
INLINE_SCRIPT = re.compile(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>", re.IGNORECASE)
SCRIPT_BODY = re.compile(
    r"<script\b[^>]*\bsrc\s*=[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL
)
INLINE_HANDLER = re.compile(r"\bon[a-z][a-z0-9_-]*\s*=", re.IGNORECASE)


def test_templates_only_reference_external_javascript() -> None:
    for template in TEMPLATE_DIR.rglob("*.html"):
        source = template.read_text(encoding="utf-8")

        assert not INLINE_SCRIPT.search(source), f"Inline script in {template}"
        assert all(not body.strip() for body in SCRIPT_BODY.findall(source)), (
            f"Inline code in external script tag in {template}"
        )
        assert not INLINE_HANDLER.search(source), (
            f"Inline event handler in {template}"
        )
