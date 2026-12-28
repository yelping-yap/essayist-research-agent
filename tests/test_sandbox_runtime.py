import json
from unittest.mock import Mock, patch

import pytest

from essayist import sandbox_runtime as runtime


def library_client(documents=None, text=""):
    library = {"id": "lib-1", "name": runtime.LIBRARY_NAME}
    documents = documents or []

    def request(method, path, **kwargs):
        if path.startswith("/v1/libraries?"):
            return {"data": [library]}
        if path == "/v1/libraries":
            return library
        if "/documents?" in path:
            return {"data": documents}
        if path.endswith("/text_content"):
            return json.dumps({"text": text}).encode()
        if path.endswith("/documents"):
            return {"id": "new-doc", "name": "new.pdf", "hash": "new-hash"}
        raise AssertionError(path)

    client = Mock()
    client.request.side_effect = request
    return client


def test_normalize_title():
    assert runtime.normalize_title("  Social Media & Society! ") == "social media society"


def test_tokenize_removes_stopwords():
    assert runtime.tokenize("The social and political life") == ["social", "political", "life"]


def test_score_text_prefers_exact_phrase():
    assert runtime.score_text("social media", "social media research") > runtime.score_text(
        "social media", "social and media research"
    )


def test_parse_text_payload_handles_library_shapes():
    assert runtime.parse_text_payload({"text": "hello"}) == "hello"
    assert runtime.parse_text_payload([{"content": "one"}, {"text": "two"}]) == "one\ntwo"
    assert runtime.parse_text_payload(b'{"content":"bytes"}') == "bytes"


def test_ensure_library_reuses_named_library():
    client = library_client()
    assert runtime.ensure_library(client)["id"] == "lib-1"


def test_ensure_library_creates_missing_library():
    client = Mock()
    client.request.side_effect = [{"data": []}, {"id": "lib-new", "name": runtime.LIBRARY_NAME}]
    assert runtime.ensure_library(client)["id"] == "lib-new"
    assert client.request.call_count == 2


def test_upload_pdf_if_new_skips_matching_hash(tmp_path):
    path = tmp_path / "paper.pdf"
    path.write_bytes(b"%PDF-test")
    digest = runtime.file_digest(path)
    client = Mock()
    document, created = runtime.upload_pdf_if_new(
        client,
        "lib-1",
        path,
        [{"id": "doc-1", "hash": digest}],
    )
    assert created is False
    assert document["id"] == "doc-1"
    client.request.assert_not_called()


def test_upload_pdf_if_new_uploads_new_content(tmp_path):
    path = tmp_path / "paper.pdf"
    path.write_bytes(b"%PDF-new")
    client = Mock()
    client.request.return_value = {"id": "doc-new", "hash": "new"}
    document, created = runtime.upload_pdf_if_new(client, "lib-1", path, [])
    assert created is True
    assert document["id"] == "doc-new"
    client.request.assert_called_once()


def test_candidate_pdfs_filters_non_pdfs_and_hidden_files(tmp_path):
    (tmp_path / "visible.pdf").write_bytes(b"%PDF-a")
    (tmp_path / "notes.txt").write_text("not a pdf")
    (tmp_path / ".hidden.pdf").write_bytes(b"%PDF-b")
    assert [path.name for path in runtime.candidate_pdfs([str(tmp_path)])] == []
    assert [path.name for path in runtime.candidate_pdfs([str(tmp_path / "visible.pdf")])] == [
        "visible.pdf"
    ]


def test_ingest_uploads_reports_uploaded_and_duplicate(tmp_path, monkeypatch):
    monkeypatch.setenv("ESSAYIST_WORKSPACE", str(tmp_path))
    path = tmp_path / "paper.pdf"
    path.write_bytes(b"%PDF-test")
    client = library_client()
    result = runtime.ingest_uploads(client, [str(path)])
    assert len(result["uploaded"]) == 1
    assert result["errors"] == []


def test_read_source_supports_offsets():
    document = {"id": "doc-1", "name": "paper.pdf"}
    client = library_client([document], text="abcdefghij")
    result = runtime.read_source(client, "doc-1", offset=2, limit=4)
    assert result["text"] == "cdef"
    assert result["next_offset"] == 6
    assert result["total_chars"] == 10


def test_search_sources_returns_ranked_excerpt():
    document = {"id": "doc-1", "name": "paper.pdf", "summary": "social media research"}
    client = library_client([document], text="Social media shapes political participation.")
    result = runtime.search_sources(client, "social media", limit=1)
    assert result["results"][0]["id"] == "doc-1"
    assert "Social media" in result["results"][0]["excerpt"]


def test_validate_public_url_blocks_private_addresses():
    with patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("127.0.0.1", 443))]):
        with pytest.raises(ValueError, match="non-public"):
            runtime.validate_public_url("https://example.com/paper.pdf")


def test_validate_public_url_allows_public_address():
    with patch(
        "socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 443))]
    ):
        runtime.validate_public_url("https://example.com/paper.pdf")


class FakeResponse:
    def __init__(self, body, content_type="application/pdf", url="https://example.com/paper.pdf"):
        self.body = body
        self.headers = {"Content-Type": content_type}
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self, size=-1):
        if size < 0 or size >= len(self.body):
            body, self.body = self.body, b""
            return body
        body, self.body = self.body[:size], self.body[size:]
        return body

    def geturl(self):
        return self.url


def test_download_pdf_rejects_html(tmp_path):
    response = FakeResponse(b"<html>not a pdf</html>", content_type="text/html")
    opener = Mock()
    opener.open.return_value = response
    with (
        patch("urllib.request.build_opener", return_value=opener),
        patch.object(runtime, "validate_public_url"),
        pytest.raises(ValueError, match="did not return a PDF"),
    ):
        runtime.download_pdf("https://example.com/paper.pdf", tmp_path / "paper.pdf")


def test_extract_candidates_deduplicates_tool_references():
    payload = {
        "outputs": [
            {
                "content": [
                    {"type": "tool_reference", "title": "Paper", "url": "https://example.com/p.pdf"}
                ]
            },
            {
                "content": [
                    {"type": "tool_reference", "title": "Paper", "url": "https://example.com/p.pdf"}
                ]
            },
        ]
    }
    assert runtime.extract_candidates(payload) == [
        {"title": "Paper", "url": "https://example.com/p.pdf"}
    ]


def test_web_search_uses_conversations_tool():
    client = Mock()
    client.request.return_value = {
        "outputs": [
            {
                "content": [
                    {"type": "tool_reference", "title": "Paper", "url": "https://example.com/p.pdf"}
                ]
            }
        ]
    }
    candidates = runtime.web_search(client, "paper PDF")
    assert candidates[0]["url"] == "https://example.com/p.pdf"
    payload = client.request.call_args.kwargs["json_body"]
    assert payload["tools"] == [{"type": "web_search"}]


def test_find_publication_pdf_stops_after_two_attempts(tmp_path, monkeypatch):
    monkeypatch.setenv("ESSAYIST_WORKSPACE", str(tmp_path))
    client = library_client()
    search = Mock(return_value=[])
    monkeypatch.setattr(runtime, "web_search", search)
    first = runtime.find_publication_pdf(client, "Missing Paper")
    second = runtime.find_publication_pdf(client, "Missing Paper")
    assert first["status"] == "missing"
    assert first["attempts"] == 2
    assert second["attempts"] == 2
    assert search.call_count == 2


def test_find_publication_pdf_persists_found_document(tmp_path, monkeypatch):
    monkeypatch.setenv("ESSAYIST_WORKSPACE", str(tmp_path))
    client = library_client()
    pdf = tmp_path / "found.pdf"
    pdf.write_bytes(b"%PDF-found")
    monkeypatch.setattr(
        runtime,
        "web_search",
        Mock(return_value=[{"title": "Found", "url": "https://example.com/p.pdf"}]),
    )
    monkeypatch.setattr(runtime, "download_pdf", Mock(return_value=pdf))
    result = runtime.find_publication_pdf(client, "Found Paper")
    assert result["status"] == "found"
    assert result["document"]["id"] == "new-doc"
    assert runtime.load_state()["found"]
