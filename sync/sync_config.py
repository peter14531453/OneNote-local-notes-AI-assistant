"""
Sync configuration — saves the user's notebook selections and local folder list.
Stored in secrets/sync_config.json (gitignored).
"""

import json
import os

import os as _os
_BASE       = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
CONFIG_FILE = _os.path.join(_BASE, "secrets", "sync_config.json")

_DEFAULTS = {
    "selected_notebook_ids": [],
    "notebook_names":        {},
    "local_folders":         [],
    # research计划 sections
    "target_notebook_id":   None,   # ID of the "research计划" notebook
    "target_notebook_name": None,
    "section_names":        {},     # {section_id: section_name}
    "selected_section_ids": [],     # which sections to include in sync
}


def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:
            data = json.load(f)
        for k, v in _DEFAULTS.items():
            data.setdefault(k, v)
        return data
    return {k: (v.copy() if isinstance(v, (dict, list)) else v)
            for k, v in _DEFAULTS.items()}


def save_config(config):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)
