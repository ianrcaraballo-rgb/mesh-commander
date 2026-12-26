"""Read one position fix from gpsd (127.0.0.1:2947)."""
from __future__ import annotations

import json
import socket
import time
from typing import Optional


def read_gpsd(timeout: float = 4.0) -> Optional[tuple[float, float]]:
    try:
        s = socket.create_connection(("127.0.0.1", 2947), timeout=timeout)
        s.sendall(b'?WATCH={"enable":true,"json":true};\n')
        s.settimeout(timeout)
        buf = b""
        end = time.time() + timeout
        while time.time() < end:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get("class") == "TPV" and j.get("mode", 0) >= 2 and "lat" in j:
                    s.close()
                    return j["lat"], j["lon"]
        s.close()
    except OSError:
        pass
    return None
