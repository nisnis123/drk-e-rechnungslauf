"""Short-lived, bounded server-only storage for successfully checked previews."""

from collections import OrderedDict
import hashlib
import json
from threading import Lock
from time import monotonic


def preview_key(document, format_, letterhead):
    # Include the complete published letterhead, including its provenance. A
    # preview must never substitute files from another document or layout.
    data = json.dumps(
        {"document": document.model_dump(mode="json"), "format": format_, "letterhead": letterhead},
        sort_keys=True, separators=(",", ":"),
    ).encode()
    return hashlib.sha256(data).hexdigest()


class InvoicePreviewCache:
    def __init__(self, *, ttl_seconds=300, max_entries=8, max_bytes=24 * 1024 * 1024):
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._entries = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def _remove(self, key):
        _, data = self._entries.pop(key)
        self._bytes -= len(data)

    def _expire(self):
        now = monotonic()
        for key, (expires, _) in list(self._entries.items()):
            if expires <= now:
                self._remove(key)

    def get(self, key):
        with self._lock:
            self._expire()
            entry = self._entries.get(key)
            if entry is None:
                return None
            self._entries.move_to_end(key)
            data = entry[1]
        # Each caller gets its own result; response/provenance changes cannot
        # mutate a cached preview. No client-supplied artifacts enter this cache.
        return json.loads(data)

    def put(self, key, result):
        data = json.dumps(result, separators=(",", ":")).encode()
        with self._lock:
            self._expire()
            if key in self._entries:
                self._remove(key)
            if len(data) > self.max_bytes:
                return
            self._entries[key] = (monotonic() + self.ttl_seconds, data)
            self._bytes += len(data)
            while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
                self._remove(next(iter(self._entries)))


invoice_previews = InvoicePreviewCache()
