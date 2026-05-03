#!/usr/bin/env python3
"""
MCP server exposing Ed Discussion (EdStem) API tools.

Transport (env ``ED_MCP_TRANSPORT``):
  - ``stdio`` (default): for Cursor/Claude Desktop spawning a local process.
  - ``streamable-http``: bind HTTP (good for systemd + SSH tunnel); set ``ED_MCP_HOST`` / ``ED_MCP_PORT``.
  - ``sse``: SSE transport (same host/port settings).

Local Cursor (~/.cursor/mcp.json):

  {"mcpServers": {"ed": {"command": ".../python", "args": [".../ed_mcp_server.py"], "env": {"ED_API_KEY": "..."}}}}

Remote server: run with ``ED_MCP_TRANSPORT=streamable-http``, bind ``127.0.0.1``, then
``ssh -N -L 8787:127.0.0.1:8787 user@host`` and point your MCP client at the forwarded URL
if it supports HTTP MCP (see your client docs).

Requires: ED_API_KEY or ED_API_TOKEN; optional ED_API_BASE (default https://us.edstem.org/api).
"""

from __future__ import annotations

import json
import os
import traceback
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from ed_client import EdAPIError, EdClient, find_enrolled_course

load_dotenv()


def _listen_from_env() -> tuple[str, int]:
    host = os.environ.get("ED_MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(os.environ.get("ED_MCP_PORT", "8000").strip() or "8000")
    except ValueError:
        port = 8000
    return host, port


_LISTEN_HOST, _LISTEN_PORT = _listen_from_env()

mcp = FastMCP(
    "Ed Discussion",
    instructions=(
        "Access your EdStem (Ed Discussion) account: enrolled courses, discussion threads, "
        "and full thread bodies. Authenticated via ED_API_KEY. The Ed API is beta and may change."
    ),
    host=_LISTEN_HOST,
    port=_LISTEN_PORT,
)

_client: EdClient | None = None


def _ed() -> EdClient:
    global _client
    if _client is None:
        _client = EdClient()
    return _client


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def _err(e: Exception) -> str:
    if isinstance(e, EdAPIError):
        return _json(
            {
                "error": str(e),
                "status_code": e.status_code,
                "body_preview": (e.body[:2000] + "…") if len(e.body) > 2000 else e.body,
            }
        )
    return _json({"error": str(e), "traceback": traceback.format_exc()})


@mcp.tool()
def ed_whoami() -> str:
    """Return your Ed profile (email, name) and how many courses you are enrolled in."""
    try:
        data = _ed().get_user()
        user = data.get("user") or {}
        return _json(
            {
                "email": user.get("email"),
                "name": user.get("name"),
                "course_count": len(data.get("courses") or []),
            }
        )
    except Exception as e:
        return _err(e)


@mcp.tool()
def ed_list_courses() -> str:
    """List courses you are enrolled in: course id, code, name, and status (JSON array)."""
    try:
        data = _ed().get_user()
        out = []
        for item in data.get("courses") or []:
            c = item.get("course") or item
            role = item.get("role")
            out.append(
                {
                    "id": c.get("id"),
                    "code": c.get("code"),
                    "name": c.get("name"),
                    "status": c.get("status"),
                    "role": role,
                }
            )
        return _json(out)
    except Exception as e:
        return _err(e)


@mcp.tool()
def ed_list_threads(
    course_query: str,
    limit: int = 20,
    offset: int = 0,
    sort: str = "new",
) -> str:
    """
    List discussion threads (posts) in a course you are enrolled in.
    course_query: match against course code or name (e.g. "EECS 101", "CS61A").
    sort: e.g. "new", "top". limit/offset control pagination.
    """
    try:
        client = _ed()
        me = client.get_user()
        course = find_enrolled_course(me, course_query)
        if not course:
            return _json(
                {
                    "error": "no_matching_course",
                    "course_query": course_query,
                    "hint": "Use ed_list_courses to see exact codes and try again.",
                }
            )
        cid = course["id"]
        page = client.list_course_threads(cid, limit=limit, offset=offset, sort=sort)
        threads = page.get("threads") or []
        slim = [
            {
                "id": t.get("id"),
                "number": t.get("number"),
                "title": t.get("title"),
                "type": t.get("type"),
                "category": t.get("category"),
                "created_at": t.get("created_at"),
            }
            for t in threads
        ]
        return _json(
            {
                "course": {
                    "id": cid,
                    "code": course.get("code"),
                    "name": course.get("name"),
                },
                "sort": page.get("sort_key") or sort,
                "threads": slim,
            }
        )
    except Exception as e:
        return _err(e)


@mcp.tool()
def ed_get_thread(thread_id: int) -> str:
    """Load one thread by global thread id. Includes title, body content (often XML), and user roster."""
    try:
        return _json(_ed().get_thread(thread_id))
    except Exception as e:
        return _err(e)


@mcp.tool()
def ed_get_course_thread(course_id: int, thread_number: int) -> str:
    """Load a thread by course id and the thread number shown in the Ed UI (e.g. #1234)."""
    try:
        return _json(_ed().get_course_thread(course_id, thread_number))
    except Exception as e:
        return _err(e)


def main() -> None:
    raw = os.environ.get("ED_MCP_TRANSPORT", "stdio").strip().lower()
    if raw in ("", "stdio"):
        mcp.run(transport="stdio")
        return
    if raw in ("http", "streamable-http", "streamable"):
        mcp.run(transport="streamable-http")
        return
    if raw == "sse":
        mcp.run(transport="sse")
        return
    raise SystemExit(
        f"Unknown ED_MCP_TRANSPORT={raw!r}; use stdio, streamable-http, or sse."
    )


if __name__ == "__main__":
    main()
