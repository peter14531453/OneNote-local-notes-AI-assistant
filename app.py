"""
OneNote AI Assistant — main Streamlit app.

This is the chat interface. It lets you:
  - Ask questions about your notes
  - See AI answers with clickable source references
  - Trigger a sync from the sidebar
  - Select which notebooks to sync
  - Configure an auto-sync schedule
"""

import sys
import os
import datetime
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from database import store
from ai import chat
from sync.run_sync import run_sync
from sync.sync_config import load_config, save_config
from sync.auto_sync import start_scheduler, restart_scheduler, last_auto_sync
from connectors.onenote import fetch_notebooks
from config import AVAILABLE_MODELS

# ---------------------------------------------------------------------------
# Start the background auto-sync scheduler (once per process)
# ---------------------------------------------------------------------------

start_scheduler()

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="OneNote AI Assistant",
    page_icon="📓",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Session state initialisation
# ---------------------------------------------------------------------------

if "messages"          not in st.session_state: st.session_state.messages          = []
if "last_sync"         not in st.session_state: st.session_state.last_sync         = None
if "sync_log"          not in st.session_state: st.session_state.sync_log          = []
if "notebooks"         not in st.session_state: st.session_state.notebooks         = []  # [{id, name}]
if "notebooks_loaded"  not in st.session_state: st.session_state.notebooks_loaded  = False

# Load persisted config
cfg = load_config()

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("📓 OneNote AI Assistant")
    st.divider()

    # ── AI Model selector ──────────────────────────────────────────────────
    st.subheader("AI Model")
    selected_model_name = st.selectbox(
        "Choose model",
        options=list(AVAILABLE_MODELS.keys()),
        index=0,
    )
    selected_model_id = AVAILABLE_MODELS[selected_model_name]
    st.caption(f"`{selected_model_id}`")

    st.divider()

    # ── OneNote connection & notebook selector ─────────────────────────────
    st.subheader("OneNote Notebooks")

    connect_col, refresh_col = st.columns([3, 1])
    with connect_col:
        connect_btn = st.button("🔗 Connect / Refresh list", use_container_width=True)
    with refresh_col:
        pass  # layout spacer

    if connect_btn:
        with st.spinner("Connecting to Microsoft…"):
            try:
                st.session_state.notebooks = fetch_notebooks()
                st.session_state.notebooks_loaded = True
                # Update stored names map
                cfg["notebook_names"] = {
                    nb["id"]: nb["name"] for nb in st.session_state.notebooks
                }
                save_config(cfg)
                st.success(f"Found {len(st.session_state.notebooks)} notebooks.")
            except Exception as e:
                st.error(f"Connection failed: {e}")

    # Show notebook checkboxes once loaded
    selected_ids   = []
    auto_sync_ids  = []

    if st.session_state.notebooks_loaded and st.session_state.notebooks:
        st.caption("**Select notebooks to sync:**")

        for nb in st.session_state.notebooks:
            nb_id   = nb["id"]
            nb_name = nb["name"]

            col_check, col_auto = st.columns([3, 2])
            with col_check:
                sync_on = st.checkbox(
                    nb_name,
                    value=(nb_id in cfg["selected_notebook_ids"]),
                    key=f"nb_{nb_id}",
                )
            with col_auto:
                auto_on = st.checkbox(
                    "auto",
                    value=(nb_id in cfg["auto_sync_notebook_ids"]),
                    key=f"auto_{nb_id}",
                    disabled=not sync_on,
                    help="Include in auto-sync schedule",
                )

            if sync_on:
                selected_ids.append(nb_id)
            if sync_on and auto_on:
                auto_sync_ids.append(nb_id)

        # Save selections whenever they change
        if (selected_ids  != cfg["selected_notebook_ids"] or
                auto_sync_ids != cfg["auto_sync_notebook_ids"]):
            cfg["selected_notebook_ids"]   = selected_ids
            cfg["auto_sync_notebook_ids"]  = auto_sync_ids
            save_config(cfg)

    elif not st.session_state.notebooks_loaded:
        # Show previously saved selections as read-only labels until user refreshes
        saved_names = cfg.get("notebook_names", {})
        saved_ids   = cfg.get("selected_notebook_ids", [])
        if saved_ids:
            st.caption("Previously selected notebooks:")
            for nid in saved_ids:
                st.markdown(f"• {saved_names.get(nid, nid)}")
            selected_ids  = saved_ids
            auto_sync_ids = cfg.get("auto_sync_notebook_ids", [])
        else:
            st.info("Click **Connect** to list your notebooks.")
    else:
        selected_ids  = cfg.get("selected_notebook_ids", [])
        auto_sync_ids = cfg.get("auto_sync_notebook_ids", [])

    st.divider()

    # ── Local folder (optional) ────────────────────────────────────────────
    st.subheader("Local Folder (optional)")
    use_local  = st.checkbox("Also sync a local folder", value=False)
    local_path = None
    if use_local:
        local_path = st.text_input(
            "Folder path",
            placeholder=r"e.g. C:\Users\you\Documents\Research",
        )

    st.divider()

    # ── Manual sync now ────────────────────────────────────────────────────
    chunk_count = store.get_stats()
    if chunk_count > 0:
        st.success(f"Database ready — {chunk_count:,} indexed chunks")
        if st.session_state.last_sync:
            st.caption(f"Last manual sync: {st.session_state.last_sync}")
        if last_auto_sync["time"]:
            status_icon = "✅" if last_auto_sync["status"] == "ok" else "⚠️"
            st.caption(f"Last auto-sync: {status_icon} {last_auto_sync['time']}")
    else:
        st.warning("No notes synced yet.")

    sync_button = st.button("🔄 Sync Notes Now", use_container_width=True, type="primary")

    if sync_button:
        sources = ["onenote"] if selected_ids or not st.session_state.notebooks_loaded else []
        if use_local and local_path:
            sources.append("local_folder")

        if not sources and not selected_ids:
            st.error("No notebooks selected. Click Connect to choose notebooks first.")
        else:
            log_placeholder = st.empty()
            st.session_state.sync_log = []

            def log(msg):
                st.session_state.sync_log.append(msg)
                log_placeholder.info("\n".join(st.session_state.sync_log[-5:]))

            with st.spinner("Syncing…"):
                try:
                    result = run_sync(
                        sources=sources if sources else ["onenote"],
                        local_folder_path=local_path,
                        progress_callback=log,
                        notebook_ids=selected_ids if selected_ids else None,
                    )
                    st.session_state.last_sync = datetime.datetime.now().strftime(
                        "%Y-%m-%d %H:%M"
                    )
                    st.success("Sync complete!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Sync failed: {e}")

    st.divider()

    # ── Auto-sync schedule ─────────────────────────────────────────────────
    with st.expander("⏰ Auto-sync Schedule", expanded=False):
        sched = cfg["schedule"]

        frequency = st.selectbox(
            "Frequency",
            options=["daily", "weekly", "monthly"],
            index=["daily", "weekly", "monthly"].index(sched["frequency"]),
        )

        # Time picker — allow multiple times per day
        st.caption("Sync times (add up to 4 times per day):")
        saved_times = sched.get("times", ["09:00"])
        time_slots  = []

        for i in range(4):
            default_val = None
            if i < len(saved_times):
                h, m = map(int, saved_times[i].split(":"))
                default_val = datetime.time(h, m)

            if i == 0 or (i > 0 and time_slots[i-1] is not None):
                t = st.time_input(
                    f"Time {i+1}" if i > 0 else "Time",
                    value=default_val,
                    key=f"sync_time_{i}",
                )
                time_slots.append(t)
            else:
                break

        new_times = [t.strftime("%H:%M") for t in time_slots if t is not None]

        # Day-of-week selector (weekly only)
        new_days = sched.get("days_of_week", list(range(7)))
        if frequency == "weekly":
            day_labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            day_cols   = st.columns(7)
            new_days   = []
            for idx, (col, label) in enumerate(zip(day_cols, day_labels)):
                with col:
                    if st.checkbox(label, value=(idx in sched.get("days_of_week", list(range(7)))),
                                   key=f"day_{idx}"):
                        new_days.append(idx)

        # Day-of-month selector (monthly only)
        new_dom = sched.get("day_of_month", 1)
        if frequency == "monthly":
            new_dom = st.number_input(
                "Day of month", min_value=1, max_value=28, value=new_dom
            )

        if st.button("💾 Save schedule", use_container_width=True):
            cfg["schedule"] = {
                "frequency":    frequency,
                "times":        new_times,
                "days_of_week": new_days,
                "day_of_month": int(new_dom),
            }
            save_config(cfg)
            restart_scheduler()
            st.success("Schedule saved and applied!")

    st.divider()

    if st.button("🗑️ Clear chat history", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# ---------------------------------------------------------------------------
# Main area — chat interface
# ---------------------------------------------------------------------------

st.title("Ask your notes anything")

if chunk_count == 0:
    st.info(
        "Your notes haven't been synced yet. "
        "Click **Sync Notes Now** in the sidebar to get started."
    )
else:
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

            if msg["role"] == "assistant" and msg.get("sources"):
                with st.expander("📎 Sources", expanded=False):
                    for src in msg["sources"]:
                        col1, col2 = st.columns([3, 1])
                        with col1:
                            if src["url"] and src["source_type"] == "onenote":
                                st.markdown(
                                    f"**[{src['number']}] [{src['title']}]({src['url']})**  \n"
                                    f"{src['notebook']} › {src['section']}"
                                )
                            else:
                                st.markdown(
                                    f"**[{src['number']}] {src['title']}**  \n"
                                    f"{src['notebook']} › {src['section']}"
                                )
                        with col2:
                            if src["modified_at"]:
                                st.caption(f"Edited: {src['modified_at']}")

    question = st.chat_input("Ask a question about your notes…")

    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        with st.chat_message("assistant"):
            with st.spinner("Searching notes and thinking…"):
                chunks  = store.search(question, n_results=6)
                history = [
                    m for m in st.session_state.messages[:-1]
                    if m["role"] in ("user", "assistant")
                ]
                result  = chat.ask(
                    question, chunks,
                    chat_history=history,
                    model_id=selected_model_id,
                )

            # Fallback warning
            if result.get("fallback_from"):
                st.warning(
                    f"⚠️ **{result['fallback_from']}** did not respond. "
                    f"Answer generated by **{result['model_used']}** instead."
                )

            st.markdown(result["answer"])

            if result["sources"]:
                with st.expander("📎 Sources", expanded=True):
                    for src in result["sources"]:
                        col1, col2 = st.columns([3, 1])
                        with col1:
                            if src["url"] and src["source_type"] == "onenote":
                                st.markdown(
                                    f"**[{src['number']}] [{src['title']}]({src['url']})**  \n"
                                    f"{src['notebook']} › {src['section']}"
                                )
                            else:
                                st.markdown(
                                    f"**[{src['number']}] {src['title']}**  \n"
                                    f"{src['notebook']} › {src['section']}"
                                )
                        with col2:
                            if src["modified_at"]:
                                st.caption(f"Edited: {src['modified_at']}")

        st.session_state.messages.append({
            "role":    "assistant",
            "content": result["answer"],
            "sources": result["sources"],
        })
