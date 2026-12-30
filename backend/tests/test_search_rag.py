from conftest import process_all, upload_pdf


def test_search_and_rag_citations_isolation_and_abstention(client, auth_headers, other_headers):
    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    process_all()

    search = client.post("/api/search", headers=auth_headers, json={"query": "Acme Supplies invoice total"})
    assert search.status_code == 200
    hits = search.json()["hits"]
    assert hits
    assert hits[0]["document_id"] == doc_id
    assert hits[0]["document_name"] == "invoice.pdf"
    assert hits[0]["page_number"] == 1
    assert hits[0]["content"]
    assert search.json()["mode"] == "local_lexical"

    ask = client.post("/api/ask", headers=auth_headers, json={"question": "What is the vendor name?"})
    assert ask.status_code == 200
    body = ask.json()
    assert body["grounded"] is True
    assert body["abstained"] is False
    assert body["citations"]
    assert body["citations"][0]["document_name"] == "invoice.pdf"
    assert body["citations"][0]["page_number"] == 1
    assert body["citations"][0]["supporting_passage"]

    # Abstain when evidence is unrelated
    abstain = client.post("/api/ask", headers=auth_headers, json={"question": "quantum chromodynamics quark gluon plasma"})
    assert abstain.status_code == 200
    assert abstain.json()["abstained"] is True
    assert abstain.json()["citations"] == []

    # Other user cannot see chunks or citations from this document
    other_search = client.post("/api/search", headers=other_headers, json={"query": "Acme Supplies"})
    assert other_search.status_code == 200
    assert other_search.json()["hits"] == []
    other_ask = client.post("/api/ask", headers=other_headers, json={"question": "What is the vendor name?"})
    assert other_ask.json()["abstained"] is True
