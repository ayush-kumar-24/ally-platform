from __future__ import annotations

from pathlib import Path

import pytest

from app.lifecycle import object_deletions as odq
from app.lifecycle.models import KIND_S3_OBJECT, KIND_S3_PREFIX
from app.services.object_storage import ObjectStorageError, S3ObjectStorage


class FakePaginator:
    def __init__(self, pages=None, *, error: Exception | None = None):
        self.pages = list(pages or [])
        self.error = error
        self.calls: list[dict] = []

    def paginate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return iter(self.pages)


class FakeS3Client:
    def __init__(self, *, visible_pages=None, version_pages=None,
                 version_error: Exception | None = None):
        self.visible = FakePaginator(visible_pages)
        self.versions = FakePaginator(version_pages, error=version_error)
        self.delete_calls: list[dict] = []

    def get_paginator(self, name: str):
        if name == "list_objects_v2":
            return self.visible
        if name == "list_object_versions":
            return self.versions
        raise AssertionError(f"unexpected paginator {name}")

    def delete_object(self, **kwargs):
        self.delete_calls.append(dict(kwargs))
        return {}


def test_delete_all_versions_removes_exact_key_only_across_pages():
    key = "reports/10/clarity-report.pdf"
    client = FakeS3Client(version_pages=[
        {
            "Versions": [
                {"Key": key, "VersionId": "v3"},
                {"Key": key + ".backup", "VersionId": "other"},
            ],
            "DeleteMarkers": [{"Key": key, "VersionId": "d1"}],
        },
        {
            "Versions": [{"Key": key, "VersionId": "v2"}],
            "DeleteMarkers": [],
        },
    ])
    storage = S3ObjectStorage(bucket="bucket", client=client)

    storage.delete_all_versions(key)

    assert client.delete_calls == [
        {"Bucket": "bucket", "Key": key},
        {"Bucket": "bucket", "Key": key, "VersionId": "v3"},
        {"Bucket": "bucket", "Key": key, "VersionId": "d1"},
        {"Bucket": "bucket", "Key": key, "VersionId": "v2"},
    ]
    assert client.versions.calls == [{"Bucket": "bucket", "Prefix": key}]


def test_delete_prefix_all_versions_removes_visible_versions_and_markers():
    prefix = "attachments/123/"
    client = FakeS3Client(
        visible_pages=[
            {"Contents": [{"Key": prefix + "a.pdf"}]},
            {"Contents": [{"Key": prefix + "b.png"}]},
        ],
        version_pages=[
            {
                "Versions": [
                    {"Key": prefix + "a.pdf", "VersionId": "a1"},
                    {"Key": prefix + "a.pdf", "VersionId": "a0"},
                ],
                "DeleteMarkers": [
                    {"Key": prefix + "a.pdf", "VersionId": "ad"},
                ],
            },
            {
                "Versions": [
                    {"Key": prefix + "b.png", "VersionId": "b1"},
                ],
                "DeleteMarkers": [],
            },
        ],
    )
    storage = S3ObjectStorage(bucket="bucket", client=client)

    storage.delete_prefix_all_versions(prefix)

    assert client.delete_calls == [
        {"Bucket": "bucket", "Key": prefix + "a.pdf"},
        {"Bucket": "bucket", "Key": prefix + "b.png"},
        {"Bucket": "bucket", "Key": prefix + "a.pdf", "VersionId": "a1"},
        {"Bucket": "bucket", "Key": prefix + "a.pdf", "VersionId": "a0"},
        {"Bucket": "bucket", "Key": prefix + "a.pdf", "VersionId": "ad"},
        {"Bucket": "bucket", "Key": prefix + "b.png", "VersionId": "b1"},
    ]
    assert client.visible.calls == [{"Bucket": "bucket", "Prefix": prefix}]
    assert client.versions.calls == [{"Bucket": "bucket", "Prefix": prefix}]


def test_prefix_version_listing_cannot_escape_founder_scope():
    prefix = "attachments/123/"
    client = FakeS3Client(
        visible_pages=[],
        version_pages=[
            {
                "Versions": [
                    {"Key": "attachments/124/other-founder.pdf", "VersionId": "v1"},
                ],
                "DeleteMarkers": [],
            }
        ],
    )
    storage = S3ObjectStorage(bucket="bucket", client=client)

    with pytest.raises(ObjectStorageError, match="outside requested prefix"):
        storage.delete_prefix_all_versions(prefix)

    assert client.delete_calls == []


def test_version_listing_failure_is_fail_closed():
    key = "reports/10/clarity-report.pdf"
    client = FakeS3Client(version_error=RuntimeError("simulated"))
    storage = S3ObjectStorage(bucket="bucket", client=client)

    with pytest.raises(ObjectStorageError, match="version listing failed"):
        storage.delete_all_versions(key)

    # The current object is hidden first, but the caller receives an error so
    # pending_object_deletions remains queued and the permanent purge retries.
    assert client.delete_calls == [{"Bucket": "bucket", "Key": key}]


class PermanentStorage:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def delete_all_versions(self, key: str):
        self.calls.append(("object", key))

    def delete_prefix_all_versions(self, prefix: str):
        self.calls.append(("prefix", prefix))

    def delete(self, _key: str):
        raise AssertionError("ordinary delete must not be used")

    def list_keys(self, _prefix: str):
        raise AssertionError("ordinary prefix listing must not be used")


def test_queue_prefers_permanent_s3_delete_methods():
    storage = PermanentStorage()

    odq._delete_one(
        KIND_S3_OBJECT,
        "attachments/123/file.pdf",
        storage,
        Path("/tmp"),
    )
    odq._delete_one(
        KIND_S3_PREFIX,
        "attachments/123/",
        storage,
        Path("/tmp"),
    )

    assert storage.calls == [
        ("object", "attachments/123/file.pdf"),
        ("prefix", "attachments/123/"),
    ]


class LegacyStorage:
    def __init__(self):
        self.deleted: list[str] = []

    def delete(self, key: str):
        self.deleted.append(key)

    def list_keys(self, prefix: str):
        return [prefix + "a", prefix + "b"]


def test_queue_keeps_legacy_storage_fallback_for_tests_and_local_stores():
    storage = LegacyStorage()

    odq._delete_one(
        KIND_S3_OBJECT,
        "attachments/123/file.pdf",
        storage,
        Path("/tmp"),
    )
    odq._delete_one(
        KIND_S3_PREFIX,
        "attachments/123/",
        storage,
        Path("/tmp"),
    )

    assert storage.deleted == [
        "attachments/123/file.pdf",
        "attachments/123/a",
        "attachments/123/b",
    ]
