"""Serve the data root read-only on 127.0.0.1 so the viewer can load results and audio.

Reuses the folder harness's static handler: byte ranges for audio seeking, a Host check
against DNS rebinding and the same exclusions. There is no write API.
"""

from __future__ import annotations

import logging
from functools import partial
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

from scanner.evaluation.folder_eval.paths import excluded_real_paths
from scanner.evaluation.folder_eval.server import ReviewHandler

from .paths import AudioLayout

log = logging.getLogger(__name__)


class AudioReviewHandler(ReviewHandler):
    extensions_map = {
        **ReviewHandler.extensions_map,
        ".m4a": "audio/mp4",
        ".js": "text/javascript",
    }

    def do_GET(self) -> None:
        if not self._host_allowed():
            return
        if urlsplit(self.path).path.startswith("/_api/"):
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "unknown endpoint"})
            return
        super(ReviewHandler, self).do_GET()

    def do_POST(self) -> None:
        self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": "read-only"})


class AudioReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, layout: AudioLayout, port: int = 8766) -> None:
        handler = partial(AudioReviewHandler, directory=str(layout.data_root))
        super().__init__(("127.0.0.1", port), handler)
        self.layout = layout
        bound = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{bound}", f"localhost:{bound}"}
        self.blocked_real_paths = excluded_real_paths(layout.data_root)

    @property
    def port(self) -> int:
        return self.server_address[1]


def serve(layout: AudioLayout, port: int = 8766) -> None:
    server = AudioReviewServer(layout, port)
    log.info("Serving http://127.0.0.1:%d/_results/audio/index.html", server.port)
    print(f"Open http://127.0.0.1:{server.port}/_results/audio/index.html", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
