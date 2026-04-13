"""
Sync runner — delta sync engine.

How it works:
  1. Fetch lightweight metadata (titles, dates) from OneNote — fast, no content download.
  2. Compare against the last saved sync state to find what's new, changed, or deleted.
  3. Only download content for new/changed notes — skip everything else.
  4. Update the database surgically (no full wipe).
  5. Save the new sync state so next sync is equally fast.

First run (no saved state): downloads everything to build the initial database,
then saves state so future syncs are incremental.
"""

import sys
import os
import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from connectors import onenote, local_folder as lf_connector
from database import store
from sync.delta import (
    load_state, save_state,
    compute_onenote_delta, compute_local_delta,
)


def run_sync(sources=None, notebook_ids=None, section_ids=None,
             local_folder_paths=None, progress_callback=None):
    """
    Runs a delta sync for the given sources.

    Parameters:
        sources             — ["onenote"] | ["local_folder"] | both
        notebook_ids        — list of OneNote notebook IDs (None = all)
        local_folder_paths  — list of local folder paths
        progress_callback   — optional function(message) for UI updates

    Returns a summary dict:
    {
        "new":      int,
        "updated":  int,
        "deleted":  int,
        "unchanged":int,
        "errors":   int,
        "message":  str,
    }
    """
    if sources is None:
        sources = ["onenote"]

    def log(msg):
        if progress_callback:
            progress_callback(msg)

    state   = load_state()
    summary = {"new": 0, "updated": 0, "deleted": 0, "unchanged": 0, "errors": 0}

    # -----------------------------------------------------------------------
    # OneNote delta sync
    # -----------------------------------------------------------------------
    if "onenote" in sources:
        log("Fetching notebook metadata from OneNote (no content download yet)…")
        try:
            token      = onenote.get_access_token()
            pages_meta = onenote.fetch_pages_metadata(
                notebook_ids=notebook_ids,
                section_ids=section_ids,
                progress_callback=log,
            )
            log(f"Found {len(pages_meta)} pages in OneNote. Comparing with local database…")

            delta = compute_onenote_delta(pages_meta, state)

            log(
                f"Changes detected — "
                f"New: {len(delta['new'])}  |  "
                f"Updated: {len(delta['changed'])}  |  "
                f"Deleted: {len(delta['deleted'])}  |  "
                f"Unchanged: {len(delta['unchanged'])}"
            )

            # --- Handle deleted notes ---
            for page_id in delta["deleted"]:
                store.delete_note(page_id)
                state["onenote"].pop(page_id, None)
                summary["deleted"] += 1
                log(f"Removed deleted note from database.")

            # --- Download and index new + changed notes ---
            to_download = delta["new"] + delta["changed"]
            for i, page_meta in enumerate(to_download):
                is_update = page_meta in delta["changed"]
                log(
                    f"({'Updating' if is_update else 'Adding'} {i+1}/{len(to_download)}): "
                    f"{page_meta['notebook']} → {page_meta['title']}"
                )
                try:
                    note = onenote.fetch_page_content(page_meta, token, progress_callback=None)
                    if note:
                        store.update_note(note)
                        state.setdefault("onenote", {})[page_meta["page_id"]] = {
                            "modified_at": page_meta["modified_at"],
                            "title":       page_meta["title"],
                        }
                        if is_update:
                            summary["updated"] += 1
                        else:
                            summary["new"] += 1
                    else:
                        log(f"  ⚠ Could not download content for: {page_meta['title']}")
                        summary["errors"] += 1
                except Exception as e:
                    log(f"  ⚠ Error on '{page_meta['title']}': {e}")
                    summary["errors"] += 1

            summary["unchanged"] += len(delta["unchanged"])

        except Exception as e:
            log(f"OneNote sync error: {e}")
            summary["errors"] += 1

    # -----------------------------------------------------------------------
    # Local folder delta sync
    # -----------------------------------------------------------------------
    if "local_folder" in sources and local_folder_paths:
        for folder_path in local_folder_paths:
            log(f"Scanning local folder: {folder_path}")
            try:
                delta = compute_local_delta(folder_path, state)

                log(
                    f"Local changes — "
                    f"New: {len(delta['new'])}  |  "
                    f"Updated: {len(delta['changed'])}  |  "
                    f"Deleted: {len(delta['deleted'])}  |  "
                    f"Unchanged: {len(delta['unchanged'])}"
                )

                # Deleted files
                for fpath in delta["deleted"]:
                    store.delete_note(fpath)
                    state.get("local_folder", {}).pop(fpath, None)
                    summary["deleted"] += 1

                # New + changed files
                to_process = delta["new"] + delta["changed"]
                for i, fpath in enumerate(to_process):
                    is_update = fpath in delta["changed"]
                    log(
                        f"({'Updating' if is_update else 'Adding'} {i+1}/{len(to_process)}): "
                        f"{os.path.basename(fpath)}"
                    )
                    try:
                        notes = lf_connector.fetch_all_notes(
                            os.path.dirname(fpath),
                            progress_callback=None,
                        )
                        # fetch_all_notes returns all files in a folder; filter to just this file
                        notes = [n for n in notes
                                 if n.get("onenote_url") == fpath or
                                 os.path.join(os.path.dirname(fpath), n["title"]) == os.path.splitext(fpath)[0]]

                        for note in notes:
                            note["page_id"] = fpath   # use path as unique ID
                            store.update_note(note)

                        state.setdefault("local_folder", {})[fpath] = {
                            "modified_at": delta["mtimes"][fpath]
                        }
                        if is_update:
                            summary["updated"] += 1
                        else:
                            summary["new"] += 1
                    except Exception as e:
                        log(f"  ⚠ Error on '{os.path.basename(fpath)}': {e}")
                        summary["errors"] += 1

                summary["unchanged"] += len(delta["unchanged"])

            except Exception as e:
                log(f"Local folder sync error: {e}")
                summary["errors"] += 1

    # -----------------------------------------------------------------------
    # Save updated state
    # -----------------------------------------------------------------------
    save_state(state)

    message = (
        f"Sync complete — "
        f"{summary['new']} new  |  "
        f"{summary['updated']} updated  |  "
        f"{summary['deleted']} removed  |  "
        f"{summary['unchanged']} unchanged"
        + (f"  |  ⚠ {summary['errors']} errors" if summary["errors"] else "")
        + f"  —  {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"
    )
    summary["message"] = message
    log(message)
    return summary
