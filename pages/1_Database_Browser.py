"""
Database Browser — shows everything currently stored in the local ChromaDB database.

Accessible from the left sidebar navigation in the Streamlit app.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import streamlit as st
from database import store
from sync.sync_config import load_config

st.set_page_config(page_title="Database Browser", page_icon="🗂️", layout="wide")

st.title("🗂️ Database Browser")
st.caption("Everything currently indexed and searchable in your local database.")

# ---------------------------------------------------------------------------
# Stats bar
# ---------------------------------------------------------------------------

total_chunks = store.get_stats()

if total_chunks == 0:
    st.warning("No notes synced yet. Go back to the main page and click **Sync Notes Now**.")
    st.stop()

tree = store.get_database_tree()
total_notebooks = len(tree)
total_sections  = sum(len(secs) for secs in tree.values())
total_pages     = sum(
    len(sec_data["pages"])
    for secs in tree.values()
    for sec_data in secs.values()
)

col1, col2, col3, col4 = st.columns(4)
col1.metric("Notebooks", total_notebooks)
col2.metric("Sections",  total_sections)
col3.metric("Pages",     total_pages)
col4.metric("Chunks",    total_chunks)

st.divider()

# ---------------------------------------------------------------------------
# Auto-sync status banner
# ---------------------------------------------------------------------------

config = load_config()
auto_ids = config.get("auto_sync_notebook_ids", [])
nb_names = config.get("notebook_names", {})

if auto_ids:
    names = [nb_names.get(nid, nid) for nid in auto_ids]
    sched = config["schedule"]
    freq  = sched["frequency"].capitalize()
    times = ", ".join(sched.get("times", []))
    st.info(
        f"**Auto-sync ON** — {freq} at {times}  \n"
        f"Notebooks: {', '.join(names)}"
    )
else:
    st.info("Auto-sync is **off**. Configure it in the main page sidebar.")

st.divider()

# ---------------------------------------------------------------------------
# Tree view — one expander per notebook
# ---------------------------------------------------------------------------

source_icons = {"onenote": "📓", "local_folder": "📁"}

for nb_name, sections in sorted(tree.items()):
    nb_chunks = sum(s["chunks"] for s in sections.values())
    nb_pages  = sum(len(s["pages"]) for s in sections.values())

    with st.expander(f"**{nb_name}** — {nb_pages} pages · {nb_chunks} chunks", expanded=False):

        for sec_name, sec_data in sorted(sections.items()):
            icon = source_icons.get(sec_data["source"], "📄")
            st.markdown(
                f"{icon} **{sec_name}** — "
                f"{len(sec_data['pages'])} pages, {sec_data['chunks']} chunks"
            )

            # Show individual page titles in a compact list
            for page_title in sorted(sec_data["pages"]):
                st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;• {page_title}")

# ---------------------------------------------------------------------------
# Refresh button (forces Streamlit to re-read the database)
# ---------------------------------------------------------------------------

st.divider()
if st.button("🔄 Refresh", use_container_width=False):
    st.rerun()
