"""
Local database — stores and searches your notes using ChromaDB.

Plain-language explanation:
  Think of this as a smart filing cabinet.
  - When you sync, notes get filed here as searchable chunks of text.
  - When you ask a question, this finds the most relevant chunks
    and hands them to the AI.

  ChromaDB stores everything as files on your computer in the
  database/chroma_db/ folder — no internet needed for search.
"""

import chromadb
from chromadb.utils import embedding_functions
from config import CHROMA_DB_PATH, CHUNK_SIZE, CHUNK_OVERLAP


# Use a small local AI model (downloads once, ~80MB) to understand
# the meaning of text so searches find related ideas, not just keywords.
_embedder = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="all-MiniLM-L6-v2"
)

_client = chromadb.PersistentClient(path=CHROMA_DB_PATH)


def _get_collection():
    return _client.get_or_create_collection(
        name="notes",
        embedding_function=_embedder,
    )


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

def _chunk_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """
    Splits a long note into smaller pieces (chunks) so the AI can
    handle them. Each chunk overlaps slightly with the next so
    ideas that span two chunks aren't lost.
    """
    chunks = []
    start  = 0
    while start < len(text):
        end = start + size
        chunks.append(text[start:end])
        start += size - overlap
    return chunks


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------

def store_notes(notes, progress_callback=None):
    """
    Takes a list of note dicts (from a connector) and stores them
    in the local database, replacing any previously stored notes.
    """
    collection = _get_collection()

    # Clear existing data so we always have a fresh sync
    existing = collection.get()
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    documents = []
    metadatas = []
    ids       = []

    for note in notes:
        chunks = _chunk_text(note["text"])

        for i, chunk in enumerate(chunks):
            if not chunk.strip():
                continue

            chunk_id = f"{note['source']}::{note['notebook']}::{note['title']}::chunk{i}"

            documents.append(chunk)
            metadatas.append({
                "title":       note["title"],
                "notebook":    note["notebook"],
                "section":     note["section"],
                "created_at":  note["created_at"],
                "modified_at": note["modified_at"],
                "onenote_url": note["onenote_url"],
                "source":      note["source"],
                "chunk_index": i,
            })
            ids.append(chunk_id)

        if progress_callback:
            progress_callback(f"Indexed: {note['notebook']} → {note['title']}")

    if documents:
        # Store in batches of 100 to avoid memory issues
        batch_size = 100
        for i in range(0, len(documents), batch_size):
            collection.add(
                documents=documents[i:i+batch_size],
                metadatas=metadatas[i:i+batch_size],
                ids=ids[i:i+batch_size],
            )

    return len(documents)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def search(query, n_results=6):
    """
    Finds the most relevant note chunks for a given question.

    Returns a list of dicts:
    {
        "text":        the chunk text,
        "title":       note title,
        "notebook":    notebook name,
        "section":     section name,
        "onenote_url": link to open in OneNote,
        "modified_at": last edited date,
        "source":      "onenote" or "local_folder",
    }
    """
    collection = _get_collection()

    count = collection.count()
    if count == 0:
        return []

    n_results = min(n_results, count)
    results   = collection.query(query_texts=[query], n_results=n_results)

    hits = []
    for i, doc in enumerate(results["documents"][0]):
        meta = results["metadatas"][0][i]
        hits.append({
            "text":        doc,
            "title":       meta.get("title", ""),
            "notebook":    meta.get("notebook", ""),
            "section":     meta.get("section", ""),
            "onenote_url": meta.get("onenote_url", ""),
            "modified_at": meta.get("modified_at", ""),
            "source":      meta.get("source", ""),
        })

    return hits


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
    Returns a nested dict showing what is currently stored in the database.

    Structure:
    {
        "Notebook Name": {
            "Section Name": {
                "chunks": 12,
                "pages":  {"Page Title", "Page Title 2", ...},
                "source": "onenote" | "local_folder",
            }
        }
    }
    """
    try:
        collection = _get_collection()
        if collection.count() == 0:
            return {}

        result = collection.get(include=["metadatas"])
        tree = {}

        for meta in result["metadatas"]:
            nb  = meta.get("notebook", "Unknown Notebook")
            sec = meta.get("section",  "Unknown Section")
            pg  = meta.get("title",    "Untitled")
            src = meta.get("source",   "")

            tree.setdefault(nb, {})
            tree[nb].setdefault(sec, {"chunks": 0, "pages": set(), "source": src})
            tree[nb][sec]["chunks"] += 1
            tree[nb][sec]["pages"].add(pg)

        return tree
    except Exception:
        return {}
