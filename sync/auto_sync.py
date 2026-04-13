"""
Auto-sync background scheduler.

Runs in a daemon thread so it doesn't block the Streamlit UI.
Call start_scheduler() once when the app starts — it reads the saved
schedule config and sets up jobs automatically.

Call restart_scheduler() after the user changes their schedule settings.
"""

import threading
import logging
import time as _time
from datetime import datetime

import schedule

from sync.sync_config import load_config
from sync.run_sync import run_sync

logger = logging.getLogger(__name__)

_thread: threading.Thread | None = None
_stop_event = threading.Event()

# Written to by the scheduler thread, read by the UI to show last-run info
last_auto_sync: dict = {"time": None, "status": None, "message": ""}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday",
               "saturday", "sunday"]


def _do_sync():
    """Called by the schedule library when a job fires."""
    global last_auto_sync
    config = load_config()
    notebook_ids = config.get("auto_sync_notebook_ids", [])

    if not notebook_ids:
        logger.info("Auto-sync: no notebooks configured, skipping.")
        return

    # For monthly: only run on the configured day of month
    if config["schedule"]["frequency"] == "monthly":
        target_day = config["schedule"].get("day_of_month", 1)
        if datetime.now().day != target_day:
            return

    logger.info("Auto-sync starting for %d notebook(s)…", len(notebook_ids))
    last_auto_sync["time"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    last_auto_sync["status"] = "running"

    try:
        result = run_sync(
            sources=["onenote"],
            notebook_ids=notebook_ids,
        )
        last_auto_sync["status"]  = "ok"
        last_auto_sync["message"] = result
        logger.info("Auto-sync finished: %s", result)
    except Exception as exc:
        last_auto_sync["status"]  = "error"
        last_auto_sync["message"] = str(exc)
        logger.error("Auto-sync failed: %s", exc)


def _build_schedule(config):
    """Registers jobs with the schedule library based on current config."""
    schedule.clear()
    freq  = config["schedule"]["frequency"]
    times = config["schedule"].get("times", ["09:00"])
    days  = config["schedule"].get("days_of_week", list(range(7)))

    for t in times:
        if freq == "daily":
            schedule.every().day.at(t).do(_do_sync)

        elif freq == "weekly":
            for d in days:
                getattr(schedule.every(), _DAY_NAMES[d]).at(t).do(_do_sync)

        elif freq == "monthly":
            # schedule library has no native monthly support —
            # we fire daily and _do_sync() checks the day-of-month itself.
            schedule.every().day.at(t).do(_do_sync)


def _loop(stop_event: threading.Event):
    while not stop_event.is_set():
        schedule.run_pending()
        _time.sleep(30)   # check every 30 s — fine-grained enough for minute-level jobs


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def start_scheduler():
    """Start the background scheduler thread (idempotent — safe to call multiple times)."""
    global _thread, _stop_event

    if _thread and _thread.is_alive():
        return   # already running

    config = load_config()
    _build_schedule(config)

    _stop_event.clear()
    _thread = threading.Thread(target=_loop, args=(_stop_event,), daemon=True)
    _thread.start()
    logger.info("Auto-sync scheduler started.")


def restart_scheduler():
    """Stop and restart the scheduler (call after saving new schedule settings)."""
    global _stop_event
    _stop_event.set()
    _time.sleep(0.1)
    start_scheduler()
