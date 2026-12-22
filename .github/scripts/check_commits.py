"""Fail if a commit subject in BASE..HEAD is not a Conventional Commit (CLAUDE.md, Git)."""

from __future__ import annotations

import re
import subprocess
import sys

TYPES = "feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert|bench"
PATTERN = re.compile(rf"^({TYPES})(\([a-z0-9._/-]+\))?!?: \S.{{0,98}}$")
MERGE = re.compile(r"^Merge (branch|pull request|remote-tracking branch) ")


def main(base: str, head: str) -> int:
    out = subprocess.run(
        ["git", "log", "--format=%H %s", f"{base}..{head}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    bad = []
    for line in out.splitlines():
        sha, _, subject = line.partition(" ")
        if not (PATTERN.match(subject) or MERGE.match(subject)):
            bad.append(f"{sha[:8]} {subject}")
    for item in bad:
        print(f"::error::not a Conventional Commit: {item}")
    if bad:
        print(f"Allowed types: {TYPES.replace('|', ', ')}. Example: 'feat(engine): add X'")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
