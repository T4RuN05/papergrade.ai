import json
from types import SimpleNamespace

import pytest

from backend.app.config import settings
from backend.app.schemas import StudentGradingExtractionResult
from backend.app.services.vertex_batch import (
    VertexBatchGateway,
    VertexBatchSubmission,
    build_vertex_batch_jsonl,
    build_vertex_batch_record,
    parse_vertex_batch_output_record,
)


def test_batch_record_preserves_pdf_first_order_and_request_key(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_COMPACT_GRADING_OUTPUT", False)
    row = build_vertex_batch_record(
        "submission-42",
        "gs://test-bucket/input/submission-42.pdf",
        {"questions": []},
    )

    assert row["key"] == "submission-42"
    parts = row["request"]["contents"][0]["parts"]
    assert parts[0]["fileData"]["fileUri"] == "gs://test-bucket/input/submission-42.pdf"
    assert parts[0]["fileData"]["mimeType"] == "application/pdf"
    assert "approved rubric" in parts[1]["text"]
    assert row["request"]["generationConfig"]["responseMimeType"] == "application/json"
    assert "systemInstruction" in row["request"]


def test_batch_jsonl_requires_pdf_uri_and_rejects_duplicate_submissions(tmp_path):
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF")
    submission = VertexBatchSubmission("sub-1", pdf, {"questions": []})

    with pytest.raises(ValueError, match="No staged GCS PDF URI"):
        build_vertex_batch_jsonl([submission], {})

    with pytest.raises(ValueError, match="Duplicate submission ID"):
        build_vertex_batch_jsonl(
            [submission, submission],
            {"sub-1": "gs://test-bucket/sub-1.pdf"},
        )


def test_batch_jsonl_is_one_keyed_record_per_submission(tmp_path):
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF")
    submissions = [
        VertexBatchSubmission("sub-1", pdf, {"questions": []}),
        VertexBatchSubmission("sub-2", pdf, {"questions": []}),
    ]

    jsonl, request_keys = build_vertex_batch_jsonl(
        submissions,
        {
            "sub-1": "gs://test-bucket/sub-1.pdf",
            "sub-2": "gs://test-bucket/sub-2.pdf",
        },
        compact_output=False,
    )

    records = [json.loads(line) for line in jsonl.splitlines()]
    assert [record["key"] for record in records] == ["sub-1", "sub-2"]
    assert request_keys == {"sub-1": "sub-1", "sub-2": "sub-2"}


def test_gateway_stages_pdfs_manifest_and_submits_batch(tmp_path, monkeypatch):
    class FakeBlob:
        def __init__(self, name):
            self.name = name

        def upload_from_filename(self, filename, content_type):
            uploaded.append((self.name, "file", filename, content_type))

        def upload_from_string(self, contents, content_type):
            uploaded.append((self.name, "string", contents, content_type))

    class FakeBucket:
        def blob(self, name):
            return FakeBlob(name)

    class FakeStorage:
        def bucket(self, name):
            assert name == "test-bucket"
            return FakeBucket()

    class FakeBatches:
        def create(self, **kwargs):
            submitted.append(kwargs)
            return SimpleNamespace(name="projects/test/locations/global/batchPredictionJobs/123")

    class FakeGenAI:
        batches = FakeBatches()

    uploaded = []
    submitted = []
    monkeypatch.setattr(settings, "VERTEX_BATCH_BUCKET", "test-bucket")
    monkeypatch.setattr(settings, "VERTEX_BATCH_INPUT_PREFIX", "input")
    monkeypatch.setattr(settings, "VERTEX_BATCH_OUTPUT_PREFIX", "output")
    monkeypatch.setattr(settings, "VERTEX_BATCH_MODEL", "gemini-test")
    pdf = tmp_path / "answer.pdf"
    pdf.write_bytes(b"%PDF")

    gateway = VertexBatchGateway(
        genai_client=FakeGenAI(),
        storage_client=FakeStorage(),
    )
    result = gateway.submit(
        [VertexBatchSubmission("sub-1", pdf, {"questions": []})],
        {"questions": []},
        run_id="run-1",
        compact_output=False,
    )

    assert result.job_name.endswith("/123")
    assert result.input_uri == "gs://test-bucket/input/run-1/requests.jsonl"
    assert result.output_uri == "gs://test-bucket/output/run-1/"
    assert result.request_keys == {"sub-1": "sub-1"}
    assert [item[1] for item in uploaded] == ["file", "string"]
    manifest = json.loads(uploaded[1][2])
    assert manifest["key"] == "sub-1"
    assert manifest["request"]["contents"][0]["parts"][0]["fileData"]["fileUri"] == (
        "gs://test-bucket/input/run-1/pdfs/sub-1.pdf"
    )
    assert submitted[0]["model"] == "gemini-test"
    assert submitted[0]["src"] == result.input_uri

    gateway.submit(
        [VertexBatchSubmission("sub-1", pdf, {"questions": []})],
        {"questions": []},
        run_id="run-2",
        compact_output=False,
        model_name="gemini-3-flash-preview",
    )
    assert submitted[1]["model"] == "gemini-3-flash-preview"


def test_gateway_uses_separate_vertex_and_bucket_service_accounts(monkeypatch):
    import backend.app.services.vertex_batch as vertex_batch_module
    from google.cloud import storage
    from google.oauth2 import service_account

    vertex_credentials = object()
    storage_credentials = object()
    captured = {}

    class FakeGenAI:
        def __init__(self, **kwargs):
            captured["genai"] = kwargs

    class FakeStorage:
        def __init__(self, **kwargs):
            captured["storage"] = kwargs

    monkeypatch.setattr(settings, "VERTEX_BATCH_BUCKET", "test-bucket")
    monkeypatch.setattr(settings, "GCP_PROJECT_ID", "test-project")
    monkeypatch.setattr(settings, "GCP_SERVICE_ACCOUNT_JSON", '{"identity":"vertex"}')
    monkeypatch.setattr(
        settings,
        "VERTEX_BATCH_STORAGE_SERVICE_ACCOUNT_JSON",
        '{"identity":"bucket"}',
    )
    monkeypatch.setattr(
        service_account.Credentials,
        "from_service_account_info",
        staticmethod(
            lambda info, scopes: (
                vertex_credentials if info["identity"] == "vertex" else storage_credentials
            )
        ),
    )
    monkeypatch.setattr(vertex_batch_module.genai, "Client", FakeGenAI)
    monkeypatch.setattr(storage, "Client", FakeStorage)

    VertexBatchGateway()

    assert captured["genai"]["credentials"] is vertex_credentials
    assert captured["storage"]["credentials"] is storage_credentials
    assert captured["genai"]["credentials"] is not captured["storage"]["credentials"]


def test_gateway_cleanup_is_limited_to_persisted_run_prefixes():
    class FakeBlob:
        def __init__(self):
            self.deleted = False

        def delete(self):
            self.deleted = True

    class FakeStorage:
        def __init__(self):
            self.prefixes = []
            self.blobs = [FakeBlob(), FakeBlob()]

        def list_blobs(self, bucket, prefix):
            self.prefixes.append((bucket, prefix))
            return [self.blobs[len(self.prefixes) - 1]]

    gateway = object.__new__(VertexBatchGateway)
    gateway.bucket_name = "test-bucket"
    gateway.storage_client = FakeStorage()

    gateway.cleanup_run(
        input_uri="gs://test-bucket/input/run-7/requests.jsonl",
        output_uri="gs://test-bucket/output/run-7/",
    )

    assert gateway.storage_client.prefixes == [
        ("test-bucket", "input/run-7/"),
        ("test-bucket", "output/run-7/"),
    ]
    assert all(blob.deleted for blob in gateway.storage_client.blobs)
    with pytest.raises(ValueError, match="configured batch bucket"):
        gateway.cleanup_run(output_uri="gs://other-bucket/output/run-7/")


def test_batch_feature_flag_does_not_redirect_realtime_worker(monkeypatch):
    from backend.app.worker.queue_worker import PersistentQueueWorker

    calls = []
    monkeypatch.setattr(settings, "VERTEX_BATCH_ENABLED", True)
    worker = PersistentQueueWorker()
    monkeypatch.setattr(worker, "_start_locked", lambda: calls.append("realtime"))

    worker.wake_up()

    assert calls == ["realtime"]


def test_batch_output_maps_by_key_and_validates_canonical_schema():
    output = {
        "key": "submission-42",
        "response": {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "submission_identifier": "untrusted",
                                        "answers": [],
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        },
    }

    key, result = parse_vertex_batch_output_record(output, {"questions": []}, compact_output=False)

    assert key == "submission-42"
    assert isinstance(result, StudentGradingExtractionResult)
    assert result.submission_identifier == "submission-42"


def test_compact_batch_output_expands_with_frozen_rubric():
    rubric = {
        "questions": [
            {
                "question_id": "Q1",
                "section_id": "Section A",
                "max_marks": 2.0,
                "criteria": [
                    {"criterion_id": "C1", "description": "Formula", "marks": 2.0}
                ],
            }
        ]
    }
    output = {
        "key": "submission-compact",
        "response": {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "sn": "Student",
                                        "rn": "R-1",
                                        "a": [
                                            {
                                                "q": "Q1",
                                                "p": 1,
                                                "t": "F = ma",
                                                "b": [
                                                    {
                                                        "p": 1,
                                                        "x": 0.1,
                                                        "y": 0.2,
                                                        "w": 0.3,
                                                        "h": 0.4,
                                                    }
                                                ],
                                                "c": [
                                                    {
                                                        "i": "C1",
                                                        "e": 'PASS | QUOTE: "F = ma"',
                                                        "m": 2.0,
                                                    }
                                                ],
                                                "m": 2.0,
                                                "g": "Correct.",
                                                "x": False,
                                            }
                                        ],
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        },
    }

    key, result = parse_vertex_batch_output_record(
        output,
        rubric,
        compact_output=True,
    )

    assert key == "submission-compact"
    assert result.submission_identifier == key
    assert result.answers[0].section_id == "Section A"
    assert result.answers[0].criterion_scores[0].description == "Formula"


@pytest.mark.parametrize(
    ("record", "message"),
    [
        ({}, "missing its request key"),
        ({"key": "sub-1"}, "has no response object"),
        ({"key": "sub-1", "status": {"code": 13}}, "failed"),
    ],
)
def test_batch_output_rejects_unmappable_or_failed_rows(record, message):
    with pytest.raises(ValueError, match=message):
        parse_vertex_batch_output_record(record, {"questions": []}, compact_output=False)
