from conftest import process_all, upload_pdf


def test_dashboard_uses_real_backend_data(client, auth_headers, other_headers):
    empty = client.get("/api/dashboard/stats", headers=auth_headers).json()
    assert empty["total_documents"] == 0
    assert empty["by_status"] == {s: 0 for s in ("uploaded", "processing", "review_required", "verified", "failed")}
    assert empty["database_mode"] == "sqlite_dev_fallback"
    assert empty["ai_mode"] == "local_heuristic"

    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    process_all()

    stats = client.get("/api/dashboard/stats", headers=auth_headers).json()
    assert stats["total_documents"] == 1
    assert stats["by_status"]["review_required"] == 1
    assert stats["total_pages"] == 1
    assert stats["total_fields"] > 0
    assert len(stats["pending_verification"]) == 1
    assert stats["pending_verification"][0]["id"] == doc_id

    client.post(f"/api/documents/{doc_id}/review", headers=auth_headers, json={"approve_document": True})
    verified = client.get("/api/dashboard/stats", headers=auth_headers).json()
    assert verified["by_status"]["verified"] == 1
    assert verified["by_status"]["review_required"] == 0
    assert verified["verified_fields"] > 0

    activity = verified["processing_activity"]
    assert activity["processed_today"] == 1
    assert activity["awaiting_review"] == 0
    assert activity["succeeded_jobs"] == 1
    assert activity["failed_jobs"] == 0
    assert activity["success_rate"] == 1.0
    assert activity["average_processing_seconds"] is not None
    assert len(activity["recent_events"]) == 1
    assert activity["recent_events"][0]["document_id"] == doc_id

    other = client.get("/api/dashboard/stats", headers=other_headers).json()
    assert other["total_documents"] == 0
    assert other["processing_activity"]["recent_events"] == []
    assert other["processing_activity"]["succeeded_jobs"] == 0
