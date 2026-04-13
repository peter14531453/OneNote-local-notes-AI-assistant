"""
AI chat - sends your question + relevant notes to Gemini via Google Vertex AI.

Uses the unified google-genai SDK (google-genai package).
Authentication uses the service account JSON at secrets/service_account.json,
loaded explicitly so no environment variable setup is needed.
"""

import logging
from functools import lru_cache

import google.auth
from google import genai
from google.genai import types

from config import (
    DEFAULT_MODEL,
    MODEL_FALLBACK_CHAIN,
    GOOGLE_PROJECT_ID,
    GOOGLE_LOCATION,
    SERVICE_ACCOUNT_FILE,
)

logger = logging.getLogger(__name__)


def _location_for_model(model_id):
    """
    Gemini 3 preview text models are currently served from the global endpoint.
    Keep Gemini 2.5 on the configured regional endpoint.
    """
    if model_id.startswith("gemini-3"):
        return "global"
    return GOOGLE_LOCATION


@lru_cache(maxsize=4)
def _make_client(location):
    """
    Build a Vertex AI genai client for a specific location.

    We intentionally do not force api_version="v1". The google-genai SDK
    defaults to beta endpoints, which is the safer choice for preview models.
    """
    credentials, _ = google.auth.load_credentials_from_file(
        SERVICE_ACCOUNT_FILE,
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    return genai.Client(
        vertexai=True,
        project=GOOGLE_PROJECT_ID,
        location=location,
        credentials=credentials,
    )


def _build_fallback_queue(requested_model_id):
    try:
        start = MODEL_FALLBACK_CHAIN.index(requested_model_id)
    except ValueError:
        return [requested_model_id] + MODEL_FALLBACK_CHAIN
    return MODEL_FALLBACK_CHAIN[start:]


def ask(question, retrieved_chunks, chat_history=None, model_id=None):
    """
    Sends a question to Gemini (via Vertex AI) with retrieved note chunks as context.
    Falls back through the model chain if a model is unavailable.
    """
    if not retrieved_chunks:
        return {
            "answer": "I couldn't find any relevant notes to answer your question. "
                      "Please make sure your notes have been synced.",
            "sources": [],
            "model_used": model_id or DEFAULT_MODEL,
            "fallback_from": None,
        }

    requested = model_id or DEFAULT_MODEL
    queue = _build_fallback_queue(requested)

    context_parts = []
    for i, chunk in enumerate(retrieved_chunks, start=1):
        context_parts.append(
            f"[{i}] From note \"{chunk['title']}\" "
            f"(notebook: {chunk['notebook']}, section: {chunk['section']}, "
            f"last edited: {chunk['modified_at'][:10] if chunk['modified_at'] else 'unknown'}):\n"
            f"{chunk['text']}"
        )
    context = "\n\n---\n\n".join(context_parts)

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
        location = _location_for_model(attempt_model)
        try:
            client = _make_client(location)
            response = client.models.generate_content(
                model=attempt_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    max_output_tokens=2048,
                ),
            )
            answer_text = response.text or ""
            if not answer_text.strip():
                raise ValueError("Model returned an empty response; will try next fallback.")

            sources = []
            for i, chunk in enumerate(retrieved_chunks, start=1):
                sources.append({
                    "number": i,
                    "title": chunk["title"],
                    "notebook": chunk["notebook"],
                    "section": chunk["section"],
                    "url": chunk["onenote_url"],
                    "modified_at": chunk["modified_at"][:10] if chunk["modified_at"] else "",
                    "source_type": chunk["source"],
                })

            return {
                "answer": answer_text,
                "sources": sources,
                "model_used": attempt_model,
                "fallback_from": requested if attempt_model != requested else None,
            }

        except Exception as e:
            last_error = e
            logger.warning(
                "Model %s at location %s failed: %s; trying next fallback.",
                attempt_model,
                location,
                e,
            )

    raise RuntimeError(
        f"All models in the fallback chain failed. Last error: {last_error}"
    )


def ask_direct(question, chat_history=None, model_id=None):
    """
    Answer a question without note context — used for app-meta questions
    like "why didn't you find that note?" or "is this a retrieval bug?".
    Returns the answer string directly.
    """
    requested = model_id or DEFAULT_MODEL
    queue     = _build_fallback_queue(requested)

    history_text = ""
    if chat_history:
        for msg in (chat_history or [])[-6:]:
            role = "User" if msg["role"] == "user" else "Assistant"
            history_text += f"{role}: {msg['content']}\n"

    prompt = (
        "You are an AI assistant embedded in a personal OneNote research tool.\n"
        "The user is asking a question about the app's behaviour, not about their notes.\n"
        "Answer honestly and concisely based on your knowledge of how the app works.\n\n"
        + (f"Recent conversation:\n{history_text}\n" if history_text else "")
        + f"User: {question}\n\nAnswer:"
    )

    last_error = None
    for attempt_model in queue:
        location = _location_for_model(attempt_model)
        try:
            client   = _make_client(location)
            response = client.models.generate_content(
                model=attempt_model,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.3, max_output_tokens=1024),
            )
            text = response.text or ""
            if text.strip():
                return text
        except Exception as e:
            last_error = e
            logger.warning("ask_direct: model %s failed: %s", attempt_model, e)

    return f"(Could not generate a response — {last_error})"
