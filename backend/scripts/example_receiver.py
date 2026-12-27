"""A receiver for trying the Send button of the OCR AI Agent. It shows every JSON that arrives.

uv run python scripts/example_receiver.py [--port 8100]

Set SEND_FIELDS_URL=http://127.0.0.1:8100 in backend/.env and restart the backend before you press Send.
"""

import argparse
import json
import sys
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, HTTPServer


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        # A window can show every language. A file or another program gets plain letters, which all can read.
        print(json.dumps(message, indent=2, ensure_ascii=not sys.stdout.isatty()), flush=True)
        self.send_response(204)  # every 2xx code says that the fields were accepted
        self.end_headers()

    def log_message(self, *_: object) -> None:
        """Says nothing about the requests, so that only the JSON is shown."""


class Server(HTTPServer):
    allow_reuse_address = sys.platform != "win32"  # on Windows, two programs could then share the port


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8100)
    port = parser.parse_args().port
    sys.stdout.reconfigure(errors="backslashreplace")  # an unusual character must not stop it
    with Server(("127.0.0.1", port), Receiver) as server, suppress(KeyboardInterrupt):
        print(f"Waiting for fields at http://127.0.0.1:{port} (stop with Ctrl+C)", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
