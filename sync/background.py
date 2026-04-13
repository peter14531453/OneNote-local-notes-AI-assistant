"""
Background sync — runs the delta sync in a daemon thread so it continues
even when the user navigates to a different page.

All state lives in a module-level dict (_state), which is shared across
all Streamlit page reruns within the same server process.
"""

import threading

_lock  = threading.Lock()
_state = {
    "running": False,
    "log":     [],
    "result":  None,
    "error":   None,
}


def get_status():
    """Returns a snapshot of the current sync state (safe to call from any thread)."""
    with _lock:
        return {
            "running": _state["running"],
            "log":     list(_state["log"]),
            "result":  _state["result"],
            "error":   _state["error"],
        }


def start_sync(sources, notebook_ids=None, section_ids=None, local_folder_paths=None):
    """
    Starts a background sync thread.

    Returns True if the sync was started, False if one is already running.
    """
    with _lock:
        if _state["running"]:
            return False
        _state["running"] = True
        _state["log"]     = []
        _state["result"]  = None
        _state["error"]   = None

    def _run():
        def _log(msg):
            with _lock:
                _state["log"].append(msg)

        try:
            # Import here to avoid circular imports at module load time
            from sync.run_sync import run_sync
            result = run_sync(
                sources=sources,
                notebook_ids=notebook_ids,
                section_ids=section_ids,
                local_folder_paths=local_folder_paths,
                progress_callback=_log,
            )
            with _lock:
                _state["result"] = result
        except Exception as e:
            with _lock:
                _state["error"] = str(e)
        finally:
            with _lock:
                _state["running"] = False

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return True


def clear_result():
    """Clears the last result so the UI can detect fresh completions."""
    with _lock:
        _state["result"] = None
        _state["error"]  = None
        _state["log"]    = []
