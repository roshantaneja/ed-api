# Ed API tools

Programmatic access to [Ed Discussion (EdStem)](https://edstem.org) using the **beta** HTTP API (`Authorization: Bearer <token>`). This repo includes:

- **`ed_client.py`** — a small Python client, CLI, and helpers
- **`ed_mcp_server.py`** — a [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server for tools like Cursor or Claude Desktop
- **`scripts/`** and **`deploy/`** — startup and **systemd** deployment for a long-running HTTP MCP on Linux

The official API may change without notice. Community documentation (e.g. [edapi](https://github.com/smartspot2/edapi)) is often helpful for undiscoverable routes.

---

## Table of contents

1. [Prerequisites](#prerequisites)
2. [Setup](#setup)
3. [Configuration (environment variables)](#configuration-environment-variables)
4. [Python client (`EdClient`)](#python-client-edclient)
5. [Command-line interface](#command-line-interface)
6. [MCP server](#mcp-server)
7. [Remote deployment (SSH, systemd)](#remote-deployment-ssh-systemd)
8. [Project layout](#project-layout)
9. [Security](#security)
10. [Troubleshooting](#troubleshooting)

---

## Prerequisites

- **Python 3.10+** (3.11 recommended)
- An **API token** from Ed: **Settings → API Tokens** (e.g. `https://edstem.org` → your region’s settings)
- Default API base for US deployments: **`https://us.edstem.org/api`**

---

## Setup

```bash
cd ed-api
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a **`.env`** file in the project root (do not commit it; it is listed in `.gitignore`). You can copy **`.env.template`**:

```bash
cp .env.template .env
```

Minimal contents:

```env
ED_API_KEY=your_token_here
```

Optional:

```env
ED_API_BASE=https://us.edstem.org/api
```

---

## Configuration (environment variables)

| Variable | Purpose |
|----------|---------|
| **`ED_API_KEY`** or **`ED_API_TOKEN`** | Bearer token for all Ed HTTP calls (required unless passed explicitly to `EdClient`). |
| **`ED_API_BASE`** | Base URL for the Ed API (default `https://us.edstem.org/api`). |
| **`ED_MCP_TRANSPORT`** | MCP transport: `stdio` (default), `streamable-http`, or `sse`. |
| **`ED_MCP_HOST`** | Bind address for HTTP/SSE MCP (default `127.0.0.1`). |
| **`ED_MCP_PORT`** | Port for HTTP/SSE MCP (`ed_mcp_server.py` default `8000`; **`scripts/ed-mcp-start.sh`** defaults `8787` when unset). |

---

## Python client (`EdClient`)

Defined in **`ed_client.py`**. Loads `.env` via `python-dotenv` on import.

### Construction

```python
from ed_client import EdClient

client = EdClient()
# or
client = EdClient(base_url="https://us.edstem.org/api", token="...")
```

### Methods

| Method | HTTP | Description |
|--------|------|----------------|
| `request(method, path, params=..., json=...)` | Any | Low-level request; raises `EdAPIError` on non-2xx. |
| `get_json(path, params=...)` | GET | JSON helper. |
| `get_user()` | `GET /user` | Profile, enrolled courses, realms. |
| `list_course_threads(course_id, limit=, offset=, sort=)` | `GET /courses/{id}/threads` | Thread list (titles, ids, categories, etc.). |
| `list_course_threads_in_window(course_id, within_days=, category=, thread_type=, thread_numbers=, …)` | (paged `GET /courses/{id}/threads`) | Threads in a **time window**; optional **category**, **type**, and **`thread_numbers`** (UI `#` ids). |
| `get_thread(thread_id)` | `GET /threads/{id}` | Full thread (body often XML `document` / `content`). |
| `get_course_thread(course_id, thread_number)` | `GET /courses/{cid}/threads/{num}` | Same as above using the **course thread number** shown in the UI. |

### Helpers

- **`find_enrolled_course(user_payload, query)`** — Given the dict returned by `get_user()`, finds the first enrolled course whose **code** or **name** matches `query` (normalized, substring-style). Returns the inner **`course`** object or `None`.

- **`find_enrolled_course_by_id(user_payload, course_id)`** — Returns the **`course`** dict for an enrollment whose **`id`** matches, or **`None`**.

- **`resolve_course(user_payload, course_arg)`** — If **`course_arg`** is **only digits**, it is treated as **`course_id`**. Metadata (**`code`**, **`name`**) is filled from **`/user`** enrollments when that course appears there; otherwise the resolved course dict is **`{"id": <id>}`** only (the API may still allow requests if you have access). If **`course_arg`** is not all digits, **`find_enrolled_course`** is used (**code/name** substring match). Returns **`(course dict, course_id)`** or **`None`** when name/code lookup fails.

- **`EdAPIError`** — Non-success responses; exposes **`status_code`** and **`body`**.

**Time-window helper:** **`list_course_threads_in_window`** only includes threads with a **parseable `created_at`** in the window. Threads **missing** or **invalid** timestamps are skipped.

### Examples

List newest threads in a course (by name or id):

```python
from ed_client import EdClient, resolve_course

client = EdClient()
me = client.get_user()

resolved = resolve_course(me, "23247")   # numeric course id
if resolved:
    course, cid = resolved
    page = client.list_course_threads(cid, limit=10, sort="new")
    for t in page.get("threads", []):
        print(t["number"], t["title"])
```

Filtered threads (last *N* days, optional category, type, UI thread **`#`**):

```python
import json
from ed_client import EdClient, resolve_course

client = EdClient()
me = client.get_user()
resolved = resolve_course(me, "EECS 101")
if resolved:
    course, cid = resolved
    posts = client.list_course_threads_in_window(
        cid,
        within_days=3,
        category="General",          # substring on Ed category; optional
        thread_type="post",          # exact match on type; optional
        thread_numbers={8808, 8809}, # optional set of UI # numbers (still within --days range when scanning)
        sort="new",
    )
    print(json.dumps(posts, indent=2, default=str))
```

One thread by **course id** + **UI thread number** (full payload from **`GET /courses/{id}/threads/{num}`**):

```python
from ed_client import EdClient

client = EdClient()
data = client.get_course_thread(23247, 8808)
```

---

## Command-line interface

Run from the repo with the venv activated (`source .venv/bin/activate`). Subcommands:

| Command | Purpose |
|---------|---------|
| *(no subcommand)* | Prints login summary and suggested commands. |
| **`ping`** | Prints email, name, and count of enrolled courses. |
| **`threads`** | Human-readable table of threads for one course (one page). |
| **`query`** | **JSON** to stdout: threads in a **time window**, with optional filters. |
| **`thread`** | **JSON** to stdout: **one** thread by course + **UI thread `#`**. |

### Course argument (`threads`, `query`, `thread`)

The **course** positional argument is resolved by **`resolve_course`** (see [Helpers](#helpers) under **Python client**):

- **Digits only** → **`course_id`** (e.g. `23247`).
- **Otherwise** → match enrolled **course code or name** (substring-style).

### `threads`

```bash
python ed_client.py threads                     # default course query "EECS 101"
python ed_client.py threads "CS 61A" --limit 30 --sort new
python ed_client.py threads 23247 --limit 20 --sort new
```

| Flag | Default | Meaning |
|------|---------|---------|
| **`--limit`** | `20` | Max threads in this request (server-capped). |
| **`--sort`** | `new` | e.g. `new`, `top`. |

### `query`

Prints a JSON object: **`course`**, **`filters`**, **`count`**, **`posts`** (array of thread objects from the list API).

```bash
python ed_client.py query "EECS 101" --days 3
python ed_client.py query 23247 --days 7 --category General
python ed_client.py query 23247 --days 14 --topic EECS --type announcement
python ed_client.py query 23247 --days 3 --numbers 8808,8809
```

| Flag | Default | Meaning |
|------|---------|---------|
| **`--days`** | `3` | Only threads whose **`created_at`** falls in the last *N* days (UTC). |
| **`--category`** / **`--topic`** | *(none)* | Case-insensitive **substring** on Ed **`category`**. |
| **`--type`** | *(none)* | Case-insensitive **exact** match on thread **`type`** (`post`, `announcement`, …). |
| **`--sort`** | `new` | Order used while paging through results. |
| **`--numbers`** | *(none)* | Comma-separated UI **`#`** numbers; only those IDs are kept, **and** they must still fall inside **`--days`**. |

For one thread **`#`** **regardless of age**, use **`thread`** (below)—not **`query --numbers`** alone.

### `thread`

Fetches **`GET /courses/{course_id}/threads/{thread_number}`** and prints JSON:

**`course`**, **`thread_number`**, **`payload`** (API response with **`thread`** and **`users`**). On HTTP errors, prints **`error`**, **`status_code`**, **`course`**, **`thread_number`** and exits non-zero.

```bash
python ed_client.py thread 23247 8808
python ed_client.py thread "EECS 101" 8808
```

---

## MCP server

**File:** `ed_mcp_server.py` (FastMCP from the official **`mcp`** package.)

### Tools exposed to the model

| Tool | Description |
|------|-------------|
| **`ed_whoami`** | Email, name, enrolled course count. |
| **`ed_list_courses`** | JSON array of enrollments: **`id`**, **`code`**, **`name`**, **`status`**, **`role`**. |
| **`ed_list_threads`** | Paginated thread summaries for **`course_query`** matched by **course code/name only** (not numeric id). Params: **`limit`**, **`offset`**, **`sort`**. Use **`ed_list_courses`** first to find **`id`**, then **`ed_get_course_thread(course_id, thread_number)`** when you know numbers. |
| **`ed_get_thread`** | Full thread JSON by global **`thread_id`** (includes body XML and **`users`**). |
| **`ed_get_course_thread`** | Full thread JSON by **`course_id`** (integer) and UI **`thread_number`**. |

Non-success HTTP responses are returned as JSON strings containing **`error`**, and often **`status_code`** / **`body_preview`**.

**CLI vs MCP:** The **`ed_client.py`** CLI accepts **numeric course ids** for **`threads`** / **`query`** / **`thread`**. The MCP tool **`ed_list_threads`** currently resolves courses **by name/code only** via **`find_enrolled_course`**; pass **`ed_get_course_thread`** with an integer **`course_id`** from **`ed_list_courses`** when you need id-based access.

### Local use (Cursor / Claude Desktop, stdio)

Most desktop setups spawn the server as a subprocess and speak **stdio**. Default transport is **`stdio`** (`ED_MCP_TRANSPORT` unset).

Example **Cursor** MCP entry (paths must be absolute on your machine):

```json
{
  "mcpServers": {
    "ed": {
      "command": "/path/to/ed-api/.venv/bin/python",
      "args": ["/path/to/ed-api/ed_mcp_server.py"],
      "env": {
        "ED_API_KEY": "your-token"
      }
    }
  }
}
```

Alternatively rely on a shell that exports `ED_API_KEY`, or keep secrets only in **`.env`** when the IDE loads them into the process environment (behavior depends on the host).

### HTTP / SSE (remote or systemd)

Set:

- **`ED_MCP_TRANSPORT=streamable-http`** (or **`sse`**)
- **`ED_MCP_HOST`** / **`ED_MCP_PORT`** as needed

The server binds using FastMCP’s built-in listener (Uvicorn under the hood for HTTP). Use **localhost + SSH port forwarding** if the MCP client expects to reach the server over the network without exposing it publicly:

```bash
ssh -N -L 8787:127.0.0.1:8787 user@your-server
```

Whether your **exact** MCP client can attach to a **streamable HTTP** endpoint depends on that client’s documentation (stdio vs URL).

---

## Remote deployment (SSH, systemd)

Goal: run the MCP server on a **Linux** host, restart automatically after crashes or **reboot**, and optionally reach it via SSH.

### One-time server preparation

On the server (example path **`/opt/ed-api`**):

```bash
sudo mkdir -p /opt/ed-api
# copy or rsync this repo to /opt/ed-api
cd /opt/ed-api
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
chmod 600 .env   # contains ED_API_KEY=...
sudo chown -R deploy:deploy /opt/ed-api   # replace with your service user
```

### Install the systemd unit

From **`/opt/ed-api`** on the server:

```bash
sudo ./scripts/install-ed-mcp-systemd.sh /opt/ed-api www-data
```

Arguments: **(1)** absolute repo path, **(2)** Linux account that should own the process (e.g. **`www-data`** or your deploy user). If omitted, **`www-data`** is used. The installer rewrites **`User=`** / **`Group=`** and paths inside **`deploy/ed-mcp.service`**, then **`enable`**s and **`restart`**s **`ed-mcp.service`**.

The installer:

- Writes **`/etc/systemd/system/ed-mcp.service`**
- Runs **`systemctl daemon-reload`**, **`enable`**, **`restart`**
- Shows **`systemctl status`**

### What the unit does

- **`deploy/ed-mcp.service`** (paths adjusted by the install script) runs **`scripts/ed-mcp-start.sh`**, which execs **`ed_mcp_server.py`** with your venv Python.
- **`EnvironmentFile=-…/.env`** loads secrets (the leading `-` makes a missing file non-fatal).
- **`Environment=ED_MCP_TRANSPORT=streamable-http`** (and host/port) enable HTTP MCP on loopback.
- **`Restart=always`**, **`RestartSec=2`**, **`StartLimitIntervalSec=0`** — always restart, including after boot (**`WantedBy=multi-user.target`** + **`enable`**).

### Manual start over SSH (no systemd)

```bash
cd /opt/ed-api
export ED_MCP_TRANSPORT=streamable-http
export ED_API_KEY=...   # or rely on sourcing .env via ed-mcp-start.sh
./scripts/ed-mcp-start.sh
```

---

## Project layout

| Path | Role |
|------|------|
| `ed_client.py` | **`EdClient`**, **`EdAPIError`**, **`resolve_course`**, **`find_enrolled_course`**, **`find_enrolled_course_by_id`**, CLI (**`ping`**, **`threads`**, **`query`**, **`thread`**) |
| `ed_mcp_server.py` | MCP server (**stdio** / **streamable-http** / **sse**) |
| `requirements.txt` | **`requests`**, **`python-dotenv`**, **`mcp`** |
| `.env.template` | Example env vars (safe to commit; no real secrets) |
| `.env` | Real secrets (gitignored) |
| `.gitignore` | `.env`, `.venv`, bytecode |
| `scripts/ed-mcp-start.sh` | Execs **`ed_mcp_server.py`** from repo root (venv, optional `.env` source) |
| `scripts/install-ed-mcp-systemd.sh` | Writes **`/etc/systemd/system/ed-mcp.service`** and enables the unit (Linux + root) |
| `deploy/ed-mcp.service` | systemd template (default **`/opt/ed-api`** paths; rewritten by install script) |

---

## Security

- Treat **`ED_API_KEY`** like a password. Anyone with it can act as you on Ed within API scope.
- Do **not** commit **`.env`** or paste tokens into public repos or chats.
- Prefer **`EnvironmentFile`** with **`chmod 600`** on servers, or a secret manager, over embedding tokens in shell history.
- For HTTP MCP, binding **`127.0.0.1`** and using **SSH `-L`** avoids exposing the endpoint on the public internet.

---

## Troubleshooting

| Issue | Things to check |
|-------|------------------|
| `Missing API token` | Set **`ED_API_KEY`** in `.env` or environment, or pass **`token=`** to **`EdClient`**. |
| `401` / `403` from Ed | Token revoked or wrong region; confirm **`ED_API_BASE`** matches your account (e.g. US: **`https://us.edstem.org/api`**). |
| **`No course matched`** / name lookup fails | For **code/name**, run **`ping`** and match an enrolled course string. For **numeric `course_id`**, typos or revoked access can fail at the HTTP layer instead. |
| **`query`** returns **`count`: 0** with **`--numbers`** | Those **`#`** threads may be **older than `--days`**—use **`thread <course> <number>`** or increase **`--days`**. |
| **`thread`** JSON **`error`** | Wrong **`course_id`** / **`thread_number`**, or no API access to that course. |
| MCP not listing tools | Restart the IDE; verify **`command`** / **`args`** paths and that **`mcp`** is installed in that interpreter’s environment. |
| systemd exits immediately | **`journalctl -u ed-mcp -e`**; confirm **`.venv`** exists on the server, **`install-ed-mcp-systemd.sh`** used the correct repo path and **`User=`** can read **`.env`**. |
| Empty or XML thread bodies | Expected: Ed uses an XML-like document format for rich posts; parse or display as needed. |

---

## References

- Ed settings for tokens: **Settings → API Tokens** on your Ed instance.
- Unofficial endpoint notes: [smartspot2/edapi](https://github.com/smartspot2/edapi) (`docs/api_docs.md`).
