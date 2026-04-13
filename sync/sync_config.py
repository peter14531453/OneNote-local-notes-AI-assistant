"""
Sync configuration — saves and loads the user's notebook selection and auto-sync schedule.

Stored as a JSON file in secrets/sync_config.json (gitignored).
"""

import json
import os

CONFIG_FILE = "secrets/sync_config.json"

_DEFAULTS = {
    # List of OneNote notebook IDs the user has chosen to sync
    "selected_notebook_ids": [],

    # Subset of selected_notebook_ids that should auto-sync on schedule
    "auto_sync_notebook_ids": [],

    # Human-readable names keyed by notebook ID (for display without re-fetching)
    "notebook_names": {},

    # Auto-sync schedule
    "schedule": {
        "frequency": "daily",          # "daily" | "weekly" | "monthly"
        "times": ["09:00"],            # list of "HH:MM" strings
        "days_of_week": [0,1,2,3,4,5,6],  # 0=Mon … 6=Sun (used when frequency=weekly)
        "day_of_month": 1,             # 1–28 (used when frequency=monthly)
    },
}


def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:
            data = json.load(f)
        # Fill in any missing keys from defaults (handles old config files)
        for k, v in _DEFAULTS.items():
            data.setdefault(k, v)
        data["schedule"] = {**_DEFAULTS["schedule"], **data.get("schedule", {})}
        return data
    return dict(_DEFAULTS)


def save_config(config):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)
