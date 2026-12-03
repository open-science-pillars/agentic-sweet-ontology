"""A stand-in for the embedding endpoint, for wiring tests without a model key.

Serves the OpenAI ``/v1/embeddings`` shape with 2048-dimension vectors built by
hashing words and character trigrams. It ranks by shared spelling, not by
meaning: enough to exercise Auto Ontology's import, indexing and search paths
end to end, and no substitute for a real embedding model.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIMENSIONS = 2048


def _features(text: str) -> list[tuple[str, float]]:
    words = re.findall(r"[a-z0-9]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).lower())
    features = [(w, 1.0) for w in words]
    for word in words:
        padded = f"^{word}$"
        features += [(padded[i : i + 3], 0.3) for i in range(len(padded) - 2)]
    return features


def embed(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for feature, weight in _features(text):
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % DIMENSIONS
        vector[index] += weight if digest[4] & 1 else -weight
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 (http.server's naming)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        inputs = body.get("input", [])
        inputs = [inputs] if isinstance(inputs, str) else inputs
        payload = {
            "object": "list",
            "model": body.get("model", "hash-stub"),
            "data": [
                {"object": "embedding", "index": i, "embedding": embed(str(text))}
                for i, text in enumerate(inputs)
            ],
            "usage": {"prompt_tokens": 0, "total_tokens": 0},
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8089
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
