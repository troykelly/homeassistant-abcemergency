"""Count history filenames and permission flags in a private, offline Linux copy."""

import os
import stat
import sys


def counts() -> tuple[int, int, int]:
    """Read only directory entries and metadata, never files or link targets."""
    total = recovery = readable = 0
    directory = os.open(".storage", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        marker = os.stat("core.config_entries", dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(marker.st_mode):
            raise ValueError
        for name in os.listdir(directory):  # noqa: PTH208 - use the open directory descriptor
            if not name.startswith("abcemergency_seen_incidents_"):
                continue
            mode = os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode
            if not stat.S_ISREG(mode):
                raise ValueError
            total += 1
            if ".corrupt." in name:
                recovery += 1
            if mode & (stat.S_IRGRP | stat.S_IROTH):
                readable += 1
    finally:
        os.close(directory)
    return total, recovery, readable


def main() -> int:
    """Report only aggregate counts, or a fixed failure without private paths."""
    try:
        if len(sys.argv) != 1 or not sys.platform.startswith("linux"):
            raise ValueError
        matching, recovery_names, group_or_other_read = counts()
    except (OSError, ValueError):
        print("History check incomplete. No counts available.", file=sys.stderr)
        return 1
    print(f"{matching=} {recovery_names=} {group_or_other_read=}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
