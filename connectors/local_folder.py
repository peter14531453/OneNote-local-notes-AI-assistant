"""
Local folder connector — reads Word, PDF, and text files from a folder on your computer.

Plain-language explanation:
  Scans a folder you choose, reads every supported file,
  and returns the same note format as the OneNote connector
  so the rest of the app treats them identically.
"""

import os
import datetime
import fitz       # PyMuPDF — reads PDFs
import docx       # python-docx — reads Word files


SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".md"}


def _extract_pdf(path):
    try:
        doc = fitz.open(path)
        return "\n".join(page.get_text() for page in doc)
    except Exception:
        return ""


def _extract_word(path):
    try:
        doc = docx.Document(path)
        return "\n".join(p.text for p in doc.paragraphs)
    except Exception:
        return ""


def _extract_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception:
        return ""


def fetch_all_notes(folder_path, progress_callback=None):
    """
    Reads all supported files from folder_path (and subfolders).

    Returns a list of dicts in the same format as the OneNote connector:
    {
        "title":       filename,
        "notebook":    top-level subfolder name (or "Local Files"),
        "section":     parent folder name,
        "text":        file text content,
        "created_at":  file creation time,
        "modified_at": file last-modified time,
        "onenote_url": local file path (so you can open it),
        "source":      "local_folder",
    }
    """
    notes = []

    for root, dirs, files in os.walk(folder_path):
        # Skip hidden folders
        dirs[:] = [d for d in dirs if not d.startswith(".")]

        for filename in files:
            ext = os.path.splitext(filename)[1].lower()
            if ext not in SUPPORTED_EXTENSIONS:
                continue

            filepath = os.path.join(root, filename)
            rel_path = os.path.relpath(filepath, folder_path)
            parts    = rel_path.split(os.sep)

            notebook = parts[0] if len(parts) > 1 else "Local Files"
            section  = parts[-2] if len(parts) > 2 else notebook

            stat = os.stat(filepath)
            created_at  = datetime.datetime.fromtimestamp(stat.st_ctime).isoformat()
            modified_at = datetime.datetime.fromtimestamp(stat.st_mtime).isoformat()

            if progress_callback:
                progress_callback(f"Reading: {rel_path}")

            if ext == ".pdf":
                text = _extract_pdf(filepath)
            elif ext in {".docx", ".doc"}:
                text = _extract_word(filepath)
            else:
                text = _extract_text(filepath)

            if not text.strip():
                continue

            notes.append({
                "title":       os.path.splitext(filename)[0],
                "notebook":    notebook,
                "section":     section,
                "text":        text,
                "created_at":  created_at,
                "modified_at": modified_at,
                "onenote_url": filepath,
                "source":      "local_folder",
            })

    return notes
