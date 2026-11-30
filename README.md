# OneNote AI Assistant

Chat with your own research notes. This app syncs your Microsoft OneNote notebook (plus any local Word, PDF, text or Markdown files) into a local vector database, then answers your questions with Google Gemini, citing the exact notes it used.

It was built for a battery researcher's lab notebook, but works for any collection of personal notes, in English, Chinese, or a mix of both.

## Features

- **Ask your notes anything.** A chat interface where every answer is grounded only in your notes and cites its sources as `[1]`, `[2]`, … with links back to the original OneNote page.
- **OneNote + local files.** Pulls pages from OneNote through Microsoft Graph, including text inside attached PDFs and Word files, and can also index local folders of `.pdf`, `.docx`, `.txt` and `.md` files.
- **Fast incremental sync.** Only new or changed pages are downloaded; deleted pages are removed. Sync runs in a background thread, so you can keep chatting while it works. Requests are rate-limited and retried automatically on HTTP 429.
- **Hybrid retrieval.** Multilingual embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) plus a keyword pass for exact codes such as `SOP-1-4`, Chinese terms and abbreviations. Questions that mention dates or sections ("notes from April 2026") are filtered by metadata, and results are diversified across pages.
- **Model switcher with fallback.** Choose a Gemini model from the sidebar. If it fails or is unavailable, the app falls back through the chain automatically and tells you which model answered.
- **Database browser.** A dedicated page to connect OneNote, pick sections, add local folders, run a sync, rebuild the index, and browse everything that has been indexed by section, year and month.
- **Local first.** Your notes, embeddings, tokens and sync state stay on your machine. Only the retrieved snippets for each question are sent to the model.

## How it works

```
OneNote (Microsoft Graph) ─┐
                           ├─► delta sync ─► chunking + metadata headers ─► ChromaDB (local)
Local folders ─────────────┘                                                   │
                                                                               ▼
                         Your question ─► hybrid search (vector + keyword + date/section filters)
                                                                               │
                                                                               ▼
                                                    Gemini on Vertex AI ─► answer with citations
```

## Project structure

```
app.py                  Main chat page (Streamlit)
pages/1_Database.py     Connect, sync, rebuild and browse the database
config.py               Microsoft / Google settings, model list, chunk size, paths
connectors/
  onenote.py            Microsoft Graph login (device flow), pages, attachments
  local_folder.py       Reads PDF, Word, text and Markdown files from a folder
database/store.py       ChromaDB storage, chunking and hybrid search
sync/
  run_sync.py           Delta sync engine
  delta.py              Tracks what was synced last time
  background.py         Runs sync in a background thread
  sync_config.py        Saves your section and folder selections
ai/chat.py              Builds the prompt and calls Gemini with model fallback
Start App.bat           One-click launcher for Windows
```

## Getting started

### Requirements

- Python 3.10 or newer
- A Microsoft account with OneNote (personal or work/school)
- A Google Cloud project with Vertex AI enabled

### 1. Install

```bash
git clone https://github.com/peter14531453/OneNote-local-notes-AI-assistant.git
cd OneNote-local-notes-AI-assistant
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

The first launch downloads the embedding model (about 450 MB).

### 2. Connect Microsoft OneNote

1. In the [Azure portal](https://portal.azure.com), create an **App registration**.
2. Under **Authentication**, enable **Allow public client flows** (needed for device-code login).
3. Under **API permissions**, add the delegated Microsoft Graph permissions `Notes.Read.All`, `Files.Read.All` and `User.Read`.
4. Put your app's IDs in `config.py`:

```python
MICROSOFT_CLIENT_ID = "<your-application-client-id>"
MICROSOFT_TENANT_ID = "<your-tenant-id>"
```

The first time you sync, the terminal prints a code to enter at <https://microsoft.com/devicelogin>. After that the token is cached in `secrets/token_cache.json` and you will not need to log in again.

### 3. Connect Google Gemini (Vertex AI)

1. In Google Cloud, enable the **Vertex AI API** for your project.
2. Create a **service account** with the *Vertex AI User* role and download its JSON key.
3. Save the key as `secrets/service_account.json`.
4. Set your project in `config.py`:

```python
GOOGLE_PROJECT_ID = "<your-gcp-project-id>"
GOOGLE_LOCATION   = "us-central1"
```

The `secrets/` folder is in `.gitignore`, so keys and tokens are never committed.

### 4. Choose your notebook

The app reads one target notebook, set by `TARGET_NOTEBOOK` in `pages/1_Database.py` (default `research计划`). Change it to the name of your own OneNote notebook.

### 5. Run

```bash
streamlit run app.py
```

On Windows you can just double-click **`Start App.bat`**. Keep the console window open while you use the app.

Then open the **Database** page in the sidebar:

1. Click **Connect / Refresh section list** and pick the sections to include.
2. Optionally add local folders or files.
3. Click **Sync Now**. The first sync downloads everything; later syncs only fetch changes.

Go back to the main page and start asking questions.

## Configuration

All settings live in `config.py`:

| Setting | What it does |
| --- | --- |
| `AVAILABLE_MODELS` | Models shown in the sidebar switcher |
| `DEFAULT_MODEL` | Model selected on launch |
| `MODEL_FALLBACK_CHAIN` | Order in which models are tried if one fails |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | How notes are split before embedding (characters) |
| `CHROMA_DB_PATH` | Where the local vector database is stored |

If you change the chunk settings or the embedding model, use **Rebuild Search Index** on the Database page to re-index everything.

## Privacy

- Notes, embeddings, sync state and login tokens are stored locally under `database/` and `secrets/`.
- For each question, only the top matching note snippets and your recent chat turns are sent to Gemini.
- Microsoft access is read-only.

## Tech stack

[Streamlit](https://streamlit.io) · [ChromaDB](https://www.trychroma.com) · [sentence-transformers](https://www.sbert.net) · [MSAL](https://github.com/AzureAD/microsoft-authentication-library-for-python) + Microsoft Graph · [Google Gen AI SDK](https://github.com/googleapis/python-genai) (Vertex AI) · PyMuPDF · python-docx · BeautifulSoup
