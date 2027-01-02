"""One outbound game channel. This process can neither claim entries nor publish results."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from websockets.exceptions import WebSocketException

from .. import wire
from ..errors import ProtocolError
from ..remote_seat import EXIT_CONNECT, EXIT_OK
from .common import connect, host_config, key, line


def main(argv) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", required=True, type=key)
    parser.add_argument("--service-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        url, credential = host_config(args.service_dir, relay=True)
        with connect(url) as ws:
            ws.send(json.dumps({"role": "relay", "ticket": args.submission, "key": credential}))
            while (payload := wire.read_line(sys.stdin.buffer)) is not None:
                ws.send(line(payload))
                sys.stdout.buffer.write(line(ws.recv()) + b"\n")
                sys.stdout.buffer.flush()
        return EXIT_OK
    except (OSError, ValueError, ProtocolError, WebSocketException):
        print("Remote entry unavailable.", file=sys.stderr)
        return EXIT_CONNECT
