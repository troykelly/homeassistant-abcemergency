"""Historical inputs for #178 and #190, not installation examples."""

from pathlib import Path


def historical_summaries() -> str:
    """Read only the quarantined examples withdrawn for #278."""
    path = Path(__file__).parent / "fixtures/withdrawn_summaries.txt"
    return "\n".join(line[2:] for line in path.read_text().splitlines()[1:])
