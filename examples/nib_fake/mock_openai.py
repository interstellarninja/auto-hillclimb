"""A stand-in for an OpenAI-compatible server (LocalAI), for a climb run offline.

    python mock_openai.py [--port 0] [--port-file PATH]

POST /v1/chat/completions answers with what the user said, echoed back: the user messages of
the request, joined (not the harness's own long system prompt). So a task whose text says
"cite sources" gets an answer that says it, and a keyword benchmark can tell one arm from
another. With --read PATH it asks for one read before echoing. Streaming and plain replies
both carry a ``usage`` block. Standard library only. It listens on loopback.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _text(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


def answer(request: dict[str, Any]) -> str:
    """The reply: every user message of the request, in order."""
    parts = [
        _text(m.get("content")) for m in request.get("messages", []) if m.get("role") == "user"
    ]
    return "\n\n".join(p for p in parts if p)


def _usage(request: dict[str, Any], reply: str) -> dict[str, int]:
    prompt = sum(len(_text(m.get("content")).split()) for m in request.get("messages", []))
    done = len(reply.split())
    return {"prompt_tokens": prompt, "completion_tokens": done, "total_tokens": prompt + done}


class Handler(BaseHTTPRequestHandler):
    read_path: str | None = None

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.rstrip("/").endswith("/models"):
            body = {"object": "list", "data": [{"id": "mock-model", "object": "model"}]}
            self._send(200, json.dumps(body).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self) -> None:
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, b"{}")
            return
        length = int(self.headers.get("Content-Length") or 0)
        request = json.loads(self.rfile.read(length) or b"{}")
        reply = answer(request)
        usage = _usage(request, reply)
        model = request.get("model", "mock-model")
        message: dict[str, Any] = {"role": "assistant", "content": reply}
        finish = "stop"
        if self.read_path and not any(m["role"] == "tool" for m in request["messages"]):
            function = {"name": "read", "arguments": json.dumps({"path": self.read_path})}
            call: dict[str, Any] = {"id": "read-1", "type": "function", "function": function}
            message = {"role": "assistant", "tool_calls": [call]}
            if request.get("stream"):
                call["index"] = 0
            finish = "tool_calls"
            usage = _usage(request, json.dumps(function))
        if not request.get("stream"):
            body = {
                "id": "mock-1",
                "object": "chat.completion",
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": finish,
                    }
                ],
                "usage": usage,
            }
            self._send(200, json.dumps(body).encode())
            return
        chunks = [
            {"choices": [{"index": 0, "delta": message}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
            {"choices": [], "usage": usage},
        ]
        head = {"id": "mock-1", "object": "chat.completion.chunk", "model": model}
        data = "".join(f"data: {json.dumps({**head, **c})}\n\n" for c in chunks)
        self._send(200, (data + "data: [DONE]\n\n").encode(), "text/event-stream")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--port-file", help="write the port it listens on here, once ready")
    parser.add_argument("--read", metavar="PATH", help="request a single read before replying")
    args = parser.parse_args(argv)
    Handler.read_path = args.read
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    port = server.server_address[1]
    if args.port_file:
        with open(args.port_file, "w", encoding="utf-8") as out:
            out.write(str(port))
    print(f"mock OpenAI-compatible server on http://127.0.0.1:{port}/v1", file=sys.stderr)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
