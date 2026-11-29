#!/usr/bin/env python3
"""
The digest of BitcoinTX's released image, written beside its tag in the
copy of the StartOS package that goes to the mirror (#1009; the owner's
choice, 2026-11-29).

    scripts/image_digest.py ghcr.io/digimonk73/btctx-mcp:v2.0.3   # prints sha256:...
    scripts/image_digest.py --write <mirror>/startos/manifest/index.ts

Start9 builds its package from the mirror days after our release, fetching
the image the manifest names. A tag can be pointed at another image later;
with the digest (`image:tag@sha256:<digest>`, Start9's
recipe-prebuilt-image.md, "Verify the image") their build carries the image
our release published, or fails. `startos/` in this repository keeps the
plain tag: the digest exists only once the image is published, after the
version pull request has merged, and CI packs with an image it builds
itself (docs/STARTOS-PACKAGE.md, "The image's digest").

The digest is the manifest list's (the multi-arch index), never one
architecture's, which wouldn't select the other. It is worked out here from
the bytes the registry sends (their SHA-256), compared with the registry's
own header, and the list must hold both linux/amd64 and linux/arm64.

--write changes the file's one dockerTag line and prints it. It refuses a
file without exactly one such line naming BitcoinTX's image at a released
version. A line that already carries a digest must carry this one. Anything
it can't do exits 1 with the reason, before the caller pushes anything.

IMAGE_REGISTRY_URL  the registry's address, to try it against a local
                    stand-in (default: https://<the image's registry>)
"""

import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

IMAGE = re.compile(r"(?P<registry>ghcr\.io)/(?P<repository>digimonk73/btctx-mcp):(?P<tag>v\d+\.\d+\.\d+)")
TAG_LINE = re.compile(r"^(?P<before>\s+dockerTag: ')(?P<image>[^'@\s]+)(?P<digest>@sha256:[0-9a-f]{64})?(?P<after>',)$",
                      re.MULTILINE)
INDEX_TYPES = ("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json")
PLATFORMS = {("linux", "amd64"), ("linux", "arm64")}
TIMEOUT = 30


class Refused(Exception):
    """Why no digest is given."""


def _get(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    """One GET: its status, its headers (lower-case names) and its body."""
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            return answer.status, {name.lower(): value for name, value in answer.headers.items()}, answer.read()
    except urllib.error.HTTPError as refused:
        return refused.code, {name.lower(): value for name, value in refused.headers.items()}, refused.read()
    except (urllib.error.URLError, OSError) as failed:
        raise Refused(f"can't reach {url.split('/')[2]}: {getattr(failed, 'reason', failed)}") from None


def _token(challenge: str, get) -> str:
    """The anonymous pull token a registry's 401 asks for (its
    WWW-Authenticate: Bearer realm, service and scope)."""
    asked = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
    if not challenge.lower().startswith("bearer ") or "realm" not in asked:
        raise Refused("the registry asks for a sign-in this script doesn't know")
    query = "&".join(f"{name}={asked[name]}" for name in ("service", "scope") if name in asked)
    status, _, body = get(f"{asked['realm']}?{query}", {})
    try:
        token = json.loads(body)["token"] if status == 200 else None
    except (ValueError, KeyError, TypeError):
        token = None
    if not isinstance(token, str) or not token:
        raise Refused("the registry gave no pull token")
    return token


def index_digest(image: str, get=_get) -> str:
    """`sha256:<digest>` of `image`'s manifest list, checked as the module's
    docstring says."""
    named = IMAGE.fullmatch(image)
    if named is None:
        raise Refused(f"{image} isn't BitcoinTX's image at a released version (ghcr.io/digimonk73/btctx-mcp:vX.Y.Z)")
    registry = os.environ.get("IMAGE_REGISTRY_URL") or f"https://{named['registry']}"
    url = f"{registry.rstrip('/')}/v2/{named['repository']}/manifests/{named['tag']}"
    headers = {"Accept": ", ".join(INDEX_TYPES)}
    status, answered, body = get(url, headers)
    if status == 401:
        token = _token(answered.get("www-authenticate", ""), get)
        status, answered, body = get(url, {**headers, "Authorization": f"Bearer {token}"})
    if status == 404:
        raise Refused(f"the registry has no {image}: is the image published yet?")
    if status != 200:
        raise Refused(f"the registry answered {status} for {image}")
    if answered.get("content-type", "").split(";")[0].strip() not in INDEX_TYPES:
        raise Refused(f"{image} isn't a manifest list (multi-arch index): {answered.get('content-type')}")
    digest = "sha256:" + hashlib.sha256(body).hexdigest()
    theirs = answered.get("docker-content-digest")
    if theirs is not None and theirs != digest:
        raise Refused(f"the registry says {theirs} for {image}, its bytes are {digest}")
    try:
        listed = {(entry["platform"]["os"], entry["platform"]["architecture"]) for entry in json.loads(body)["manifests"]}
    except (ValueError, KeyError, TypeError):
        raise Refused(f"{image}'s manifest list can't be read") from None
    if not PLATFORMS <= listed:
        missing = ", ".join(sorted("/".join(platform) for platform in PLATFORMS - listed))
        raise Refused(f"{image}'s manifest list lacks {missing}")
    return digest


def write_digest(manifest: Path, get=_get) -> str:
    """Put the digest on `manifest`'s one dockerTag line; the line, as written."""
    text = manifest.read_text(encoding="utf-8")
    lines = TAG_LINE.findall(text)
    if len(lines) != 1 or text.count("dockerTag") != 1:
        raise Refused(f"{manifest} doesn't have exactly one dockerTag line as the package writes it")
    found = TAG_LINE.search(text)
    digest = index_digest(found["image"], get)
    if found["digest"] and found["digest"] != f"@{digest}":
        raise Refused(f"{manifest} carries {found['digest'][1:]}, the registry's is {digest}")
    line = f"{found['before']}{found['image']}@{digest}{found['after']}"
    manifest.write_text(text[:found.start()] + line + text[found.end():], encoding="utf-8")
    return line.strip()


def main() -> int:
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--write":
            print(write_digest(Path(sys.argv[2])))
        elif len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
            print(index_digest(sys.argv[1]))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except Refused as why:
        print(f"image_digest.py: {why}", file=sys.stderr)
        return 1
    except OSError as failed:
        print(f"image_digest.py: {failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
