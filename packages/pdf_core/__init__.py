"""Shared PDF processing core. Knows nothing about HTTP, users or databases."""
import threading

# MuPDF is not thread-safe: every use inside one process must hold this lock.
PDF_LOCK = threading.RLock()
