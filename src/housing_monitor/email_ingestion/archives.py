from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

from housing_monitor.email_ingestion.parsers.common import detect_source_site
from housing_monitor.email_ingestion.storage import _atomic_write

DEFAULT_PROCESSED_PATH = 'data/artifacts/processed_messages.json'


def message_key(msg: EmailMessage) -> str:
    message_id = msg.get('Message-ID')
    if message_id:
        return message_id.strip()
    payload = msg.as_bytes() if hasattr(msg, 'as_bytes') else str(msg).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def save_email_message(msg: EmailMessage, target_dir: str, filename: str) -> str:
    """Write a raw email to disk; used only by the manual sample export."""
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, filename)
    with open(target_path, 'wb') as handle:
        handle.write(msg.as_bytes())
    return target_path


def load_processed_messages(path: str = DEFAULT_PROCESSED_PATH) -> dict[str, dict[str, Any]]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
        error = 'not a JSON object'
    except (OSError, ValueError) as exc:
        error = exc
    print(f'WARNING: could not read {path} ({error}); all fetched emails will be processed again.')
    return {}


def save_processed_messages(index: dict[str, dict[str, Any]], path: str = DEFAULT_PROCESSED_PATH) -> None:
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    _atomic_write(path, json.dumps(index, indent=2, sort_keys=True))


def mark_message_processed(msg: EmailMessage, processed: dict[str, dict[str, Any]]) -> None:
    """Record a message in the in-memory index; the caller saves the index."""
    key = message_key(msg)
    processed[key] = {
        'message_id': key,
        'source_site': detect_source_site(msg),
        'subject': msg.get('Subject'),
        'from': msg.get('From'),
        'date': msg.get('Date'),
        'processed_at': datetime.now(timezone.utc).isoformat(),
    }
