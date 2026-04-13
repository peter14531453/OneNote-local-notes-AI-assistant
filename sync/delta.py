"""
Delta sync state — tracks what was synced last time so we only
re-download notes that are new or changed.

Local state is saved to secrets/sync_state.json after every successful sync.

Structure of sync_state.json:
{
  "onenote": {
    "<page_id>": {
      "modified_at": "2025-01-01T12:00:00Z",   <- from OneNote cloud
      "title":       "My Note"
    }
  },
  "local_folder": {
    "/full/path/to/file.pdf": {
      "modified_at": "1704067200.0"             <- file's mtime as string
    }
  }
}
"""

import json
import os

import os as _os
_BASE      = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
STATE_FILE = _os.path.join(_BASE, "secrets", "sync_state.json")


def load_state():
    """Load the last sync state from disk. Returns empty state if first run."""
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {"onenote": {}, "local_folder": {}}


def save_state(state):
    """Save the current sync state to disk."""
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def compute_onenote_delta(cloud_pages, state):
    """
    Compares cloud page metadata against the last saved state.

    Parameters:
        cloud_pages — list of dicts with at least {page_id, modified_at, title}
        state       — the full state dict from load_state()

    Returns a dict:
    {
        "new":       [page dicts to download and add],
        "changed":   [page dicts to re-download and update],
        "deleted":   [page_id strings to remove from DB],
        "unchanged": [page_id strings — skip these],
    }
    """
    local_onenote = state.get("onenote", {})
    cloud_by_id   = {p["page_id"]: p for p in cloud_pages}

    new       = []
    changed   = []
    unchanged = []
    deleted   = [pid for pid in local_onenote if pid not in cloud_by_id]

    for pid, page in cloud_by_id.items():
        if pid not in local_onenote:
            new.append(page)
        elif page["modified_at"] != local_onenote[pid]["modified_at"]:
            changed.append(page)
        else:
            unchanged.append(pid)

    return {"new": new, "changed": changed, "deleted": deleted, "unchanged": unchanged}


def compute_local_delta(folder_path, state):
    """
    Compares local files in folder_path against the last saved state.

    Returns same structure as compute_onenote_delta, but uses file paths as IDs.
    'new' and 'changed' entries are file path strings.
    """
    import os

    SUPPORTED = {".pdf", ".docx", ".doc", ".txt", ".md"}
    local_folder_state = state.get("local_folder", {})

    current_files = {}
    for root, dirs, files in os.walk(folder_path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext in SUPPORTED:
                path  = os.path.join(root, fname)
                mtime = str(os.path.getmtime(path))
                current_files[path] = mtime

    new       = [p for p, m in current_files.items() if p not in local_folder_state]
    changed   = [p for p, m in current_files.items()
                 if p in local_folder_state and m != local_folder_state[p]["modified_at"]]
    deleted   = [p for p in local_folder_state if p not in current_files]
    unchanged = [p for p in current_files if p not in new and p not in changed]

    return {
        "new":       new,
        "changed":   changed,
        "deleted":   deleted,
        "unchanged": unchanged,
        "mtimes":    current_files,   # passed through so run_sync can save state
    }
