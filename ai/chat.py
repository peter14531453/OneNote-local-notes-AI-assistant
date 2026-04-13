"""
AI chat — sends your question + relevant notes to Gemini and returns an answer with citations.

Plain-language explanation:
  1. Takes the question you typed and the relevant note chunks found by the database.
  2. Builds a prompt that tells Gemini: "Here are the user's notes. Answer based only on these."
  3. Each source is numbered [1], [2], etc. so Gemini can cite them in the answer.
  4. Returns the answer text and a list of sources to display as clickable links.
"""

import os
import logging
from google.oauth2 import service_account
import vertexai
from vertexai.generative_models import GenerativeModel, GenerationConfig
from config import (
    GOOGLE_PROJECT_ID,
    GOOGLE_LOCATION,
    GOOGLE_MODEL,
    MODEL_FALLBACK_CHAIN,
    SERVICE_ACCOUNT_FILE,
)

logger = logging.getLogger(__name__)


def _init_vertex():
    credentials = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE,
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    vertexai.init(
        project=GOOGLE_PROJECT_ID,
        location=GOOGLE_LOCATION,
        credentials=credentials,
    )


_init_vertex()


def _build_fallback_queue(requested_model_id):
    """
    Returns an ordered list of model IDs to try, starting with the requested model.
    Any models that appear before it in the chain are skipped — we only fall
    *down* to less capable models, never up to ones we didn't ask for.
    """
    try:
        start = MODEL_FALLBACK_CHAIN.index(requested_model_id)
    except ValueError:
        # Model not in chain — try it first, then fall back through the whole chain
        return [requested_model_id] + MODEL_FALLBACK_CHAIN
    return MODEL_FALLBACK_CHAIN[start:]


def ask(question, retrieved_chunks, chat_history=None, model_id=None):
    """
    Sends a question to Gemini with the retrieved note chunks as context.
    If the selected model fails, automatically falls back through the chain
    and reports which model was actually used.

    Parameters:
        question         — the user's question string
        retrieved_chunks — list of dicts from database.store.search()
        chat_history     — list of previous {"role": ..., "content": ...} messages
        model_id         — Vertex AI model ID to use (falls back if unavailable)

    Returns:
        {
            "answer":       the AI's response text (may contain [1], [2] citation markers),
            "sources":      list of source dicts for rendering as links,
            "model_used":   model ID that actually responded,
            "fallback_from": model ID that was originally requested (None if no fallback),
        }
    """
    if not retrieved_chunks:
        return {
            "answer": "I couldn't find any relevant notes to answer your question. "
                      "Please make sure your notes have been synced.",
            "sources":       [],
            "model_used":    model_id or GOOGLE_MODEL,
            "fallback_from": None,
        }

    requested = model_id or GOOGLE_MODEL
    queue = _build_fallback_queue(requested)

    # Build the context block with numbered sources
    context_parts = []
    for i, chunk in enumerate(retrieved_chunks, start=1):
        context_parts.append(
            f"[{i}] From note \"{chunk['title']}\" "
            f"(notebook: {chunk['notebook']}, section: {chunk['section']}, "
            f"last edited: {chunk['modified_at'][:10] if chunk['modified_at'] else 'unknown'}):\n"
            f"{chunk['text']}"
        )
    context = "\n\n---\n\n".join(context_parts)

    # Build conversation history string
    history_text = ""
    if chat_history:
        for msg in chat_history[-6:]:
            role = "User" if msg["role"] == "user" else "Assistant"
            history_text += f"{role}: {msg['content']}\n"

    prompt = f"""You are a research assistant helping a battery researcher find information in their personal notes.

Answer the user's question using ONLY the notes provided below as your source.
- Cite sources using [1], [2], etc. after each relevant statement.
- If the notes don't contain enough information, say so clearly.
- Be concise and accurate.
- Do not make up information that is not in the notes.

{f'Previous conversation:{chr(10)}{history_text}' if history_text else ''}

Notes:
{context}

User question: {question}

Answer:"""

    last_error = None
    for attempt_model in queue:
        try:
            model = GenerativeModel(attempt_model)
            response = model.generate_content(
                prompt,
                generation_config=GenerationConfig(
                    temperature=0.2,
                    max_output_tokens=1024,
                ),
            )
            answer_text = response.text

            sources = []
            for i, chunk in enumerate(retrieved_chunks, start=1):
                sources.append({
                    "number":      i,
                    "title":       chunk["title"],
                    "notebook":    chunk["notebook"],
                    "section":     chunk["section"],
                    "url":         chunk["onenote_url"],
                    "modified_at": chunk["modified_at"][:10] if chunk["modified_at"] else "",
                    "source_type": chunk["source"],
                })

            return {
                "answer":        answer_text,
                "sources":       sources,
                "model_used":    attempt_model,
                "fallback_from": requested if attempt_model != requested else None,
            }

        except Exception as e:
            last_error = e
            logger.warning("Model %s failed: %s — trying next fallback.", attempt_model, e)

    # Every model in the chain failed
    raise RuntimeError(
        f"All models in the fallback chain failed. Last error: {last_error}"
    )
