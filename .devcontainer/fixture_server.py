#!/usr/bin/env python3
"""Local synthetic ABC Emergency API for the development Home Assistant.

Serves .devcontainer/fixtures/emergencySearch.json for every
GET /emergency-web/api/emergencySearch request (any state/geohash). Timestamps
are refreshed to "now" so incidents look current. Binds to 127.0.0.1 only.
No upstream request is ever made.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

FIXTURE_DIR = Path(os.environ.get("ABC_DEV_FIXTURE_DIR", Path(__file__).parent / "fixtures"))
PORT = int(os.environ.get("ABC_DEV_FIXTURE_PORT", "8131"))


class Handler(BaseHTTPRequestHandler):
    """Serve fixture files under /emergency-web/api/<endpoint>."""

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        endpoint = path.removeprefix("/emergency-web/api/").strip("/")
        fixture = FIXTURE_DIR / f"{endpoint}.json"
        if not endpoint or "/" in endpoint or not fixture.is_file():
            self.send_error(404, "no synthetic fixture for this endpoint")
            return
        data = json.loads(fixture.read_text())
        data.pop("_comment", None)
        now = datetime.now(UTC).isoformat()
        for emergency in data.get("emergencies", []):
            stamp = emergency.get("emergencyTimestampPrepared")
            if isinstance(stamp, dict):
                stamp["updatedTime"] = now
                stamp["date"] = now
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("fixture-server: " + (fmt % args) + "\n")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
