from __future__ import annotations

import datetime as dt
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import config, crmsql, media, store

mcp = FastMCP("hh-editing", log_level="WARNING", instructions=(
    "Workflow 3 Editing. Every edit matches a planned calendar item, follows that client's style guide, passes the "
    "spec check, is named CLIENT_YYYYMMDD_Format_NN_vX, and is approved before anyone publishes it. A rough cut is "
    "never 'ready'. Never borrow one client's style for another."))


@mcp.tool()
def scan_media(roots: list[str] | None = None) -> dict[str, Any]:
    """New or changed footage and photos in the raw-media folders (config editing.media_roots, e.g. Google Drive
    for desktop folders). The first folder under a root is taken as the client."""
    roots = roots or list(config.get("editing.media_roots", []))
    if not roots:
        return {"new": [], "note": "No media_roots set in config/hh.toml [editing]."}
    return {"new": media.scan(roots), "roots": roots}


@mcp.tool()
def check_file_name(file_name: str) -> dict[str, Any]:
    """Does this file follow CLIENT_YYYYMMDD_Format_NN_vX.ext?"""
    return media.check_name(file_name)


@mcp.tool()
def next_version_name(client: str, date: str, format: str, number: int, ext: str = "mp4") -> dict[str, Any]:
    """The next file name for an edit (bumps vX from the versions already recorded). date: YYYY-MM-DD."""
    dt.date.fromisoformat(date)
    return {"file_name": media.next_version(client, date, format, number, ext)}


@mcp.tool()
def spec_check(path: str, platform: str, check_loudness: bool = True) -> dict[str, Any]:
    """Automated spec check: name, aspect, length per platform, audio present, loudness (EBU R128).
    platform: instagram_reel, tiktok, youtube_short, youtube, linkedin, instagram_post. A human still signs off."""
    try:
        return media.spec_check(path, platform, check_loudness)
    except Exception as exc:
        return {"ok": False, "failures": [str(exc)]}


@mcp.tool()
def record_version(client: str, file_name: str, status: str, calendar_ref: str = "", note: str = "") -> dict[str, Any]:
    """Log a version: rough_cut, in_edit, spec_failed, waiting_approval, approved, changes_requested, handed_off."""
    allowed = {"rough_cut", "in_edit", "spec_failed", "waiting_approval", "approved", "changes_requested", "handed_off"}
    if status not in allowed:
        return {"ok": False, "reason": f"status must be one of {sorted(allowed)}"}
    if status in ("approved", "handed_off") and not media.check_name(file_name)["ok"]:
        return {"ok": False, "reason": "Fix the file name before it can be approved or handed off."}
    with store.tx() as c:
        cur = c.execute("INSERT INTO edit_versions(client, file_name, calendar_ref, status, note, at) VALUES (?,?,?,?,?,?)",
                        (client, file_name, calendar_ref or None, status, note, store.now()))
    return {"ok": True, "id": cur.lastrowid}


@mcp.tool()
def versions(client: str = "", limit: int = 50) -> list[dict[str, Any]]:
    """Latest status per edit file (optionally for one client): the overview sheet's data."""
    sql = ("SELECT v.* FROM edit_versions v JOIN (SELECT file_name, MAX(id) AS id FROM edit_versions GROUP BY file_name) m "
           "ON m.id = v.id")
    params: tuple = ()
    if client:
        sql += " WHERE v.client = ?"
        params = (client,)
    rows = store.rows(sql + " ORDER BY v.id DESC LIMIT ?", params + (limit,))
    for r in rows:
        r["at"] = dt.datetime.fromtimestamp(r["at"]).isoformat(timespec="minutes")
    return rows


@mcp.tool()
def footage_register_sql(client: str, shoot: str, status: str, client_id: int | None = None, raw_files: int | None = None,
                         edited_files: int | None = None, drive_url: str = "", notes: str = "",
                         footage_id: int | None = None) -> dict[str, Any]:
    """INSERT (or UPDATE with footage_id) for the CRM footage_register.
    status: raw_waiting, editing, qc, edited, posted, missing_info."""
    try:
        return {"sql": crmsql.footage_upsert(client=client, shoot=shoot, status=status, client_id=client_id,
                                             raw_files=raw_files, edited_files=edited_files, drive_url=drive_url or None,
                                             notes=notes or None, footage_id=footage_id)}
    except ValueError as e:
        return {"ok": False, "reason": str(e)}
