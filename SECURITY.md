# Security policy

BitcoinTX holds people's tax records. If you find a security problem,
please report it privately, so it can be fixed before anyone can misuse it.

## Reporting a vulnerability

Use GitHub's private reporting:
**[Report a vulnerability](https://github.com/DigiMonk73/BTCTX-MCP/security/advisories/new)**
(the repository's **Security** tab). Only you and the maintainers see it.

Please don't open a public issue, pull request or discussion about a
security problem.

Include what you can:

- what the problem lets someone do, and to whom;
- the steps to reproduce it;
- the BitcoinTX version and how it's installed (macOS app, StartOS, Docker
  or from source);
- logs or screenshots, **with personal data removed**.

Never send a real ledger, keys, passwords or server addresses. A small test
ledger is enough to show almost any problem. Please test only on your own
install, never on someone else's.

## What happens next

1. We aim to acknowledge your report within 7 days.
2. We confirm the problem and prepare a fix, without saying publicly what
   it fixes.
3. We release a fixed version. On StartOS, we ask Start9 to publish it at
   once.
4. Once the fixed version is available, we publish a GitHub security
   advisory: what the problem was, which versions it affects and what
   users should do. You're credited, unless you'd rather not be.

## Supported versions

Only the latest release gets security fixes. On StartOS, that's the newest
BitcoinTX package Start9 publishes (each release goes to Start9's Community
Beta registry first). Updating is the fix for every older version. From
2.0.5 the package needs StartOS 0.4.3 or later (2.0.3–2.0.4:0 needed 0.4.2;
2.0.2 needed 0.4.1), so on an older StartOS that means updating StartOS
first.

BitcoinTX 1.x gets no more fixes: its last release, 1.2.10, stays
downloadable, and updating to 2.0 is the fix. So is updating from a 2.0
pre-release, which was for testing.

## Checking a download

Each release lists the SHA-256 of its files (the macOS `.dmg` and `.zip`,
`btctx.s9pk`) in `SHA256SUMS`, and GitHub keeps a signed build provenance
attestation of each, made by the release workflow. The README's
[Install](README.md#install) section shows how to check a file with them. A
file whose checksum or attestation doesn't match isn't the one the release
published: don't open or install it. (A network or sign-in error in the
GitHub CLI isn't a mismatch: try again.)

## Scope

In scope: everything in this repository.

- the BitcoinTX app (server and web interface);
- the AI connector (`btctx-mcp` on PyPI);
- the macOS app;
- the Docker image (`ghcr.io/digimonk73/btctx-mcp`);
- the StartOS package (`startos/`).

Out of scope:

- StartOS itself: report that to Start9.
- The outside services BitcoinTX can ask for prices, and AI providers.

A tax figure that's wrong is a bug, not a security problem: please
[open an issue](https://github.com/DigiMonk73/BTCTX-MCP/issues/new/choose).
Those are fixed first, too.
