"""Test bootstrap: provide safe configuration before any app module is imported."""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("SECRET_KEY", "test-secret-key-0123456789abcdef0123456789abcdef")
os.environ.setdefault("POSTGRES_PASSWORD", "test-password")
os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault("SEED_DEMO_DATA", "false")

# Importing app.main creates STATIC_DIR, which defaults to the production path
# /app/static. Tests must never touch (or fail on) that location.
os.environ.setdefault(
    "STATIC_DIR", os.path.join(tempfile.gettempdir(), "itasset-test-static")
)
