# ---------------------------------------------------------------
# Microsoft OneNote (Azure App Registration)
# ---------------------------------------------------------------
MICROSOFT_CLIENT_ID = "d88c9c34-386c-496d-96f1-ed4a0415df10"
MICROSOFT_TENANT_ID = "8e9088f0-a4cb-418d-83e2-0ed4ac404f15"
MICROSOFT_SCOPES = [
    "Notes.Read.All",
    "Files.Read.All",
    "User.Read",
]

# ---------------------------------------------------------------
# Google Vertex AI
# ---------------------------------------------------------------
GOOGLE_PROJECT_ID = "openclaw-bot-492718"
GOOGLE_LOCATION   = "us-central1"
DEFAULT_MODEL     = "gemini-3.1-pro-preview"

# All models available in the UI switcher.
# Use stable Vertex AI model IDs (no date-suffix preview IDs).
AVAILABLE_MODELS = {
    "Gemini 3.1 Pro Preview (default)": "gemini-3.1-pro-preview",
    "Gemini 3 Flash Preview":           "gemini-3-flash-preview",
    "Gemini 2.5 Pro":                   "gemini-2.5-pro",
    "Gemini 2.5 Flash":                 "gemini-2.5-flash",
}

# Fallback chain — tries each in order until one succeeds.
MODEL_FALLBACK_CHAIN = [
    "gemini-3.1-pro-preview",
    "gemini-3-flash-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
]

import os as _os
_BASE = _os.path.dirname(_os.path.abspath(__file__))   # project root, always correct

# Service account JSON downloaded from Google Cloud IAM.
SERVICE_ACCOUNT_FILE = _os.path.join(_BASE, "secrets", "service_account.json")

# ---------------------------------------------------------------
# Local storage paths — absolute so the app finds them regardless of
# which folder you launch it from.
# ---------------------------------------------------------------
CHROMA_DB_PATH   = _os.path.join(_BASE, "database", "chroma_db")
TOKEN_CACHE_FILE = _os.path.join(_BASE, "secrets", "token_cache.json")

# ---------------------------------------------------------------
# Text chunking settings
# A "chunk" is one piece of a note sent to the AI at a time.
# Larger chunks = more context but higher cost per question.
# ---------------------------------------------------------------
CHUNK_SIZE    = 1000   # characters per chunk
CHUNK_OVERLAP = 150    # characters shared between adjacent chunks
