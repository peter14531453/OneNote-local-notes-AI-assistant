"""
Database page — manage everything related to your synced data:
  - Connect to OneNote (loads available section names, rarely needed after first time)
  - Add local folders / files
  - Sync Now (delta sync — section filter lives here, continues in background)
  - Rebuild Search Index
  - View the full database tree
"""

import sys
import os
import time
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st

from database import store
from sync.sync_config import load_config, save_config
from sync.delta import load_state
from sync.background import get_status, start_sync, clear_result
from connectors.onenote import fetch_target_notebook_sections

TARGET_NOTEBOOK = "research计划"

st.set_page_config(page_title="Database", page_icon="🗂️", layout="wide")
st.title("🗂️ Database")

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
if "sections_loaded" not in st.session_state:
    st.session_state.sections_loaded = False
if "sections_list" not in st.session_state:
    st.session_state.sections_list = []

cfg   = load_config()
state = load_state()

# ---------------------------------------------------------------------------
# Top metrics
# ---------------------------------------------------------------------------
total_chunks    = store.get_stats()
tree            = store.get_database_tree()
total_notebooks = len(tree)
total_sections  = sum(len(s) for s in tree.values())
total_pages     = sum(len(sd["pages"]) for s in tree.values() for sd in s.values())

c1, c2, c3, c4 = st.columns(4)
c1.metric("Notebooks indexed", total_notebooks)
c2.metric("Sections indexed",  total_sections)
c3.metric("Pages indexed",     total_pages)
c4.metric("Searchable chunks", f"{total_chunks:,}")

synced_count = len(state.get("onenote", {})) + len(state.get("local_folder", {}))
if synced_count:
    st.caption(
        f"Delta state tracking {synced_count} notes — next sync will only download what changed."
    )

st.divider()

# ===========================================================================
# SECTION 1 — OneNote Connection
# Only used to authenticate and load the list of available section names.
# After clicking once, section names are saved and this is rarely needed again.
# ===========================================================================
st.subheader("🔗 OneNote Connection")

connected = bool(cfg.get("target_notebook_id"))
if connected:
    st.success(
        f'Connected to **{cfg.get("target_notebook_name", TARGET_NOTEBOOK)}** '
        f'— {len(cfg.get("section_names", {}))} sections loaded.'
    )
else:
    st.info(
        f'Not connected yet. Click below to sign in and load sections from "{TARGET_NOTEBOOK}".'
    )

if st.button("🔗 Connect / Refresh section list"):
    with st.spinner("Connecting to Microsoft… (check the terminal if a login code appears)"):
        try:
            notebook, sections = fetch_target_notebook_sections(TARGET_NOTEBOOK)
            st.session_state.sections_list   = sections
            st.session_state.sections_loaded = True

            cfg["target_notebook_id"]   = notebook["id"]
            cfg["target_notebook_name"] = notebook["name"]
            cfg["section_names"]        = {s["id"]: s["name"] for s in sections}

            # Remove any stale IDs that no longer exist in the notebook
            existing_ids = {s["id"] for s in sections}
            cfg["selected_section_ids"] = [
                sid for sid in cfg["selected_section_ids"] if sid in existing_ids
            ]
            save_config(cfg)
            st.success(
                f"Found {len(sections)} sections in \"{notebook['name']}\". "
                "Choose which ones to sync in the Sync Now section below."
            )
        except Exception as e:
            st.error(f"Connection failed: {e}")

st.divider()

# ===========================================================================
# SECTION 2 — Local Folders
# ===========================================================================
st.subheader("📁 Local Folders & Files")
st.caption("Index PDFs, Word docs, and text files from your computer alongside your OneNote notes.")


def _pick_folder_native():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.wm_attributes("-topmost", 1)
        folder = filedialog.askdirectory(title="Select folder to add to database")
        root.destroy()
        return folder or ""
    except Exception as e:
        return f"ERROR:{e}"


if st.button("➕ Add local folder to database"):
    chosen = _pick_folder_native()
    if chosen.startswith("ERROR:"):
        st.error(f"Could not open folder picker: {chosen[6:]}")
    elif chosen and chosen not in cfg["local_folders"]:
        cfg["local_folders"].append(chosen)
        save_config(cfg)
        st.success(f"Added: {chosen}")
        st.rerun()
    elif chosen in cfg["local_folders"]:
        st.info("That folder is already added.")

if cfg["local_folders"]:
    to_remove = []
    for fp in cfg["local_folders"]:
        col_path, col_del = st.columns([6, 1])
        with col_path:
            st.write(f"`{fp}`")
        with col_del:
            if st.button("🗑️", key=f"del_{fp}", help="Remove"):
                to_remove.append(fp)
    if to_remove:
        for fp in to_remove:
            cfg["local_folders"].remove(fp)
        save_config(cfg)
        st.rerun()
else:
    st.info("No local folders added yet.")

st.divider()

# ===========================================================================
# SECTION 3 — Sync Now
# The section checklist lives here — it is the persistent filter for every
# future sync, from both this page and the chat sidebar.
# ===========================================================================
st.subheader("🔄 Sync Now")

sync_status = get_status()

# --- Section filter (always visible, saved permanently) ---
# Build section list from session state or saved config
if st.session_state.sections_loaded and st.session_state.sections_list:
    sec_list = st.session_state.sections_list
elif cfg.get("section_names"):
    sec_list = [{"id": k, "name": v} for k, v in cfg["section_names"].items()]
else:
    sec_list = []

if sec_list:
    st.caption(
        "Check the sections you want to sync. "
        "This selection is remembered — every future **Sync Now** (here or in the sidebar) "
        "will only sync the checked sections."
    )
    col_all, col_none, _ = st.columns([1, 1, 5])
    with col_all:
        if st.button("✅ Select All"):
            cfg["selected_section_ids"] = [s["id"] for s in sec_list]
            save_config(cfg)
            st.rerun()
    with col_none:
        if st.button("⬜ Deselect All"):
            cfg["selected_section_ids"] = []
            save_config(cfg)
            st.rerun()

    new_selected = []
    for sec in sec_list:
        sid     = sec["id"]
        checked = st.checkbox(
            sec["name"],
            value=(sid in cfg["selected_section_ids"]),
            key=f"sec_{sid}",
        )
        if checked:
            new_selected.append(sid)

    if new_selected != cfg["selected_section_ids"]:
        cfg["selected_section_ids"] = new_selected
        save_config(cfg)

elif cfg.get("target_notebook_id"):
    st.info("Section list is empty — click **Connect / Refresh section list** above.")
else:
    st.info(
        "Connect to OneNote first (section above) to load the list of sections to sync."
    )

st.write("")  # spacing before the sync button

# --- Sync status display ---
if sync_status["running"]:
    st.info("⏳ Sync is running in the background — you can safely navigate to other pages.")
    if sync_status["log"]:
        st.code("\n".join(sync_status["log"][-8:]))
    if st.button("🔄 Refresh status"):
        st.rerun()
    time.sleep(2)
    st.rerun()

elif sync_status["result"]:
    r = sync_status["result"]
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("New notes",       r["new"])
    col2.metric("Updated notes",   r["updated"])
    col3.metric("Removed notes",   r["deleted"])
    col4.metric("Unchanged notes", r["unchanged"])
    if r.get("errors"):
        st.warning(f"{r['errors']} note(s) had errors.")
    else:
        st.success("Last sync completed successfully!")
    if st.button("Clear"):
        clear_result()
        st.rerun()

elif sync_status["error"]:
    st.error(f"Last sync failed: {sync_status['error']}")
    if st.button("Clear error"):
        clear_result()
        st.rerun()

# --- Sync Now button ---
if not sync_status["running"]:
    sec_ids     = cfg.get("selected_section_ids", [])
    nb_id       = cfg.get("target_notebook_id")
    loc_folders = cfg.get("local_folders", [])
    sources     = []
    if sec_ids and nb_id:
        sources.append("onenote")
    if loc_folders:
        sources.append("local_folder")

    is_first_sync = synced_count == 0
    if is_first_sync and sources:
        st.info(
            "**First sync** — will download all checked sections in full. "
            "Future syncs will only download what changed."
        )

    if st.button("🔄 Sync Now", use_container_width=True, type="primary"):
        if not sources:
            st.warning(
                "Nothing to sync. Check at least one section above, or add a local folder."
            )
        else:
            started = start_sync(
                sources=sources,
                notebook_ids=[nb_id] if nb_id else None,
                section_ids=sec_ids if sec_ids else None,
                local_folder_paths=loc_folders if loc_folders else None,
            )
            if started:
                st.rerun()
            else:
                st.info("A sync is already running.")

st.divider()

# ===========================================================================
# SECTION 4 — Rebuild Search Index
# ===========================================================================
st.subheader("🔧 Rebuild Search Index")
st.caption(
    "Use this after app updates (new embedding model, metadata changes, etc.). "
    "Clears the local database and sync state — the next Sync Now re-downloads "
    "and re-indexes everything from scratch."
)

if not sync_status["running"]:
    with st.expander("⚠️ Rebuild — click to expand"):
        st.warning(
            "This will **delete all indexed data** and reset sync history. "
            "The next Sync Now will re-download all checked sections."
        )
        if st.button("🗑️ Clear database and reset sync state", type="secondary"):
            store.rebuild_index()
            clear_result()
            st.success(
                "Database cleared. Now click **Sync Now** above to re-download and re-index all notes."
            )
            st.rerun()
else:
    st.info("Stop the running sync before rebuilding.")

st.divider()

# ===========================================================================
# SECTION 5 — Database Tree
# ===========================================================================
st.subheader("📂 Current Database Contents")


def _parse_date(iso_str):
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%S+00:00", "%Y-%m-%d"):
        try:
            return datetime.strptime(iso_str[:len(fmt) + 2].rstrip("Z"), fmt.rstrip("Z"))
        except Exception:
            pass
    return datetime.min


MONTH_NAMES = [
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
]

if total_chunks == 0:
    st.info("The database is empty. Check sections above and click Sync Now.")
else:
    source_icons = {"onenote": "📓", "local_folder": "📁"}

    for nb_name, sections in sorted(tree.items()):
        nb_chunks = sum(s["chunks"] for s in sections.values())
        nb_pages  = sum(len(s["pages"]) for s in sections.values())

        with st.expander(
            f"**{nb_name}** — {nb_pages} pages · {nb_chunks} chunks",
            expanded=False,
        ):
            for sec_name, sec_data in sorted(sections.items()):
                icon = source_icons.get(sec_data["source"], "📄")

                by_year = {}
                for title, ca in sec_data["pages"].items():
                    dt = _parse_date(ca) if ca else datetime.min
                    yr = dt.year  if dt != datetime.min else 0
                    mo = dt.month if dt != datetime.min else 0
                    by_year.setdefault(yr, {}).setdefault(mo, []).append((title, dt))

                sec_pages = sum(len(p) for m in by_year.values() for p in m.values())
                with st.expander(
                    f"{icon} **{sec_name}** — {sec_pages} pages · {sec_data['chunks']} chunks",
                    expanded=False,
                ):
                    for yr in sorted(by_year.keys(), reverse=True):
                        yr_label = str(yr) if yr else "Unknown date"
                        yr_total = sum(len(p) for p in by_year[yr].values())
                        with st.expander(f"📅 **{yr_label}** — {yr_total} pages", expanded=False):
                            for mo in sorted(by_year[yr].keys(), reverse=True):
                                mo_label = MONTH_NAMES[mo] if 1 <= mo <= 12 else "Unknown month"
                                pages_in_month = sorted(
                                    by_year[yr][mo], key=lambda x: x[1], reverse=True
                                )
                                with st.expander(
                                    f"🗓 **{mo_label}** — {len(pages_in_month)} pages",
                                    expanded=False,
                                ):
                                    for title, dt in pages_in_month:
                                        date_str = dt.strftime("%Y-%m-%d") if dt != datetime.min else ""
                                        suffix   = f"  <small>{date_str}</small>" if date_str else ""
                                        st.markdown(f"• {title}{suffix}", unsafe_allow_html=True)

    if st.button("🔄 Refresh view"):
        st.rerun()
