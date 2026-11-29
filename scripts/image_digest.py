#!/usr/bin/env python3
"""
The digest of BitcoinTX's released image, written beside its tag in the
copy of the StartOS package that goes to the mirror (#1009; the owner's
choice, 2026-11-29).

    scripts/image_digest.py ghcr.io/digimonk73/btctx-mcp:v2.0.3   # prints sha256:...
    scripts/image_digest.py --write <copy>/startos/manifest/index.ts [--held <the mirror's manifest> [--theirs <Start9's>]]
    scripts/image_digest.py --plain < manifest/index.ts            # the manifest as startos/ has it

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

--write changes the file's one dockerTag and prints it. With the digest
the value passes the line's width, so it goes on a line of its own, as the
package's formatter writes it: a `make` by hand formats the package (ours
at a release, a reviewer's), and must find nothing to change. It refuses a
file without exactly one dockerTag naming BitcoinTX's image at a released
version. Anything it can't do exits 1 with the reason, before the caller
commits or pushes anything.

--held names the manifest the mirror has now, --theirs the one on Start9's
fork. A tag the mirror doesn't have yet is new: it gets its digest,
whatever anyone's fork says. For a tag the mirror already has, a line
already there decides: Start9's when their fork has that tag too (they
merge ours, then may change it), else the mirror's own.
- With a digest: the registry must still give that one. Another means the
  tag was moved, or Start9 wrote another digest: it stops, for a person to
  look, and never writes the new one over it.
- Without a digest: the line stays as it is. So a docs-only sync never
  changes the manifest (it would set off a build on the mirror), and a
  digest Start9 took off for a version stays off for it.

--plain is the other way, without the registry: the manifest on stdin with
the digest of BitcoinTX's image taken out, its tag back on its line, as
startos/ has it. So scripts/start9-pull.sh compares what Start9 changed
with startos/'s own lines. Anything else goes through as it is, byte for
byte.

IMAGE_REGISTRY_URL  a stand-in for the registry on this computer
                    (http://127.0.0.1:<port> or http://localhost:<port>),
                    for the tests; any other value is refused
"""

import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

IMAGE = re.compile(r"(?P<registry>ghcr\.io)/(?P<repository>digimonk73/btctx-mcp):(?P<tag>v[0-9]+\.[0-9]+\.[0-9]+)")
# The tag on dockerTag's own line, or on the next line when the digest makes it too long for one
TAG_LINE = re.compile(r"^(?P<indent>[ \t]+)dockerTag:(?: |\n[ \t]+)'(?P<image>[^'@\s]+)(?P<digest>@sha256:[0-9a-f]{64})?',$",
                      re.MULTILINE)
INDEX_TYPES = ("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json")
PLATFORMS = {("linux", "amd64"), ("linux", "arm64")}
STAND_IN = re.compile(r"http://(127\.0\.0\.1|localhost):[0-9]+/?")
TIMEOUT = 30
TRIES = 3  # a registry's passing 5xx, 429 or dropped connection shouldn't turn a release's job red
PAUSE = 2
KEPT = ("kept without a digest, as the mirror or Start9's fork has this tag: "
        "one is written when a version first reaches the mirror")


class Refused(Exception):
    """Why no digest is given."""


def _get_once(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            return answer.status, {name.lower(): value for name, value in answer.headers.items()}, answer.read()
    except urllib.error.HTTPError as refused:
        return refused.code, {name.lower(): value for name, value in refused.headers.items()}, refused.read()


def _get(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    """A GET: its status, its headers (lower-case names) and its body. Asked
    again when the registry is busy or the connection drops."""
    for left in range(TRIES - 1, -1, -1):
        try:
            status, answered, body = _get_once(url, headers)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as failed:
            if left == 0:
                where = urllib.parse.urlsplit(url).netloc or url
                raise Refused(f"can't reach {where}: {getattr(failed, 'reason', failed)}") from None
        else:
            if left == 0 or (status < 500 and status != 429):
                return status, answered, body
        time.sleep(PAUSE)
    raise AssertionError("unreachable")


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
    if registry != f"https://{named['registry']}" and not STAND_IN.fullmatch(registry):
        raise Refused(f"IMAGE_REGISTRY_URL is {registry}: only a stand-in on this computer is taken (unset it)")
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


def _the_tag(text: str, where: str) -> re.Match:
    """The text's one dockerTag, as the package writes it."""
    if len(TAG_LINE.findall(text)) != 1 or text.count("dockerTag") != 1:
        raise Refused(f"{where} doesn't have exactly one dockerTag as the package writes it")
    return TAG_LINE.search(text)


def _held_digest(held: Path | None, image: str) -> str | None:
    """What the mirror's manifest has beside `image`'s tag: its digest, ""
    for the tag alone, None when it names another tag or there is none."""
    if held is None or not held.is_file():
        return None
    for found in TAG_LINE.finditer(held.read_text(encoding="utf-8", errors="replace")):
        if found["image"] == image:
            return (found["digest"] or "")[1:]
    return None


def write_digest(manifest: Path, held: Path | None = None, theirs: Path | None = None, get=_get) -> str:
    """Put the digest beside `manifest`'s one dockerTag, as the module's
    docstring says; what the line now says."""
    text = manifest.read_text(encoding="utf-8")
    found = _the_tag(text, str(manifest))
    image = found["image"]
    if found["digest"]:
        raise Refused(f"{manifest} already carries a digest: startos/ keeps the tag alone")
    if IMAGE.fullmatch(image) is None:
        raise Refused(f"{image} isn't BitcoinTX's image at a released version (ghcr.io/digimonk73/btctx-mcp:vX.Y.Z)")
    was, whose = _held_digest(held, image), "the mirror"
    if was is not None and _held_digest(theirs, image) is not None:
        was, whose = _held_digest(theirs, image), "Start9's fork"
    if was == "":
        return f"dockerTag: '{image}', {KEPT}"
    digest = index_digest(image, get)
    if was is not None and was != digest:
        raise Refused(f"{whose} has {was} for {image}, the registry now gives {digest}: "
                      "the tag was moved, or Start9 wrote another digest. Nothing is written: look first")
    tag = f"'{image}@{digest}',"
    written = f"{found['indent']}dockerTag:\n{found['indent']}  {tag}"
    manifest.write_text(text[:found.start()] + written + text[found.end():], encoding="utf-8")
    return f"dockerTag: {tag}"


def without_digest(text: str) -> str:
    """`text` with the digest of BitcoinTX's image taken out of each
    dockerTag that has one, the tag back on its line."""
    def plain(found: re.Match) -> str:
        if found["digest"] is None or IMAGE.fullmatch(found["image"]) is None:
            return found[0]
        return f"{found['indent']}dockerTag: '{found['image']}',"
    return TAG_LINE.sub(plain, text)


def _plain(raw: bytes) -> bytes:
    """--plain on a file's bytes. One that isn't UTF-8 keeps every such
    byte (surrogateescape): its digest still goes."""
    return without_digest(raw.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")


def _paths(args: list[str]) -> dict[str, Path] | None:
    """--write's arguments: the file, then --held and --theirs with theirs, in that order."""
    names = ["--write", "--held", "--theirs"][:len(args) // 2]
    if len(args) not in (2, 4, 6) or args[0::2] != names:
        return None
    return {name[2:]: Path(value) for name, value in zip(args[0::2], args[1::2])}


def main() -> int:
    args = sys.argv[1:]
    try:
        if args[:1] == ["--write"] and _paths(args) is not None:
            paths = _paths(args)
            print(write_digest(paths["write"], paths.get("held"), paths.get("theirs")))
        elif args == ["--plain"]:
            sys.stdout.buffer.write(_plain(sys.stdin.buffer.read()))
        elif len(args) == 1 and not args[0].startswith("-"):
            print(index_digest(args[0]))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except Refused as why:
        print(f"image_digest.py: {why}", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError) as failed:
        print(f"image_digest.py: {failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
