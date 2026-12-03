#!/usr/bin/env python3
"""Remap Cursor SSH-remote chats from DrainBench300 -> AndroidLife on the MacBook.

cursor-migrate only matches file:// workspace folders. DrainBench/AndroidLife are
vscode-remote://ssh-remote+mini1/... so we do the remap manually.

Run this ON THE MACBOOK (not mini1), after quitting Cursor completely:

  osascript -e 'quit app "Cursor"'
  /opt/homebrew/bin/python3 ~/bin/repair-androidlife-chats.py
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

OLD_PATH = "/Users/yuvrajsingh1/Data/DrainBench300"
NEW_PATH = "/Users/yuvrajsingh1/Data/AndroidLife"
OLD_WS = "c5f723955e8303195a1368de81746de9"
NEW_WS = "98158febfa117b74036dd8f104d22db1"

HOME = Path.home()
USER_DIR = HOME / "Library/Application Support/Cursor/User"
WS_ROOT = USER_DIR / "workspaceStorage"
GLOBAL_DB = USER_DIR / "globalStorage" / "state.vscdb"
STORAGE_JSON = USER_DIR / "globalStorage" / "storage.json"
PROJECTS = HOME / ".cursor" / "projects"
BACKUP_ROOT = HOME / "Library/Application Support/cursor-migrate-manual-backups"


def die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def cursor_running() -> bool:
    return subprocess.run(["pgrep", "-x", "Cursor"], capture_output=True).returncode == 0


def prefix_safe_replace(text: str, old: str, new: str) -> str:
    """Replace old path only when not a longer sibling prefix."""
    out: list[str] = []
    i = 0
    while True:
        j = text.find(old, i)
        if j < 0:
            out.append(text[i:])
            break
        end = j + len(old)
        nxt = text[end : end + 1]
        # Skip DrainBench300Something-style continuations
        if nxt and (nxt.isalnum() or nxt in "-_."):
            out.append(text[i:end])
            i = end
            continue
        out.append(text[i:j])
        out.append(new)
        i = end
    return "".join(out)


def replace_paths(text: str) -> str:
    if not isinstance(text, str):
        return text
    text = prefix_safe_replace(text, OLD_PATH, NEW_PATH)
    text = prefix_safe_replace(text, f"file://{OLD_PATH}", f"file://{NEW_PATH}")
    text = text.replace('"name":"DrainBench300"', '"name":"AndroidLife"')
    text = text.replace('"name": "DrainBench300"', '"name": "AndroidLife"')
    return text


def backup() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_ROOT / f"drainbench-to-androidlife-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(GLOBAL_DB, dest / "globalStorage-state.vscdb")
    if STORAGE_JSON.exists():
        shutil.copy2(STORAGE_JSON, dest / "storage.json")
    for wid in (OLD_WS, NEW_WS):
        src = WS_ROOT / wid
        if src.is_dir():
            shutil.copytree(src, dest / f"workspaceStorage-{wid}", dirs_exist_ok=True)
    (dest / "manifest.json").write_text(
        json.dumps(
            {
                "from": OLD_PATH,
                "to": NEW_PATH,
                "oldWorkspaceId": OLD_WS,
                "newWorkspaceId": NEW_WS,
                "createdAt": stamp,
            },
            indent=2,
        )
        + "\n"
    )
    print(f"backup: {dest}")
    return dest


def copy_workspace_storage() -> None:
    src = WS_ROOT / OLD_WS
    dst = WS_ROOT / NEW_WS
    if not src.is_dir():
        die(f"missing origin workspace storage: {src}")
    if not dst.is_dir():
        die(
            f"missing destination workspace storage: {dst} — "
            "open AndroidLife via SSH:mini1 once first"
        )

    workspace_json = (dst / "workspace.json").read_text()
    for child in list(dst.iterdir()):
        if child.name == "workspace.json":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()

    for child in src.iterdir():
        if child.name == "workspace.json":
            continue
        target = dst / child.name
        if child.is_dir():
            shutil.copytree(child, target)
        else:
            shutil.copy2(child, target)

    (dst / "workspace.json").write_text(workspace_json)
    for extra in ("state.vscdb-shm", "state.vscdb-wal"):
        p = dst / extra
        if p.exists():
            p.unlink()
    print(f"workspace-storage: copied {OLD_WS} -> {NEW_WS} (kept AndroidLife workspace.json)")


def patch_global_db() -> None:
    bak = Path(str(GLOBAL_DB) + ".pre-androidlife-repair")
    if not bak.exists():
        shutil.copy2(GLOBAL_DB, bak)

    con = sqlite3.connect(str(GLOBAL_DB))
    cur = con.cursor()

    before_old = cur.execute(
        "SELECT COUNT(*) FROM composerHeaders WHERE workspaceId=?", (OLD_WS,)
    ).fetchone()[0]
    before_new = cur.execute(
        "SELECT COUNT(*) FROM composerHeaders WHERE workspaceId=?", (NEW_WS,)
    ).fetchone()[0]
    print(f"composers before: old={before_old} new={before_new}")

    rows = cur.execute(
        """
        SELECT composerId, workspaceId, value FROM composerHeaders
        WHERE workspaceId = ?
           OR instr(COALESCE(value, ''), ?) > 0
           OR instr(COALESCE(value, ''), ?) > 0
        """,
        (OLD_WS, OLD_PATH, OLD_WS),
    ).fetchall()

    updated = 0
    for composer_id, workspace_id, value in rows:
        next_ws = NEW_WS if workspace_id == OLD_WS else replace_paths(workspace_id or "")
        next_val = replace_paths(value) if isinstance(value, str) else value
        if isinstance(next_val, str) and OLD_WS in next_val:
            next_val = next_val.replace(OLD_WS, NEW_WS)
        if next_ws != workspace_id or next_val != value:
            cur.execute(
                "UPDATE composerHeaders SET workspaceId=?, value=? WHERE composerId=?",
                (next_ws, next_val, composer_id),
            )
            updated += 1

    item_rows = cur.execute("SELECT key, value FROM ItemTable").fetchall()
    item_updated = 0
    for key, value in item_rows:
        next_key = replace_paths(key).replace(OLD_WS, NEW_WS)
        next_val = value
        if isinstance(value, str):
            next_val = replace_paths(value).replace(OLD_WS, NEW_WS)
        if next_key != key or next_val != value:
            if next_key != key:
                cur.execute("DELETE FROM ItemTable WHERE key=?", (key,))
            cur.execute(
                "INSERT OR REPLACE INTO ItemTable (key, value) VALUES (?, ?)",
                (next_key, next_val),
            )
            item_updated += 1

    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "remoteAgentHeaders" in tables:
        cols = [r[1] for r in cur.execute("PRAGMA table_info(remoteAgentHeaders)")]
        print(f"remoteAgentHeaders cols: {cols}")
        for row in cur.execute("SELECT rowid, * FROM remoteAgentHeaders").fetchall():
            rowid = row[0]
            changed = False
            new_vals = []
            for val in row[1:]:
                if isinstance(val, str) and (OLD_PATH in val or OLD_WS in val):
                    new_vals.append(replace_paths(val).replace(OLD_WS, NEW_WS))
                    changed = True
                else:
                    new_vals.append(val)
            if changed:
                setters = ", ".join(f"{c}=?" for c in cols)
                cur.execute(
                    f"UPDATE remoteAgentHeaders SET {setters} WHERE rowid=?",
                    (*new_vals, rowid),
                )

    con.commit()
    after_old = cur.execute(
        "SELECT COUNT(*) FROM composerHeaders WHERE workspaceId=?", (OLD_WS,)
    ).fetchone()[0]
    after_new = cur.execute(
        "SELECT COUNT(*) FROM composerHeaders WHERE workspaceId=?", (NEW_WS,)
    ).fetchone()[0]
    con.close()

    print(f"composerHeaders rows touched: {updated}; ItemTable rows touched: {item_updated}")
    print(f"composers after: old={after_old} new={after_new}")
    if before_old > 0 and after_new == 0:
        die("remap failed — 0 composers on AndroidLife workspace id")
    if after_old > 0:
        print(f"WARNING: {after_old} composers still on old workspace id")


def patch_storage_json() -> None:
    if not STORAGE_JSON.exists():
        return
    text = STORAGE_JSON.read_text()
    next_text = replace_paths(text).replace(OLD_WS, NEW_WS)
    if next_text != text:
        STORAGE_JSON.write_text(next_text)
        print("storage.json: updated")
    else:
        print("storage.json: unchanged")


def migrate_local_projects_dir() -> None:
    old = PROJECTS / "Users-yuvrajsingh1-Data-DrainBench300"
    new = PROJECTS / "Users-yuvrajsingh1-Data-AndroidLife"
    if not old.exists():
        print("cursor-projects: origin project dir missing on MacBook (ok for SSH-only)")
        return
    if new.exists():
        ot = old / "agent-transcripts"
        nt = new / "agent-transcripts"
        if ot.is_dir():
            nt.mkdir(parents=True, exist_ok=True)
            for f in ot.iterdir():
                dest = nt / f.name
                if not dest.exists():
                    if f.is_dir():
                        shutil.copytree(f, dest)
                    else:
                        shutil.copy2(f, dest)
            print(f"cursor-projects: merged transcripts into {new.name}")
        return
    old.rename(new)
    print(f"cursor-projects: renamed {old.name} -> {new.name}")


def main() -> None:
    if os.uname().nodename.startswith("Mac-mini"):
        die("Run this on the MacBook (Cursor client), not on mini1")
    if cursor_running():
        die('Cursor is still running. Quit it fully, then rerun.\n  osascript -e \'quit app "Cursor"\'')
    if not GLOBAL_DB.exists():
        die(f"missing {GLOBAL_DB}")
    backup()
    copy_workspace_storage()
    patch_global_db()
    patch_storage_json()
    migrate_local_projects_dir()
    print("\nDone. Reopen Cursor → SSH: mini1 → AndroidLife.")
    print("Then on mini1, merge remote transcripts:")
    print(
        "  rsync -a ~/.cursor/projects/Users-yuvrajsingh1-Data-DrainBench300/agent-transcripts/ "
        "~/.cursor/projects/Users-yuvrajsingh1-Data-AndroidLife/agent-transcripts/"
    )


if __name__ == "__main__":
    main()
