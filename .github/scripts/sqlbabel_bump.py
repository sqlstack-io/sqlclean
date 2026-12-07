"""Move every SQLBabel crate in Cargo.toml to the newest SQLBabel release on PyPI.

The target is the newest `sqlbabel` version on PyPI, built from the tag `v<version>`, so the
crates only follow a release whose Python package also exists. Writes `version=`, `rev=` and
`changed=` lines to GITHUB_OUTPUT (or stdout) and leaves Cargo.toml untouched unless the target is
newer than the release it pins: a pin already current, or on an unreleased or newer commit, stays.
Cargo.lock is refreshed by the caller.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPOSITORY: str = "https://github.com/sqlstack-io/sqlbabel"
PYPI_URL: str = "https://pypi.org/pypi/sqlbabel/json"
PIN: re.Pattern[str] = re.compile(
    r'(git = "https://github\.com/sqlstack-io/sqlbabel\.git", rev = ")([0-9a-f]{40})(")'
)


def newest_release() -> str:
    """The newest SQLBabel version published on PyPI."""
    with urllib.request.urlopen(PYPI_URL, timeout=30) as response:
        return json.load(response)["info"]["version"]


def release_version(rev: str) -> tuple[int, ...] | None:
    """The version of the SQLBabel release tag `v<version>` that points at `rev`, if any."""
    listing: str = subprocess.run(
        ["git", "ls-remote", "--tags", REPOSITORY, "v*"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for line in listing.splitlines():
        commit, ref = line.split("\t")
        tag: str = ref.removeprefix("refs/tags/v").removesuffix("^{}")
        if commit == rev and re.fullmatch(r"\d+(\.\d+)*", tag):
            return version_key(tag)
    return None


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def tag_commit(version: str) -> str:
    """The commit the release tag `v<version>` points at, peeled when the tag is annotated."""
    tag: str = f"refs/tags/v{version}"
    listing: str = subprocess.run(
        ["git", "ls-remote", REPOSITORY, tag, f"{tag}^{{}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    refs: dict[str, str] = dict(reversed(line.split("\t")) for line in listing.splitlines() if line)
    commit: str | None = refs.get(f"{tag}^{{}}", refs.get(tag))
    if commit is None:
        raise SystemExit(f"SQLBabel {version} is on PyPI but {REPOSITORY} has no tag v{version}.")
    return commit


def main() -> int:
    manifest: Path = Path(sys.argv[1] if len(sys.argv) > 1 else "Cargo.toml")
    text: str = manifest.read_text(encoding="utf-8")
    matches: list[str] = [match.group(2) for match in PIN.finditer(text)]
    if len(matches) != text.count("sqlstack-io/sqlbabel"):
        raise SystemExit(f"{manifest} pins a SQLBabel crate in a form this script cannot move.")
    pinned: set[str] = set(matches)
    if len(pinned) != 1:
        raise SystemExit(f"{manifest} must pin every SQLBabel crate to one rev; found {pinned}.")
    version: str = newest_release()
    rev: str = tag_commit(version)
    current: tuple[int, ...] | None = release_version(next(iter(pinned)))
    changed: bool = rev not in pinned and current is not None and current < version_key(version)
    if rev not in pinned and not changed:
        print(
            f"Cargo.toml pins an unreleased or newer SQLBabel commit; {version} would not move it."
        )
    if changed:
        manifest.write_text(PIN.sub(rf"\g<1>{rev}\g<3>", text), encoding="utf-8")
    lines: str = f"version={version}\nrev={rev}\nchanged={str(changed).lower()}\n"
    output: str | None = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(lines)
    print(lines, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
