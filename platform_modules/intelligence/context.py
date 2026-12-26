"""Bounded, ephemeral chat context. Only validated plans survive a request."""

import secrets
import threading
import time
from collections import OrderedDict
from fastapi import HTTPException


class Contexts:
    def __init__(self):
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def put(self, scope, value, ttl=1200):
        with self.lock:
            now = time.monotonic()
            for key in [k for k, v in self.items.items() if v[0] <= now]:
                del self.items[key]
            while len(self.items) >= 512:
                self.items.popitem(last=False)
            key = secrets.token_urlsafe(32)
            self.items[key] = (now + ttl, scope, value)
            return key

    def get(self, key, scope, consume=False):
        with self.lock:
            item = self.items.get(key)
            if not item or item[0] <= time.monotonic() or item[1] != scope:
                raise HTTPException(409, "Context expired or access changed. Start a new chat.")
            if consume:
                del self.items[key]
            return item[2]
