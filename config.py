# ---------------------------------------------------------------
# Microsoft OneNote (Azure App Registration)
# ---------------------------------------------------------------
MICROSOFT_CLIENT_ID = "d88c9c34-386c-496d-96f1-ed4a0415df10"
MICROSOFT_TENANT_ID = "8e9088f0-a4cb-418d-83e2-0ed4ac404f15"
MICROSOFT_SCOPES = [
    "Notes.Read.All",
    "Files.Read.All",
    "User.Read",
    "offline_access",
]

# ---------------------------------------------------------------
# Google Vertex AI
# ---------------------------------------------------------------
GOOGLE_PROJECT_ID  = "openclaw-bot-492718"
GOOGLE_LOCATION    = "us-central1"
GOOGLE_MODEL = "gemini-2.5-flash-preview-04-17"   # default model

# All models available in the UI switcher — add new ones here as Google releases them.
AVAILABLE_MODELS = {
    "Gemini 2.5 Flash (default)": "gemini-2.5-flash-preview-04-17",
    "Gemini 2.5 Pro":             "gemini-2.5-pro-preview-03-25",
    "Gemini 3 Flash":             "gemini-3-flash-preview",
    "Gemini 3.1 Pro":             "gemini-3.1-pro-preview",
}

# Fallback chain — if the selected model fails, the system tries each model
# in this order until one succeeds. Always ends with the most reliable model.
MODEL_FALLBACK_CHAIN = [
    "gemini-3.1-pro-preview",
    "gemini-3-flash-preview",
    "gemini-2.5-pro-preview-03-25",
    "gemini-2.5-flash-preview-04-17",
    "gemini-1.5-flash-001",
]

# Path to your service account JSON key file
# Place the file you downloaded from Google Cloud here:
SERVICE_ACCOUNT_FILE = "secrets/service_account.json"

# ---------------------------------------------------------------
# Local storage paths
# ---------------------------------------------------------------
CHROMA_DB_PATH  = "database/chroma_db"
TOKEN_CACHE_FILE = "secrets/token_cache.json"

# ---------------------------------------------------------------
# Text chunking settings
# A "chunk" is one piece of a note sent to the AI at a time.
# Larger chunks = more context but higher cost per question.
# ---------------------------------------------------------------
CHUNK_SIZE    = 1000   # characters per chunk
CHUNK_OVERLAP = 150    # characters shared between adjacent chunks
