"""Data lifecycle (Day 4): retention purges, raw-chat hard delete, the stored-
object deletion queue and erased-identity tombstones.

Design: docs/security/RETENTION_AND_ERASURE_POLICY.md and DATA_LIFECYCLE.md.
Account erasure itself lives in app/privacy/deletion_executor.py.
"""
