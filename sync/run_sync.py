"""
Sync runner — downloads your notes and stores them in the local database.

You can run this manually:
    python sync/run_sync.py

Or set it up as a nightly Windows Task Scheduler job so it runs automatically.
"""

import sys
import os
import datetime

# Allow imports from the project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from connectors import onenote, local_folder
from database import store


def run_sync(sources=None, local_folder_path=None, progress_callback=None, notebook_ids=None):
    """
    Syncs notes from the specified sources into the local database.

    Parameters:
        sources           — list of strings: ["onenote"], ["local_folder"], or both
        local_folder_path — path to local folder (required if "local_folder" in sources)
        progress_callback — optional function(message) called during sync for UI updates
    """
    if sources is None:
        sources = ["onenote"]

    all_notes = []

    if "onenote" in sources:
        if progress_callback:
            progress_callback("Connecting to OneNote...")
        notes = onenote.fetch_all_notes(progress_callback=progress_callback, notebook_ids=notebook_ids)
        all_notes.extend(notes)
        if progress_callback:
            progress_callback(f"Fetched {len(notes)} pages from OneNote.")

    if "local_folder" in sources and local_folder_path:
        if progress_callback:
            progress_callback(f"Reading local folder: {local_folder_path}")
        notes = local_folder.fetch_all_notes(
            local_folder_path, progress_callback=progress_callback
        )
        all_notes.extend(notes)
        if progress_callback:
            progress_callback(f"Read {len(notes)} files from local folder.")

    if progress_callback:
        progress_callback("Storing notes in local database...")

    chunk_count = store.store_notes(all_notes, progress_callback=progress_callback)

    summary = (
        f"Sync complete — {len(all_notes)} notes, "
        f"{chunk_count} searchable chunks. "
        f"Time: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"
    )

    if progress_callback:
        progress_callback(summary)

    return summary


if __name__ == "__main__":
    print("Starting sync...")
    result = run_sync(sources=["onenote"], progress_callback=print)
    print(result)
