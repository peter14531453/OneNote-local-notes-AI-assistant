"""
OneNote AI Assistant — main chat page.
"""

import sys
import os
import re
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from database import store
from ai import chat
from sync.background import get_status, start_sync, clear_result
from sync.sync_config import load_config
from config import AVAILABLE_MODELS

st.set_page_config(
    page_title="OneNote AI Assistant",
    page_icon="📓",
    layout="wide",
)

if "messages" not in st.session_state:
    st.session_state.messages = []

cfg = load_config()

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("📓 OneNote AI Assistant")
    st.divider()

    st.subheader("AI Model")
    selected_model_name = st.selectbox(
        "Choose model",
        options=list(AVAILABLE_MODELS.keys()),
        index=0,
    )
    selected_model_id = AVAILABLE_MODELS[selected_model_name]
    st.caption(f"`{selected_model_id}`")

    st.divider()

    chunk_count = store.get_stats()
    if chunk_count > 0:
        st.success(f"Database ready — {chunk_count:,} chunks")
    else:
        st.warning("Database empty — go to the **Database** page to sync.")

    st.divider()

    # Quick Sync Now button in sidebar
    sync_status = get_status()
    if sync_status["running"]:
        st.info("⏳ Sync running in background…")
        if st.button("🔄 Refresh", use_container_width=True):
            st.rerun()
    else:
        if sync_status["result"]:
            r = sync_status["result"]
            st.success(
                f"Last sync — {r['new']} new · "
                f"{r['updated']} updated · "
                f"{r['deleted']} removed"
            )
        if sync_status["error"]:
            st.error(f"Last sync failed: {sync_status['error']}")

        if st.button("🔄 Sync Now", use_container_width=True, type="primary"):
            sec_ids     = cfg.get("selected_section_ids", [])
            nb_id       = cfg.get("target_notebook_id")
            loc_folders = cfg.get("local_folders", [])
            sources     = []
            if sec_ids and nb_id: sources.append("onenote")
            if loc_folders:       sources.append("local_folder")

            if not sources:
                st.warning("Nothing selected. Go to the Database page to choose sections.")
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
    if st.button("🗑️ Clear chat history", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# ---------------------------------------------------------------------------
# Main chat area
# ---------------------------------------------------------------------------
st.title("Ask your notes anything")

if chunk_count == 0:
    st.info(
        "Your notes haven't been synced yet. "
        "Go to the **Database** page (left sidebar) to connect your notebooks and sync."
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

    # Patterns that indicate the user is asking about the app itself,
    # not looking for information in their notes.
    _APP_META_RE = re.compile(
        r'\b(why|how).{0,30}(you|bot|app|software|retriev|search|find|miss|fail|bug|mistake|wrong)\b'
        r'|retriev(al|ed|ing)|reindex|rebuild|embedding|chunk|vector'
        r'|\bis\s+this\s+(a\s+)?(bug|problem|issue|error)\b'
        r'|\bwhy\s+(didn\'t|did\s+not|couldn\'t|could\s+not)\s+(you|it)\b',
        re.IGNORECASE,
    )

    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)

        with st.chat_message("assistant"):
            # Route app-meta questions away from note search
            if _APP_META_RE.search(question):
                history = [m for m in st.session_state.messages[:-1]
                           if m["role"] in ("user", "assistant")]
                result = chat.ask(question, [], chat_history=history,
                                  model_id=selected_model_id)
                # Override the "no notes" canned reply for meta questions
                result["answer"] = (
                    "That question is about how the app works rather than your notes. "
                    "Here's my best answer:\n\n" +
                    chat.ask_direct(question, history, selected_model_id)
                )
                result["sources"] = []
            else:
                with st.spinner("Searching notes and thinking…"):
                    chunks  = store.search(question, n_results=20)
                    history = [m for m in st.session_state.messages[:-1]
                               if m["role"] in ("user", "assistant")]
                    result  = chat.ask(
                        question, chunks,
                        chat_history=history,
                        model_id=selected_model_id,
                    )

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
