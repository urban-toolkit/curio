"""The backend's app served on a port of its own, on the request handler
``server.py`` serves it on, which writes the request log. Made here: importing
``server`` makes an app of its own."""
from __future__ import annotations

import http.client
import json
import threading
from contextlib import contextmanager
from typing import Optional

from werkzeug.serving import WSGIRequestHandler, make_server

from utk_curio.common.request_deadline import RequestHeadDeadline


class Served:
    """An app that is served: :meth:`ask` asks it over HTTP."""

    def __init__(self, port: int):
        self.port = port

    def ask(self, path: str, *, sent: Optional[dict] = None) -> tuple[int, bytes]:
        """The status and the body of a ``GET`` of *path*, or of a ``POST``
        of *sent* as JSON."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            if sent is None:
                connection.request("GET", path)
            else:
                connection.request("POST", path, body=json.dumps(sent), headers={"Content-Type": "application/json"})
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()


@contextmanager
def served(app):
    """*app*, :class:`Served` while the block runs."""
    handler = type("RequestHandler", (RequestHeadDeadline, WSGIRequestHandler), {})
    httpd = make_server("127.0.0.1", 0, app, threaded=True, request_handler=handler)
    serving = threading.Thread(target=httpd.serve_forever, daemon=True)
    serving.start()
    try:
        yield Served(httpd.server_port)
    finally:
        httpd.shutdown()
        httpd.server_close()
        serving.join(timeout=10)
