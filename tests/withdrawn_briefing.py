"""Read the withdrawn #281 example for historical regressions, never installation."""

from pathlib import Path


def historical_briefing() -> str:
    """Recover only the original fenced test block, not any current examples."""
    lines = (Path(__file__).parent / "fixtures/withdrawn_briefing.txt").read_text().splitlines()
    return "\n".join(line[2:] for line in lines[1:])
