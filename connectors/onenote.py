"""
OneNote connector — reads notebooks from Microsoft 365 via Microsoft Graph API.

Key behaviours:
  - Authenticates once via device-flow login, then reuses a saved token.
  - fetch_pages_metadata()  → fast, returns page IDs + dates only (no content download)
  - fetch_page_content()    → downloads one page's text + attachments
  - Rate limiting: waits between requests and retries automatically on HTTP 429.
"""

import os
import time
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

# Delay between page content downloads to avoid hitting Microsoft's rate limit.
# At 1 request/sec we stay well within the allowed 2 req/sec.
_REQUEST_DELAY = 1.0   # seconds


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def _build_msal_app(cache):
    return msal.PublicClientApplication(
        MICROSOFT_CLIENT_ID,
        authority="https://login.microsoftonline.com/common",
        token_cache=cache,
    )


def get_access_token():
    """
    Returns a valid Microsoft access token.
    First run: prints a device-flow code to the terminal for you to enter at
               https://microsoft.com/devicelogin
    Later runs: uses the saved token automatically — no login needed.
    """
    cache = msal.SerializableTokenCache()

    if os.path.exists(TOKEN_CACHE_FILE):
        with open(TOKEN_CACHE_FILE, "r") as f:
            cache.deserialize(f.read())

    app      = _build_msal_app(cache)
    accounts = app.get_accounts()

    if accounts:
        result = app.acquire_token_silent(MICROSOFT_SCOPES, account=accounts[0])
    else:
        result = None

    if not result:
        flow = app.initiate_device_flow(scopes=MICROSOFT_SCOPES)
        print("\n" + flow["message"])
        result = app.acquire_token_by_device_flow(flow)

    os.makedirs(os.path.dirname(TOKEN_CACHE_FILE), exist_ok=True)
    with open(TOKEN_CACHE_FILE, "w") as f:
        f.write(cache.serialize())

    if "access_token" not in result:
        raise Exception(f"Login failed: {result.get('error_description')}")

    return result["access_token"]


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# HTTP helpers with rate-limit retry
# ---------------------------------------------------------------------------

def _get(url, token, retries=5):
    """GET with automatic retry on HTTP 429 (rate limited)."""
    for attempt in range(retries):
        resp = requests.get(url, headers=_headers(token))
        if resp.status_code == 429:
            wait = int(resp.headers.get("Retry-After", 60))
            print(f"Rate limited. Waiting {wait}s before retrying… (attempt {attempt+1}/{retries})")
            time.sleep(wait)
            continue
        resp.raise_for_status()
        return resp.json()
    raise Exception(f"Failed after {retries} retries: {url}")


def _get_raw(url, token, retries=3):
    """GET raw bytes (for page content and attachments) with retry on 429."""
    for attempt in range(retries):
        resp = requests.get(url, headers=_headers(token))
        if resp.status_code == 429:
            wait = int(resp.headers.get("Retry-After", 60))
            print(f"Rate limited. Waiting {wait}s before retrying…")
            time.sleep(wait)
            continue
        if resp.status_code != 200:
            return None
        return resp.content
    return None


def _get_all_pages(url, token):
    """Handles Microsoft Graph pagination (results come in batches)."""
    items = []
    while url:
        data = _get(url, token)
        items.extend(data.get("value", []))
        url = data.get("@odata.nextLink")
    return items


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

def _html_to_text(html_bytes):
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


def _extract_attachments(html_bytes, token):
    soup  = BeautifulSoup(html_bytes, "lxml")
    texts = []
    for obj in soup.find_all("object", attrs={"data-attachment": True}):
        filename = obj.get("data-attachment", "").lower()
        src      = obj.get("data", "")
        if not src:
            continue
        content = _get_raw(src, token)
        if not content:
            continue
        if filename.endswith(".pdf"):
            texts.append(_extract_pdf_text(content))
        elif filename.endswith((".docx", ".doc")):
            texts.append(_extract_word_text(content))
    return "\n\n".join(t for t in texts if t.strip())


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_notebooks():
    """
    Returns the list of notebooks WITHOUT downloading any content.
    Fast — used to populate the notebook selector in the UI.

    Returns: [{"id": "...", "name": "..."}, ...]
    """
    token = get_access_token()
    raw   = _get_all_pages(f"{GRAPH_BASE}/me/onenote/notebooks", token)
    return [{"id": nb["id"], "name": nb["displayName"]} for nb in raw]


def fetch_target_notebook_sections(target_name="research计划"):
    """
    Finds the notebook whose displayName matches target_name and returns its sections.

    Returns:
        notebook — {"id": ..., "name": ...}
        sections — [{"id": ..., "name": ...}, ...]
    Raises ValueError if the notebook is not found.
    """
    token     = get_access_token()
    notebooks = _get_all_pages(f"{GRAPH_BASE}/me/onenote/notebooks", token)

    nb = next((n for n in notebooks if n["displayName"] == target_name), None)
    if nb is None:
        available = ", ".join(n["displayName"] for n in notebooks)
        raise ValueError(
            f'Notebook "{target_name}" not found. '
            f"Available notebooks: {available}"
        )

    raw_sections = _get_all_pages(
        f"{GRAPH_BASE}/me/onenote/notebooks/{nb['id']}/sections", token
    )
    sections = [{"id": s["id"], "name": s["displayName"]} for s in raw_sections]
    notebook = {"id": nb["id"], "name": nb["displayName"]}
    return notebook, sections


def fetch_pages_metadata(notebook_ids=None, section_ids=None, progress_callback=None):
    """
    Fetches metadata for every page (title, page_id, dates) WITHOUT
    downloading page content. This is the fast first step of delta sync.

    Returns a list of lightweight dicts:
    {
        "page_id":     unique page ID,
        "title":       page title,
        "notebook":    notebook name,
        "section":     section name,
        "created_at":  ISO datetime string,
        "modified_at": ISO datetime string,   <- key field for change detection
        "onenote_url": web link to the page,
    }
    """
    token     = get_access_token()
    notebooks = _get_all_pages(f"{GRAPH_BASE}/me/onenote/notebooks", token)
    if notebook_ids:
        notebooks = [nb for nb in notebooks if nb["id"] in notebook_ids]

    pages_meta = []

    for nb in notebooks:
        nb_name  = nb["displayName"]
        if progress_callback:
            progress_callback(f"Scanning notebook: {nb_name}…")
        time.sleep(0.3)   # small delay between notebook-level calls
        sections = _get_all_pages(
            f"{GRAPH_BASE}/me/onenote/notebooks/{nb['id']}/sections", token
        )
        for sec in sections:
            # If caller specified section IDs, skip sections not in the list
            if section_ids and sec["id"] not in section_ids:
                continue
            sec_name = sec["displayName"]
            if progress_callback:
                progress_callback(f"Scanning section: {nb_name} → {sec_name}…")
            time.sleep(0.3)   # small delay between section-level calls
            pages    = _get_all_pages(
                f"{GRAPH_BASE}/me/onenote/sections/{sec['id']}/pages", token
            )
            for page in pages:
                pages_meta.append({
                    "page_id":     page["id"],
                    "title":       page.get("title", "Untitled"),
                    "notebook":    nb_name,
                    "section":     sec_name,
                    "created_at":  page.get("createdDateTime", ""),
                    "modified_at": page.get("lastModifiedDateTime", ""),
                    "onenote_url": page.get("links", {}).get("oneNoteWebUrl", {}).get("href", ""),
                })

    return pages_meta


def fetch_page_content(page_meta, token, progress_callback=None):
    """
    Downloads the full text content for a single page.
    Includes a rate-limit delay before each request.

    Parameters:
        page_meta — dict from fetch_pages_metadata()
        token     — access token from get_access_token()

    Returns a complete note dict ready for the database, or None on failure.
    """
    if progress_callback:
        progress_callback(
            f"Downloading: {page_meta['notebook']} → {page_meta['title']}"
        )

    time.sleep(_REQUEST_DELAY)   # throttle to avoid 429

    html_bytes = _get_raw(
        f"{GRAPH_BASE}/me/onenote/pages/{page_meta['page_id']}/content", token
    )
    if html_bytes is None:
        return None

    page_text       = _html_to_text(html_bytes)
    attachment_text = _extract_attachments(html_bytes, token)
    full_text       = page_text
    if attachment_text:
        full_text += "\n\n[Attachments]\n" + attachment_text

    return {
        "page_id":     page_meta["page_id"],
        "title":       page_meta["title"],
        "notebook":    page_meta["notebook"],
        "section":     page_meta["section"],
        "text":        full_text,
        "created_at":  page_meta["created_at"],
        "modified_at": page_meta["modified_at"],
        "onenote_url": page_meta["onenote_url"],
        "source":      "onenote",
    }
