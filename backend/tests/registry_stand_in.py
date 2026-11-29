"""
A stand-in for the image registry, for the scripts run as commands
(scripts/image_digest.py reads IMAGE_REGISTRY_URL): it answers one manifest
list for BitcoinTX's image, whatever the tag. No network.
"""

import hashlib
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OCI_INDEX = "application/vnd.oci.image.index.v1+json"
INDEX = json.dumps({"schemaVersion": 2, "mediaType": OCI_INDEX, "manifests": [
    {"digest": "sha256:" + "ab" * 32, "platform": {"os": "linux", "architecture": "amd64"}},
    {"digest": "sha256:" + "cd" * 32, "platform": {"os": "linux", "architecture": "arm64"}},
]}).encode()
DIGEST = "sha256:" + hashlib.sha256(INDEX).hexdigest()


class _Registry(BaseHTTPRequestHandler):
    def do_GET(self):
        found = self.path.startswith("/v2/digimonk73/btctx-mcp/manifests/")
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", OCI_INDEX)
        self.send_header("Docker-Content-Digest", DIGEST)
        self.end_headers()
        self.wfile.write(INDEX if found else b"")

    def log_message(self, *args):
        """Nothing on the tests' stderr."""


@contextmanager
def registry():
    """The stand-in's address while it runs, for IMAGE_REGISTRY_URL."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Registry)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
