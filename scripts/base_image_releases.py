#!/usr/bin/env python3
"""
Each base image's tag in the Dockerfile names the release its digest holds
(#1008).

    scripts/base_image_releases.py     # asks each pinned image; exit 1 on a difference

A `FROM` names its base image twice: `python:3.13.18-slim@sha256:<digest>`.
Docker builds from the digest alone and never reads the tag beside it, so a
tag that says another release (a hand edit, a merge) builds and runs all
the same, and the Dockerfile then names a Python or a Node the image doesn't
have. Start9's packaging guide asks for the exact release in every `FROM`
(recipe-prebuilt-image.md), and a reader takes the tag at its word.

This runs each pinned image by its digest and asks it its version, so it
needs Docker and the registry: CI's "Docker image + container smoke" job
and `make docker-smoke` run it. backend/tests/test_pinning.py checks the
tags' shape, and this file's reading of the Dockerfile, without either.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"
FROM = re.compile(
    r"^FROM\s+(?:--platform=\S+\s+)?(?P<name>[^\s@:]+):(?P<tag>[^\s@]+)@(?P<digest>sha256:[0-9a-f]{64})", re.M)
RELEASE = re.compile(r"\d+\.\d+\.\d+")
# How each base image says which release it is
VERSION_COMMAND = {"python": ["python", "--version"], "node": ["node", "--version"]}


class BaseImage(NamedTuple):
    name: str
    tag: str
    digest: str

    @property
    def release(self) -> str | None:
        """The release the tag names: 3.13.18 of 3.13.18-slim; None for a series (3.13-slim)."""
        found = RELEASE.match(self.tag)
        return found.group(0) if found else None


def base_images(dockerfile: str) -> list[BaseImage]:
    return [BaseImage(**found.groupdict()) for found in FROM.finditer(dockerfile)]


def differences(images: list[BaseImage], held_release: Callable[[BaseImage], str]) -> list[str]:
    """One line for each image whose tag doesn't name the release `held_release` finds in it."""
    found = []
    for image in images:
        held = held_release(image)
        if image.release != held:
            found.append(f"{image.name}:{image.tag} names {image.release or 'no exact release'}, "
                         f"but {image.digest[:19]}… holds {held}")
    return found


def release_in(image: BaseImage) -> str:
    """The release the pinned image says it is, asked of the image itself."""
    command = VERSION_COMMAND.get(image.name)
    if command is None:
        sys.exit(f"{image.name}: say in VERSION_COMMAND how this base image tells its release")
    # Only what the image prints is read: Docker's own words (a pull, an
    # error from the registry) go to the log as they are
    asked = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", command[0], f"{image.name}@{image.digest}", *command[1:]],
        stdout=subprocess.PIPE, text=True)
    if asked.returncode != 0:
        sys.exit(f"{image.name}@{image.digest}: docker run failed ({asked.returncode}), so its release isn't known")
    said = asked.stdout
    found = RELEASE.search(said)
    if found is None:
        sys.exit(f"{image.name}@{image.digest}: no release in what it said: {said!r}")
    return found.group(0)


def main() -> int:
    images = base_images(DOCKERFILE.read_text())
    if not images:
        sys.exit("no FROM with a tag and a digest in the Dockerfile")
    found = differences(images, release_in)
    for line in found:
        print(f"✗ {line}")
    if not found:
        named = ", ".join(f"{image.name} {image.release}" for image in images)
        print(f"✓ {named}: each tag names its digest's release")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
