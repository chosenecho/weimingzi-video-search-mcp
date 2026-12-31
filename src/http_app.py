"""Stateless Streamable HTTP endpoint. Run behind the TLS reverse proxy."""
import json
import os
import sqlite3
from contextlib import closing

from build_index import INDEX, readonly
from server import VERSIONS, handle

if not INDEX.is_file():
    raise RuntimeError("Missing index")
ORIGIN = os.environ["PUBLIC_ORIGIN"]


def application(env, start_response):
    def send(status, obj=None, headers=()):
        body = b"" if obj is None else json.dumps(obj, ensure_ascii=True).encode()
        start_response(status, [("Content-Type", "application/json"),
                                ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), *headers])
        return [body]

    if env.get("PATH_INFO") != "/mcp":
        return send("404 Not Found")
    if env.get("HTTP_ORIGIN", ORIGIN) != ORIGIN:
        return send("403 Forbidden")
    if env["REQUEST_METHOD"] != "POST":
        return send("405 Method Not Allowed", headers=[("Allow", "POST")])
    if env.get("CONTENT_TYPE", "").split(";")[0].strip().lower() != "application/json":
        return send("415 Unsupported Media Type")
    if env.get("HTTP_MCP_PROTOCOL_VERSION", "2025-03-26") not in VERSIONS:
        return send("400 Bad Request")
    raw = env["wsgi.input"].read(65537)
    if len(raw) > 65536:
        return send("413 Content Too Large")
    try:
        req = json.loads(raw)
    except (ValueError, RecursionError):
        return send("400 Bad Request", dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error")))
    if isinstance(req, dict) and "method" not in req and req.get("jsonrpc") == "2.0" and "id" in req and ("result" in req or "error" in req):
        return send("202 Accepted")
    with closing(readonly(INDEX)) as db:
        db.row_factory = sqlite3.Row
        reply = handle(db, req)
    if reply is None:
        return send("202 Accepted")
    return send("200 OK", reply)
