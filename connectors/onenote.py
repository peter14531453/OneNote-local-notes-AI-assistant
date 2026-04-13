"""
OneNote connector — reads notebooks from Microsoft 365 via Microsoft Graph API.

Plain-language explanation of what this file does:
  1. Logs you in to your Microsoft account (opens a browser window once,
     then remembers your login for future runs).
  2. Downloads every page from your OneNote notebooks.
  3. Extracts the text, creation date, last-edited date, and any
     Word/PDF attachments from each page.
  4. Returns a list of note dictionaries ready to be stored in the database.
"""

import os
import json
import requests
import msal
import fitz          # PyMuPDF — reads PDFs
import docx          # python-docx — reads Word files
from bs4 import BeautifulSoup
from config import (
    MICROSOFT_CLIENT_ID,
    MICROSOFT_TENANT_ID,
    MICROSOFT_SCOPES,
    TOKEN_CACHE_FILE,
)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def _build_msal_app(cache):
    return msal.PublicClientApplication(
        MICROSOFT_CLIENT_ID,
        authority=f"https://login.microsoftonline.com/{MICROSOFT_TENANT_ID}",
        token_cache=cache,
    )


def get_access_token():
    """
    Returns a valid Microsoft access token.
    On first run: opens a browser so you can log in.
    On later runs: uses the saved token automatically.
    """
    cache = msal.SerializableTokenCache()

    if os.path.exists(TOKEN_CACHE_FILE):
        with open(TOKEN_CACHE_FILE, "r") as f:
            cache.deserialize(f.read())

    app = _build_msal_app(cache)
    accounts = app.get_accounts()

    if accounts:
        result = app.acquire_token_silent(MICROSOFT_SCOPES, account=accounts[0])
    else:
        result = None

    if not result:
        # First time: ask user to log in via browser
        flow = app.initiate_device_flow(scopes=MICROSOFT_SCOPES)
        print("\n" + flow["message"])   # prints the URL and code to the terminal
        result = app.acquire_token_by_device_flow(flow)

    # Save token for next time
    os.makedirs(os.path.dirname(TOKEN_CACHE_FILE), exist_ok=True)
    with open(TOKEN_CACHE_FILE, "w") as f:
        f.write(cache.serialize())

    if "access_token" not in result:
        raise Exception(f"Login failed: {result.get('error_description')}")

    return result["access_token"]


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Graph API helpers
# ---------------------------------------------------------------------------

def _get(url, token):
    resp = requests.get(url, headers=_headers(token))
    resp.raise_for_status()
    return resp.json()


def _get_all_pages(url, token):
    """Handles Microsoft Graph pagination (results come in batches)."""
    items = []
    while url:
        data = _get(url, token)
        items.extend(data.get("value", []))
        url = data.get("@odata.nextLink")
    return items


# ---------------------------------------------------------------------------
# Text extraction helpers
# ---------------------------------------------------------------------------

def _html_to_text(html_bytes):
    """Strips HTML tags, returns clean plain text."""
    soup = BeautifulSoup(html_bytes, "lxml")
    return soup.get_text(separator="\n", strip=True)


def _extract_pdf_text(content_bytes):
    try:
        doc = fitz.open(stream=content_bytes, filetype="pdf")
        return "\n".join(page.get_text() for page in doc)
    except Exception:
        return ""


def _extract_word_text(content_bytes):
    try:
        import io
        doc = docx.Document(io.BytesIO(content_bytes))
        return "\n".join(p.text for p in doc.paragraphs)
    except Exception:
        return ""


def _download_attachment(url, token):
    """Downloads a file attached to a OneNote page."""
    resp = requests.get(url, headers=_headers(token))
    if resp.status_code == 200:
        return resp.content
    return None


def _extract_attachments(html_bytes, token):
    """
    Finds Word/PDF attachments embedded in a OneNote page and extracts their text.
    Returns a combined string of all attachment text.
    """
    soup = BeautifulSoup(html_bytes, "lxml")
    texts = []

    for obj in soup.find_all("object", attrs={"data-attachment": True}):
        filename = obj.get("data-attachment", "").lower()
        src = obj.get("data", "")
        if not src:
            continue

        content = _download_attachment(src, token)
        if not content:
            continue

        if filename.endswith(".pdf"):
            texts.append(_extract_pdf_text(content))
        elif filename.endswith(".docx") or filename.endswith(".doc"):
            texts.append(_extract_word_text(content))

    return "\n\n".join(t for t in texts if t.strip())


# ---------------------------------------------------------------------------
# Main sync function
# ---------------------------------------------------------------------------

def fetch_notebooks():
    """
    Fetches the list of OneNote notebooks WITHOUT downloading any content.
    Fast — used to populate the notebook selector in the UI.

    Returns a list of dicts: [{"id": "...", "name": "..."}, ...]
    """
    token = get_access_token()
    raw = _get_all_pages(f"{GRAPH_BASE}/me/onenote/notebooks", token)
    return [{"id": nb["id"], "name": nb["displayName"]} for nb in raw]


def fetch_all_notes(progress_callback=None, notebook_ids=None):
    """
    Fetches notes from OneNote notebooks.

    Parameters:
        progress_callback — optional function(message) for UI progress updates
        notebook_ids      — optional list of notebook IDs to sync.
                            If None or empty, ALL notebooks are synced.

    Returns a list of dicts, each representing one page:
    {
        "title":         page title,
        "notebook":      notebook name,
        "section":       section name,
        "text":          full plain text content,
        "created_at":    ISO date string,
        "modified_at":   ISO date string,
        "onenote_url":   link to open the page in OneNote,
        "source":        "onenote",
    }
    """
    token = get_access_token()
    notes = []

    # Get all notebooks then filter if the caller specified a subset
    notebooks = _get_all_pages(f"{GRAPH_BASE}/me/onenote/notebooks", token)
    if notebook_ids:
        notebooks = [nb for nb in notebooks if nb["id"] in notebook_ids]

    for nb in notebooks:
        nb_name = nb["displayName"]
        nb_id   = nb["id"]

        # Get sections in this notebook
        sections = _get_all_pages(
            f"{GRAPH_BASE}/me/onenote/notebooks/{nb_id}/sections", token
        )

        for sec in sections:
            sec_name = sec["displayName"]
            sec_id   = sec["id"]

            # Get pages in this section
            pages = _get_all_pages(
                f"{GRAPH_BASE}/me/onenote/sections/{sec_id}/pages", token
            )

            for page in pages:
                page_id    = page["id"]
                page_title = page.get("title", "Untitled")
                created_at  = page.get("createdDateTime", "")
                modified_at = page.get("lastModifiedDateTime", "")
                onenote_url = page.get("links", {}).get("oneNoteWebUrl", {}).get("href", "")

                if progress_callback:
                    progress_callback(f"Reading: {nb_name} → {sec_name} → {page_title}")

                # Download page content (HTML)
                content_resp = requests.get(
                    f"{GRAPH_BASE}/me/onenote/pages/{page_id}/content",
                    headers=_headers(token),
                )

                if content_resp.status_code != 200:
                    continue

                html_bytes = content_resp.content
                page_text  = _html_to_text(html_bytes)
                attachment_text = _extract_attachments(html_bytes, token)

                full_text = page_text
                if attachment_text:
                    full_text += "\n\n[Attachments]\n" + attachment_text

                notes.append({
                    "title":       page_title,
                    "notebook":    nb_name,
                    "section":     sec_name,
                    "text":        full_text,
                    "created_at":  created_at,
                    "modified_at": modified_at,
                    "onenote_url": onenote_url,
                    "source":      "onenote",
                })

    return notes
