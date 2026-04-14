"""
Local database — stores and searches your notes using ChromaDB.

Key design decisions (per Codex review 2026-04-13):
  - Embedding model: paraphrase-multilingual-MiniLM-L12-v2 (handles English + Chinese)
  - Each stored document has a metadata header prepended so that section names,
    page titles, and dates are searchable via both vector and keyword search.
  - Two-stage retrieval: large candidate pool → metadata-aware date/section filter
    → page-level diversity → top-N returned to the AI.
  - Hybrid keyword fallback for exact codes (SOP-1-4, etc.).
  - rebuild_index() wipes the collection + sync state for a forced full reindex.
"""

import re
from datetime import datetime

import chromadb
from chromadb.utils import embedding_functions
from config import CHROMA_DB_PATH, CHUNK_SIZE, CHUNK_OVERLAP


# ---------------------------------------------------------------------------
# Embedder — multilingual model handles English + Chinese + mixed queries
# ---------------------------------------------------------------------------
_embedder = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="paraphrase-multilingual-MiniLM-L12-v2"
)

_client = chromadb.PersistentClient(path=CHROMA_DB_PATH)


def _get_collection():
    """
    Returns the ChromaDB collection.
    If the stored collection used a different embedding model, delete and recreate it
    (this is safe because rebuild_index() will re-sync all content anyway).
    """
    try:
        return _client.get_or_create_collection(
            name="notes",
            embedding_function=_embedder,
        )
    except Exception:
        # Embedding function mismatch or corruption — wipe and recreate
        try:
            _client.delete_collection("notes")
        except Exception:
            pass
        return _client.create_collection(
            name="notes",
            embedding_function=_embedder,
        )


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

_MONTH_NAMES = {
    1: ("Jan", "January"),   2: ("Feb", "February"), 3: ("Mar", "March"),
    4: ("Apr", "April"),     5: ("May", "May"),       6: ("Jun", "June"),
    7: ("Jul", "July"),      8: ("Aug", "August"),    9: ("Sep", "September"),
    10: ("Oct", "October"),  11: ("Nov", "November"), 12: ("Dec", "December"),
}

_MONTH_MAP = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4,  "apr": 4, "may": 5,      "june": 6, "jun": 6,
    "july": 7,   "jul": 7, "august": 8,   "aug": 8, "september": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}


def _parse_iso(iso_str):
    """Parse ISO datetime string → datetime, or None on failure."""
    if not iso_str:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%S+00:00", "%Y-%m-%d"):
        try:
            return datetime.strptime(iso_str[:19].rstrip("TZ "), fmt.rstrip("TZ "))
        except Exception:
            pass
    return None


def _date_aliases(iso_str):
    """
    Return a string of date aliases for a note's created_at field, e.g.:
    "2026-04-12 | 2026-04 | 4/2026 | Apr 2026 | April 2026"
    These aliases are embedded in the document header so vector/keyword search
    can find notes by date even when the note body contains no date text.
    """
    dt = _parse_iso(iso_str)
    if not dt:
        return iso_str[:10] if iso_str else "unknown"
    yr, mo = dt.year, dt.month
    short, long_ = _MONTH_NAMES.get(mo, ("", ""))
    parts = [
        dt.strftime("%Y-%m-%d"),
        f"{yr}-{mo:02d}",
        f"{mo}/{yr}",
        f"{short} {yr}",
        f"{long_} {yr}",
    ]
    return " | ".join(parts)


# ---------------------------------------------------------------------------
# Document enrichment
# ---------------------------------------------------------------------------

def _build_searchable_document(note, chunk_text):
    """
    Prepend a compact metadata header to the chunk text before it is embedded.
    This makes title, section, notebook, and all date forms searchable via
    both vector similarity and keyword ($contains) queries.
    """
    ca = note.get("created_at", "")
    ma = note.get("modified_at", "")
    header = (
        f"Title: {note['title']}\n"
        f"Notebook: {note['notebook']}\n"
        f"Section: {note['section']}\n"
        f"Created: {_date_aliases(ca)}\n"
        f"Modified: {_date_aliases(ma)}\n"
        f"Content:\n"
    )
    return header + chunk_text


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

def _chunk_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Splits a long note into overlapping chunks so the AI can handle them."""
    chunks = []
    start  = 0
    while start < len(text):
        chunks.append(text[start:start + size])
        start += size - overlap
    return chunks


# ---------------------------------------------------------------------------
# Per-note operations (used by delta sync)
# ---------------------------------------------------------------------------

def delete_note(page_id: str):
    """Removes all chunks belonging to a specific note from the database."""
    collection = _get_collection()
    results    = collection.get(where={"page_id": {"$eq": page_id}})
    if results["ids"]:
        collection.delete(ids=results["ids"])


def add_note(note: dict):
    """
    Chunks a note, prepends metadata headers, and adds to the database.
    Call delete_note() first if updating an existing note.
    """
    collection = _get_collection()
    raw_chunks = _chunk_text(note["text"])

    documents = []
    metadatas = []
    ids       = []

    for i, chunk in enumerate(raw_chunks):
        if not chunk.strip():
            continue
        chunk_id = f"{note['source']}::{note.get('page_id', note['title'])}::chunk{i}"
        enriched = _build_searchable_document(note, chunk)
        documents.append(enriched)
        metadatas.append({
            "page_id":     note.get("page_id", ""),
            "title":       note["title"],
            "notebook":    note["notebook"],
            "section":     note["section"],
            "created_at":  note.get("created_at", ""),
            "modified_at": note.get("modified_at", ""),
            "onenote_url": note.get("onenote_url", ""),
            "source":      note["source"],
            "chunk_index": i,
        })
        ids.append(chunk_id)

    if documents:
        batch_size = 100
        for i in range(0, len(documents), batch_size):
            collection.add(
                documents=documents[i:i + batch_size],
                metadatas=metadatas[i:i + batch_size],
                ids=ids[i:i + batch_size],
            )

    return len(documents)


def update_note(note: dict):
    """Delete old chunks for this note then add fresh ones."""
    page_id = note.get("page_id", "")
    if page_id:
        delete_note(page_id)
    return add_note(note)


# ---------------------------------------------------------------------------
# Full wipe-and-rebuild
# ---------------------------------------------------------------------------

def store_notes_full(notes, progress_callback=None):
    """Wipes the entire database and rebuilds from scratch."""
    collection = _get_collection()
    existing   = collection.get()
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    total_chunks = 0
    for note in notes:
        total_chunks += add_note(note)
        if progress_callback:
            progress_callback(f"Indexed: {note['notebook']} → {note['title']}")

    return total_chunks


def rebuild_index():
    """
    Wipes the ChromaDB collection and the delta sync state so that the next
    Sync Now performs a full re-download and re-index with the latest settings.
    Call this after changing the embedding model or document enrichment logic.
    """
    import os, json
    import os as _os
    _BASE      = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    state_file = _os.path.join(_BASE, "secrets", "sync_state.json")

    # Wipe ChromaDB collection
    try:
        _client.delete_collection("notes")
    except Exception:
        pass

    # Reset sync state so next sync re-downloads everything
    if os.path.exists(state_file):
        os.remove(state_file)


# ---------------------------------------------------------------------------
# Search helpers
# ---------------------------------------------------------------------------

def _meta_to_hit(doc, meta):
    return {
        "text":        doc,
        "title":       meta.get("title", ""),
        "notebook":    meta.get("notebook", ""),
        "section":     meta.get("section", ""),
        "onenote_url": meta.get("onenote_url", ""),
        "modified_at": meta.get("modified_at", ""),
        "created_at":  meta.get("created_at", ""),
        "page_id":     meta.get("page_id", ""),
        "chunk_index": meta.get("chunk_index", 0),
        "source":      meta.get("source", ""),
    }


def _extract_query_filters(query):
    """
    Parse natural language query for:
      - date range  (year / month)
      - recency     ("newest", "latest", "most recent", "last")
      - section     (Chinese section names or quoted section names in the query)

    Returns:
      {
        "year":    int | None,
        "month":   int | None,
        "recency": bool,        # True → sort by date desc, return most recent
        "section": str | None,  # substring to match against metadata section field
      }
    """
    filters = {"year": None, "month": None, "recency": False, "section": None}
    q       = query

    # --- Recency intent ---
    _RECENCY_RE = re.compile(
        r'\b(newest|latest|most\s+recent|last|recent)\b'
        r'|\b(最新|最近|最新的|上次|上一次)\b',
        re.IGNORECASE,
    )
    if _RECENCY_RE.search(q):
        filters["recency"] = True

    # --- Section name: Chinese text blocks or quoted strings ---
    # Chinese section names like "paul开会笔记", "实验记录", "实验计划"
    cjk_tokens = re.findall(r'[\u4e00-\u9fff\w]*[\u4e00-\u9fff][\u4e00-\u9fff\w]*', q)
    if cjk_tokens:
        # Use the longest CJK-containing token as the section hint
        filters["section"] = max(cjk_tokens, key=len)

    # Quoted strings like "paul开会笔记"
    quoted = re.findall(r'["\u201c\u201d](.*?)["\u201c\u201d]', q)
    if quoted:
        filters["section"] = quoted[0]

    # --- Date filters ---
    # Numeric: 2026-04 or 4/2026
    m = re.search(r'\b(\d{4})-(\d{1,2})\b', q)
    if m:
        yr, mo = int(m.group(1)), int(m.group(2))
        if 2020 <= yr <= 2035 and 1 <= mo <= 12:
            filters["year"], filters["month"] = yr, mo
            return filters

    m = re.search(r'\b(\d{1,2})/(\d{4})\b', q)
    if m:
        mo, yr = int(m.group(1)), int(m.group(2))
        if 2020 <= yr <= 2035 and 1 <= mo <= 12:
            filters["year"], filters["month"] = yr, mo
            return filters

    # Month name + year (either order)
    q_lower = q.lower()
    for month_name, month_num in _MONTH_MAP.items():
        for pattern in [
            rf'\b{month_name}\s+(\d{{4}})\b',
            rf'\b(\d{{4}})\s+{month_name}\b',
        ]:
            m = re.search(pattern, q_lower)
            if m:
                yr = int(m.group(1))
                if 2020 <= yr <= 2035:
                    filters["year"], filters["month"] = yr, month_num
                    return filters

    # Year only
    m = re.search(r'\b(202\d)\b', q)
    if m:
        filters["year"] = int(m.group(1))

    return filters


def _keyword_search(collection, terms, n_results):
    """
    Keyword scan using ChromaDB where_document $contains.
    After document enrichment, section names and date aliases are embedded
    in the document text, so Chinese section names also match here.
    """
    hits     = []
    seen_ids = set()
    for term in terms:
        if not term or len(term.encode("utf-8")) < 2:
            continue
        try:
            res = collection.get(
                where_document={"$contains": term},
                include=["documents", "metadatas"],
                limit=n_results,
            )
            for doc, meta in zip(res["documents"], res["metadatas"]):
                key = (meta.get("page_id", ""), meta.get("chunk_index", 0))
                if key not in seen_ids:
                    seen_ids.add(key)
                    hits.append(_meta_to_hit(doc, meta))
        except Exception:
            pass
    return hits


# ---------------------------------------------------------------------------
# Main search entry point
# ---------------------------------------------------------------------------

def search(query, n_results=20):
    """
    Two-stage hybrid search:

    Stage 1 — large vector candidate pool (up to 6× n_results or 40, whichever
               is larger) using the enriched documents.
    Stage 2 — metadata-aware filtering (date range, section) in Python.
    Then     — page-level diversity (best chunk per page first).
    Also     — keyword fallback for exact codes/abbreviations.

    Returns up to n_results hits with full metadata including page_id and created_at.
    """
    collection = _get_collection()
    count      = collection.count()
    if count == 0:
        return []

    # --- Stage 1: large candidate pool via vector search ---
    candidate_k = min(max(n_results * 6, 40), count)
    vec_res     = collection.query(query_texts=[query], n_results=candidate_k)

    candidates = []
    seen_chunk_keys = set()
    for i, doc in enumerate(vec_res["documents"][0]):
        meta = vec_res["metadatas"][0][i]
        key  = (meta.get("page_id", ""), meta.get("chunk_index", 0))
        seen_chunk_keys.add(key)
        candidates.append(_meta_to_hit(doc, meta))

    # --- Keyword scan for exact tokens (codes, Chinese terms, abbreviations) ---
    # Extract all tokens: identifiers, CJK words, and words 3+ chars
    kw_tokens = re.findall(r'[A-Z0-9][A-Z0-9\-]{1,}', query, re.IGNORECASE)
    kw_tokens += re.findall(r'[\u4e00-\u9fff]+', query)          # Chinese characters
    kw_tokens += re.findall(r'\b\d+[\-/]\d+\b', query)           # date-like: 3/25, SOP-1-4
    kw_tokens += [w for w in re.findall(r'\b\w{3,}\b', query)
                  if w.lower() not in {
                      "the", "and", "for", "from", "that", "this", "with",
                      "have", "been", "will", "what", "which", "where",
                      "about", "notes", "tell", "find", "show", "give",
                      "read", "pull", "summarize", "summary", "please",
                  }]

    kw_hits = _keyword_search(collection, list(set(kw_tokens)), n_results)
    for hit in kw_hits:
        key = (hit["page_id"], hit["chunk_index"])
        if key not in seen_chunk_keys:
            seen_chunk_keys.add(key)
            candidates.append(hit)

    # --- Stage 2: metadata-aware filtering ---
    filters = _extract_query_filters(query)

    # Section filter: keep only hits whose section contains the filter string
    if filters["section"]:
        sec_filter = filters["section"].lower()
        section_matched = [h for h in candidates
                           if sec_filter in h.get("section", "").lower()]
        if section_matched:
            candidates = section_matched
        # If nothing matched the section, keep all candidates (don't drop everything)

    # Date filter
    if filters["year"] or filters["month"]:
        filtered  = []
        unmatched = []
        for hit in candidates:
            dt = _parse_iso(hit.get("created_at", ""))
            if dt is None:
                dt = _parse_iso(hit.get("modified_at", ""))
            match = True
            if dt:
                if filters["year"]  and dt.year  != filters["year"]:
                    match = False
                if filters["month"] and dt.month != filters["month"]:
                    match = False
            else:
                match = False
            (filtered if match else unmatched).append(hit)

        if filtered:
            candidates = filtered
        else:
            candidates = [{"_no_date_match": True, **h} for h in candidates]

    # --- Page-level diversity: best chunk per page first ---
    by_page   = {}
    remainder = []
    for hit in candidates:
        pid = hit.get("page_id") or hit.get("title", "")
        if pid not in by_page:
            by_page[pid] = hit
        else:
            remainder.append(hit)

    diverse = list(by_page.values())
    for hit in remainder:
        if len(diverse) >= n_results:
            break
        diverse.append(hit)

    # --- Recency sort: if user asked for newest/latest, sort by date descending ---
    if filters["recency"]:
        def _sort_key(h):
            dt = _parse_iso(h.get("created_at", "")) or _parse_iso(h.get("modified_at", ""))
            return dt or datetime.min

        diverse.sort(key=_sort_key, reverse=True)

    return diverse[:n_results]


# ---------------------------------------------------------------------------
# Info
# ---------------------------------------------------------------------------

def get_stats():
    """Returns how many chunks are stored in the database."""
    try:
        return _get_collection().count()
    except Exception:
        return 0


def get_database_tree():
    """
    Returns a nested dict:
      {notebook: {section: {chunks, pages: {title: created_at}, source}}}
    """
    try:
        collection = _get_collection()
        if collection.count() == 0:
            return {}

        result = collection.get(include=["metadatas"])
        tree   = {}

        for meta in result["metadatas"]:
            nb  = meta.get("notebook",   "Unknown Notebook")
            sec = meta.get("section",    "Unknown Section")
            pg  = meta.get("title",      "Untitled")
            src = meta.get("source",     "")
            ca  = meta.get("created_at", "")

            tree.setdefault(nb, {})
            tree[nb].setdefault(sec, {"chunks": 0, "pages": {}, "source": src})
            tree[nb][sec]["chunks"] += 1
            existing = tree[nb][sec]["pages"].get(pg, "")
            if not existing or (ca and ca < existing):
                tree[nb][sec]["pages"][pg] = ca

        return tree
    except Exception:
        return {}
