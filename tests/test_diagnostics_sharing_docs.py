"""No document may ask a user to share a whole diagnostics file (issue #288).

Core puts another entry's repair text in the file, outside the ``data``
section, so only that section is safe to ask for.
"""

from __future__ import annotations

import re
from pathlib import Path

from custom_components.abcemergency import diagnostics

ROOT = Path(__file__).resolve().parent.parent
DOCUMENTS = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
ASKS = re.compile(
    r"report it with|include this|attach|diagnostics download|download diagnostics to",
    re.IGNORECASE,
)
FALSE_CLAIMS = ("Cached incident data", "API response information", "to see polygon data")
RAW_SHARING = re.compile(
    r"share only the `data` section|report it with the `data` section|"
    r"include this as part of the `data` section",
    re.IGNORECASE,
)


def test_every_request_to_share_names_the_data_section() -> None:
    """Each line that asks for diagnostics limits the request to ``data``."""
    asks = [
        (path.name, line)
        for path in DOCUMENTS
        for line in path.read_text().splitlines()
        if ASKS.search(line)
    ]

    assert asks
    assert [ask for ask in asks if "`data` section" not in ask[1]] == []


def test_no_document_claims_content_the_download_does_not_have() -> None:
    """The download holds no incidents, API responses or polygons."""
    text = "\n".join(path.read_text() for path in DOCUMENTS)

    assert [claim for claim in FALSE_CLAIMS if claim in text] == []


def test_active_sharing_guidance_uses_isolated_summary() -> None:
    """Do not ask for raw diagnostics, even a subsection of the download."""
    templates = sorted((ROOT / ".github/ISSUE_TEMPLATE").glob("*.yml"))
    assert [path for path in [*DOCUMENTS, *templates] if RAW_SHARING.search(path.read_text())] == []
    guide = (ROOT / "docs/troubleshooting.md").read_text()
    assert 'python3 -I scripts/diagnostics_summary.py < "path/to/diagnostics.json"' in guide
    assert "omits `selected_state`, incident counts, and marker registry details" in guide


def test_module_docstring_limits_its_privacy_claim_to_data() -> None:
    """The allowlist covers what the integration returns, not the served file."""
    docstring = diagnostics.__doc__ or ""

    assert "``data`` section" in docstring
    assert "#288" in docstring
