#!/usr/bin/env python3
"""Small HTTP client for the Ed (EdStem) beta API."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()


class EdAPIError(Exception):
    """Raised when the API returns a non-success status."""

    def __init__(self, message: str, *, status_code: int | None, body: str):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class EdClient:
    """
    Client for https://us.edstem.org/api (or another region base URL).

    Set ``ED_API_BASE`` and ``ED_API_KEY`` (or ``ED_API_TOKEN``) in the environment,
    or pass ``base_url`` / ``token`` explicitly.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = (base_url or os.environ.get("ED_API_BASE", "https://us.edstem.org/api")).rstrip("/")
        self.token = token or os.environ.get("ED_API_KEY") or os.environ.get("ED_API_TOKEN")
        if not self.token:
            raise ValueError(
                "Missing API token: set ED_API_KEY (or ED_API_TOKEN) or pass token= to EdClient()"
            )
        self.timeout = timeout
        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
            }
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
    ) -> requests.Response:
        url = path if path.startswith("http") else f"{self.base_url}/{path.lstrip('/')}"
        r = self._session.request(method, url, params=params, json=json, timeout=self.timeout)
        if not (200 <= r.status_code <= 299):
            raise EdAPIError(
                f"{method} {url} failed with {r.status_code}",
                status_code=r.status_code,
                body=r.text,
            )
        return r

    def get_json(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        return self.request("GET", path, params=params).json()

    def get_user(self) -> dict[str, Any]:
        """GET /user — profile, enrolled courses, and realms."""
        return self.get_json("/user")

    def list_course_threads(
        self,
        course_id: int,
        *,
        limit: int = 30,
        offset: int = 0,
        sort: str = "new",
    ) -> dict[str, Any]:
        """
        GET /courses/{course_id}/threads — discussion threads (posts) in a course.

        ``sort`` is typically one of: ``new``, ``top``, ``recent`` (subject to API).
        ``limit`` is capped server-side (often 100).
        """
        return self.get_json(
            f"/courses/{course_id}/threads",
            params={"limit": limit, "offset": offset, "sort": sort},
        )

    def get_thread(self, thread_id: int) -> dict[str, Any]:
        """GET /threads/{thread_id} — full thread including ``content`` / ``document`` (XML) and users."""
        return self.get_json(f"/threads/{thread_id}")

    def get_course_thread(self, course_id: int, thread_number: int) -> dict[str, Any]:
        """GET /courses/{course_id}/threads/{thread_number} — same as ``get_thread`` but keyed by course thread number."""
        return self.get_json(f"/courses/{course_id}/threads/{thread_number}")

    def list_course_threads_in_window(
        self,
        course_id: int,
        *,
        within_days: float,
        category: str | None = None,
        thread_type: str | None = None,
        thread_numbers: set[int] | None = None,
        sort: str = "new",
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        """
        Fetch discussion threads published within the last ``within_days`` days, optionally
        narrowed by Ed **category** (topic bucket), **thread_type**, and/or **thread_numbers**
        (the ``#`` numbers shown in the course UI).

        Uses ``sort=new`` pagination until threads fall outside the time window. ``page_size`` is
        clipped to 100 (typical API cap). Returns raw thread dicts from the list endpoint.

        To load one thread by course number regardless of age, use ``get_course_thread(course_id, thread_number)``.
        """
        cap = max(1, min(page_size, 100))
        cutoff = datetime.now(timezone.utc) - timedelta(days=within_days)
        cat_needle = (category or "").strip().lower() or None
        typ_needle = (thread_type or "").strip().lower() or None
        number_allow = thread_numbers if thread_numbers else None

        matched: list[dict[str, Any]] = []
        offset = 0

        while True:
            page = self.list_course_threads(
                course_id, limit=cap, offset=offset, sort=sort
            )
            batch = page.get("threads") or []
            if not batch:
                break

            stop_paging = False
            for t in batch:
                ts = _parse_thread_datetime(t.get("created_at"))
                if ts is not None and ts < cutoff:
                    stop_paging = True
                    break
                if ts is None:
                    continue
                num = t.get("number")
                if number_allow is not None:
                    try:
                        if int(num) not in number_allow:
                            continue
                    except (TypeError, ValueError):
                        continue
                if cat_needle is not None:
                    c = (t.get("category") or "").lower()
                    if cat_needle not in c:
                        continue
                if typ_needle is not None:
                    ty = (t.get("type") or "").lower()
                    if ty != typ_needle:
                        continue
                matched.append(t)

            if stop_paging:
                break
            offset += cap

        return matched


def _parse_thread_datetime(value: Any) -> datetime | None:
    if value is None or not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _norm_code(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def find_enrolled_course(user_payload: dict[str, Any], query: str) -> dict[str, Any] | None:
    """Return the ``course`` dict for the first enrollment matching ``query`` (code or name)."""
    q = _norm_code(query)
    if not q:
        return None
    for item in user_payload.get("courses") or []:
        course = item.get("course") or item
        code = _norm_code(course.get("code") or "")
        name = _norm_code(course.get("name") or "")
        if q in code or q in name or code in q or name in q:
            return course
    return None


def find_enrolled_course_by_id(user_payload: dict[str, Any], course_id: int) -> dict[str, Any] | None:
    for item in user_payload.get("courses") or []:
        course = item.get("course") or item
        if course.get("id") == course_id:
            return course
    return None


def resolve_course(
    user_payload: dict[str, Any], course_arg: str
) -> tuple[dict[str, Any], int] | None:
    """
    Resolve *course_arg* to ``(course dict, course_id)``.

    If *course_arg* is all digits, it is treated as **course id** (numeric). Enrollment metadata
    is filled from ``/user`` when present; otherwise ``{"id": <id>}``.
    Otherwise resolve by **course code/name** via ``find_enrolled_course``.
    """
    s = (course_arg or "").strip()
    if not s:
        return None
    if re.fullmatch(r"\d+", s):
        cid = int(s)
        c = find_enrolled_course_by_id(user_payload, cid)
        if c:
            return c, cid
        return {"id": cid}, cid
    c = find_enrolled_course(user_payload, s)
    if not c:
        return None
    return c, c["id"]


def _parse_thread_numbers_csv(s: str | None) -> set[int] | None:
    if s is None or not str(s).strip():
        return None
    out: set[int] = set()
    for part in str(s).split(","):
        part = part.strip()
        if part:
            out.add(int(part))
    return out if out else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Ed API helper (beta).")
    sub = parser.add_subparsers(dest="cmd")

    p_threads = sub.add_parser("threads", help="List discussion threads (posts) for a course you are enrolled in.")
    p_threads.add_argument(
        "course",
        nargs="?",
        default="EECS 101",
        help='Course id (digits only, e.g. 23247) or code/name substring (default: "EECS 101")',
    )
    p_threads.add_argument("--limit", type=int, default=20, help="Max threads to fetch (default: 20)")
    p_threads.add_argument("--sort", default="new", help='Sort: e.g. "new", "top" (default: new)')

    p_ping = sub.add_parser("ping", help="Print login email and enrolled course count.")

    p_query = sub.add_parser(
        "query",
        help="JSON: threads in a course within a time window, optional category (topic) and type filters.",
    )
    p_query.add_argument(
        "course",
        help="Course id (digits only) or code/name (e.g. 23247 or EECS 101)",
    )
    p_query.add_argument(
        "--days",
        type=float,
        default=3.0,
        help="Only threads created within this many days (default: 3)",
    )
    p_query.add_argument(
        "--category",
        "--topic",
        dest="category",
        default=None,
        help='Restrict to this discussion category / topic section (substring match, case-insensitive)',
    )
    p_query.add_argument(
        "--type",
        dest="thread_type",
        default=None,
        help='Restrict to this thread type (e.g. "post", "announcement", "question"); exact, case-insensitive',
    )
    p_query.add_argument(
        "--sort",
        default="new",
        help='Thread ordering while scanning (default: new)',
    )
    p_query.add_argument(
        "--numbers",
        default=None,
        metavar="N,N,…",
        help="Comma-separated UI thread numbers (#) to include (still constrained by --days)",
    )

    p_thread = sub.add_parser(
        "thread",
        help="JSON: fetch one thread by course id or name and course thread number (#).",
    )
    p_thread.add_argument(
        "course",
        help="Course id (digits) or code/name substring",
    )
    p_thread.add_argument(
        "number",
        type=int,
        help='Thread number in the course (the "#8808" style id)',
    )

    args = parser.parse_args()
    client = EdClient()

    if args.cmd == "threads":
        data = client.get_user()
        resolved = resolve_course(data, args.course)
        if not resolved:
            print(f"No course matched {args.course!r}. Use a numeric course id or run `ping`.")
            raise SystemExit(1)
        course, cid = resolved
        label = f"{course.get('code', '')} — {course.get('name', '')}".strip(" —")
        if not label:
            label = f"id={cid}"
        print(f"Course: {label} (id={cid})\n")
        page = client.list_course_threads(cid, limit=args.limit, offset=0, sort=args.sort)
        threads = page.get("threads") or []
        for t in threads:
            num = t.get("number", "")
            title = t.get("title", "")
            cat = t.get("category", "")
            typ = t.get("type", "")
            print(f"  #{num}\t[{typ}]\t{cat}\t{title}")
        print(f"\n({len(threads)} thread(s) in this page; use --limit to fetch more)")
        return

    if args.cmd == "ping":
        data = client.get_user()
        user = data.get("user") or {}
        email = user.get("email", "(unknown)")
        name = user.get("name") or ""
        print("Logged in as", email + (f" ({name})" if name else ""))
        print("Enrolled courses:", len(data.get("courses") or []))
        return

    if args.cmd == "query":
        data = client.get_user()
        resolved = resolve_course(data, args.course)
        if not resolved:
            print(json.dumps({"error": "no_matching_course", "course_query": args.course}))
            raise SystemExit(1)
        course, cid = resolved
        nums = _parse_thread_numbers_csv(args.numbers)
        posts = client.list_course_threads_in_window(
            cid,
            within_days=args.days,
            category=args.category,
            thread_type=args.thread_type,
            thread_numbers=nums,
            sort=args.sort,
        )
        out = {
            "course": {
                "id": cid,
                "code": course.get("code"),
                "name": course.get("name"),
            },
            "filters": {
                "within_days": args.days,
                "category": args.category,
                "type": args.thread_type,
                "thread_numbers": sorted(nums) if nums else None,
                "sort": args.sort,
            },
            "count": len(posts),
            "posts": posts,
        }
        print(json.dumps(out, indent=2, default=str))
        return

    if args.cmd == "thread":
        data = client.get_user()
        resolved = resolve_course(data, args.course)
        if not resolved:
            print(json.dumps({"error": "no_matching_course", "course_query": args.course}))
            raise SystemExit(1)
        course, cid = resolved
        try:
            payload = client.get_course_thread(cid, args.number)
        except EdAPIError as e:
            print(
                json.dumps(
                    {
                        "error": str(e),
                        "status_code": e.status_code,
                        "course": {"id": cid, "code": course.get("code"), "name": course.get("name")},
                        "thread_number": args.number,
                    },
                    indent=2,
                )
            )
            raise SystemExit(1) from e
        out = {
            "course": {
                "id": cid,
                "code": course.get("code"),
                "name": course.get("name"),
            },
            "thread_number": args.number,
            "payload": payload,
        }
        print(json.dumps(out, indent=2, default=str))
        return

    # default: same as before
    data = client.get_user()
    user = data.get("user") or {}
    email = user.get("email", "(unknown)")
    name = user.get("name", "")
    courses = data.get("courses") or []
    print(f"Logged in as {email}" + (f" ({name})" if name else ""))
    print(f"Courses: {len(courses)}")
    print("Try:  python ed_client.py ping")
    print("       python ed_client.py threads \"EECS 101\"")
    print("       python ed_client.py query 23247 --days 3")
    print("       python ed_client.py thread 23247 8808")


if __name__ == "__main__":
    main()
