import hashlib
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

LIBRARY_NAME = "essayist-sources"
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_TEXT_CHARS = 60000
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "of",
    "on",
    "or",
    "that",
    "the",
    "to",
    "with",
}


class ApiClient:
    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        proxy_url: str | None = None,
        opener: Any = None,
    ) -> None:
        self.api_url = (
            api_url or os.environ.get("MISTRAL_API_URL") or "https://api.mistral.ai"
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("MISTRAL_API_KEY")
        self.proxy_url = proxy_url or os.environ.get("MISTRAL_API_HTTP_PROXY")
        if not self.api_key:
            raise RuntimeError("MISTRAL_API_KEY is not available in the sandbox")
        self.opener = opener or self._make_opener()

    def _make_opener(self) -> Any:
        if self.proxy_url:
            return urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": self.proxy_url, "https": self.proxy_url})
            )
        return urllib.request.build_opener()

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        expect_json: bool = True,
        timeout: int = 60,
    ) -> Any:
        request_headers = {"Accept": "application/json", "Authorization": f"Bearer {self.api_key}"}
        if headers:
            request_headers.update(headers)
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.api_url + path,
            data=body,
            headers=request_headers,
            method=method,
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                response_body = response.read()
                content_type = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:800]
            raise RuntimeError(
                f"Mistral API {method} {path} returned HTTP {error.code}: {detail}"
            ) from error
        except urllib.error.URLError as error:
            raise RuntimeError(f"Mistral API {method} {path} failed: {error.reason}") from error
        if not expect_json:
            return response_body
        if not response_body:
            return None
        try:
            return json.loads(response_body)
        except json.JSONDecodeError as error:
            if "json" in content_type:
                raise RuntimeError(f"Mistral API {method} {path} returned invalid JSON") from error
            return response_body.decode("utf-8", errors="replace")


def workspace_root() -> Path:
    return Path(os.environ.get("ESSAYIST_WORKSPACE", "/workspace"))


def ensure_library(client: ApiClient) -> dict[str, Any]:
    response = client.request("GET", "/v1/libraries?page_size=100")
    if isinstance(response, dict):
        libraries = response.get("data") or response.get("libraries") or []
    else:
        libraries = response or []
    for library in libraries:
        if library.get("name") == LIBRARY_NAME:
            return library
    return client.request(
        "POST",
        "/v1/libraries",
        json_body={
            "name": LIBRARY_NAME,
            "description": "Persistent academic PDF sources for the Essayist research agent.",
        },
    )


def list_documents(client: ApiClient, library_id: str) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for page in range(10):
        response = client.request(
            "GET",
            f"/v1/libraries/{library_id}/documents?page_size=100&page={page}&sort_by=created_at&sort_order=desc",
        )
        if isinstance(response, dict):
            items = response.get("data") or response.get("documents") or []
        else:
            items = response or []
        documents.extend(items)
        if len(items) < 100:
            break
    return documents


def file_digest(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def upload_document(client: ApiClient, library_id: str, path: Path) -> dict[str, Any]:
    content = path.read_bytes()
    if not content:
        raise ValueError(f"{path.name} is empty")
    if len(content) > MAX_PDF_BYTES:
        raise ValueError(f"{path.name} exceeds the 100 MiB upload limit")
    boundary = "----essayist" + uuid.uuid4().hex
    filename = path.name.replace("\\", "_").replace('"', "_")
    body = (
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return client.request(
        "POST",
        f"/v1/libraries/{library_id}/documents",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=120,
    )


def upload_pdf_if_new(
    client: ApiClient,
    library_id: str,
    path: Path,
    existing_documents: list[dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    digest = file_digest(path)
    for document in existing_documents:
        if document.get("hash") == digest:
            return document, False
    document = upload_document(client, library_id, path)
    existing_documents.append(document)
    return document, True


def candidate_pdfs(paths: list[str] | None) -> list[Path]:
    if paths:
        candidates = [Path(path) for path in paths]
    else:
        candidates = []
        for root in (workspace_root(), Path("/mnt/data")):
            if root.exists():
                candidates.extend(root.rglob("*.pdf"))
    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        if not path.is_file() or path.suffix.lower() != ".pdf":
            continue
        if ".essayist" in path.parts or ".venv" in path.parts:
            continue
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def ingest_uploads(client: ApiClient, paths: list[str] | None = None) -> dict[str, Any]:
    library = ensure_library(client)
    documents = list_documents(client, library["id"])
    uploaded: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for path in candidate_pdfs(paths):
        try:
            document, created = upload_pdf_if_new(client, library["id"], path, documents)
            if created:
                uploaded.append(document)
            else:
                skipped.append(
                    {"path": str(path), "name": path.name, "reason": "already_in_library"}
                )
        except Exception as error:
            errors.append({"path": str(path), "error": str(error)})
    return {
        "library_id": library["id"],
        "uploaded": uploaded,
        "skipped": skipped,
        "errors": errors,
        "documents": list_documents(client, library["id"]),
    }


def parse_text_payload(payload: Any) -> str:
    if payload is None:
        return ""
    if isinstance(payload, bytes):
        text = payload.decode("utf-8", errors="replace")
        try:
            return parse_text_payload(json.loads(text))
        except json.JSONDecodeError:
            return text
    if isinstance(payload, str):
        stripped = payload.lstrip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return parse_text_payload(json.loads(payload))
            except json.JSONDecodeError:
                return payload
        return payload
    if isinstance(payload, dict):
        for key in ("text", "content", "extracted_text", "text_content", "data", "chunks"):
            if key in payload:
                return parse_text_payload(payload[key])
        return ""
    if isinstance(payload, list):
        return "\n".join(filter(None, (parse_text_payload(item) for item in payload)))
    return str(payload)


def read_text_content(client: ApiClient, library_id: str, document_id: str) -> str:
    payload = client.request(
        "GET",
        f"/v1/libraries/{library_id}/documents/{document_id}/text_content",
        expect_json=False,
    )
    return parse_text_payload(payload)


def tokenize(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", text.lower()) if token not in STOPWORDS]


def score_text(query: str, text: str) -> int:
    terms = tokenize(query)
    if not terms:
        return 0
    lowered = text.lower()
    score = sum(lowered.count(term) for term in terms)
    if query.strip().lower() in lowered:
        score += 20
    return score


def make_excerpt(text: str, query: str, max_chars: int = 1400) -> str:
    lowered = text.lower()
    positions = [lowered.find(term) for term in tokenize(query) if lowered.find(term) >= 0]
    start = max(0, min(positions) - 250) if positions else 0
    return text[start : start + max_chars]


def source_metadata(document: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": document.get("id"),
        "name": document.get("name"),
        "hash": document.get("hash"),
        "summary": document.get("summary"),
        "processing_status": document.get("processing_status"),
        "number_of_pages": document.get("number_of_pages"),
        "size": document.get("size"),
    }


def list_sources(client: ApiClient) -> dict[str, Any]:
    library = ensure_library(client)
    documents = list_documents(client, library["id"])
    return {
        "library_id": library["id"],
        "documents": [source_metadata(document) for document in documents],
    }


def search_sources(client: ApiClient, query: str, limit: int = 5) -> dict[str, Any]:
    library = ensure_library(client)
    documents = list_documents(client, library["id"])
    ranked = sorted(
        documents,
        key=lambda document: score_text(
            query, f"{document.get('name', '')} {document.get('summary') or ''}"
        ),
        reverse=True,
    )
    candidates = ranked[:30] if ranked else []
    results: list[dict[str, Any]] = []
    for document in candidates:
        try:
            text = read_text_content(client, library["id"], document["id"])
        except Exception:
            continue
        metadata = f"{document.get('name', '')} {document.get('summary') or ''}"
        score = score_text(query, metadata + "\n" + text)
        if score <= 0:
            continue
        result = source_metadata(document)
        result.update({"score": score, "excerpt": make_excerpt(text, query)})
        results.append(result)
    results.sort(key=lambda result: result["score"], reverse=True)
    return {"library_id": library["id"], "results": results[: max(1, min(limit, 20))]}


def read_source(
    client: ApiClient,
    document_id: str,
    offset: int = 0,
    limit: int = 20000,
) -> dict[str, Any]:
    library = ensure_library(client)
    documents = list_documents(client, library["id"])
    document = next((item for item in documents if item.get("id") == document_id), None)
    if document is None:
        raise ValueError(f"Document {document_id} was not found in {LIBRARY_NAME}")
    text = read_text_content(client, library["id"], document_id)
    start = max(0, offset)
    end = min(len(text), start + max(1, min(limit, MAX_TEXT_CHARS)))
    result = source_metadata(document)
    result.update(
        {
            "text": text[start:end],
            "offset": start,
            "next_offset": end if end < len(text) else None,
            "total_chars": len(text),
        }
    )
    return result


def validate_public_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Only HTTPS PDF URLs are allowed")
    port = parsed.port or 443
    addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError(f"Could not resolve {parsed.hostname}")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local:
            raise ValueError(f"Refusing non-public address for {parsed.hostname}")


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Any:
        validate_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_pdf(url: str, destination: Path) -> Path:
    validate_public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "EssayistResearchAgent/0.1"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), SafeRedirectHandler())
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        with opener.open(request, timeout=45) as response:
            validate_public_url(response.geturl())
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            first_chunk = response.read(8192)
            if not first_chunk.startswith(b"%PDF-") and content_type != "application/pdf":
                raise ValueError(f"URL did not return a PDF: {url}")
            with temporary.open("wb") as handle:
                handle.write(first_chunk)
                total = len(first_chunk)
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_PDF_BYTES:
                        raise ValueError(f"PDF exceeds the 100 MiB limit: {url}")
                    handle.write(chunk)
        temporary.replace(destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def extract_candidates(payload: Any) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            url = value.get("url")
            if (
                value.get("type") == "tool_reference"
                and isinstance(url, str)
                and url.startswith("https://")
            ):
                if url not in seen:
                    seen.add(url)
                    candidates.append({"title": value.get("title") or url, "url": url})
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(payload)
    return candidates


def web_search(client: ApiClient, query: str) -> list[dict[str, str]]:
    response = client.request(
        "POST",
        "/v1/conversations",
        json_body={
            "model": os.environ.get("ESSAYIST_SEARCH_MODEL", "mistral-medium-latest"),
            "instructions": (
                "Use web_search to find public PDF copies of the requested academic paper. "
                "Return candidate titles and URLs only; do not invent sources."
            ),
            "inputs": query,
            "tools": [{"type": "web_search"}],
            "store": False,
        },
        timeout=120,
    )
    return extract_candidates(response)


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def state_path() -> Path:
    return workspace_root() / ".essayist" / "state.json"


def load_state() -> dict[str, Any]:
    path = state_path()
    if not path.exists():
        return {"search_attempts": {}, "found": {}}
    state = json.loads(path.read_text(encoding="utf-8"))
    state.setdefault("search_attempts", {})
    state.setdefault("found", {})
    return state


def save_state(state: dict[str, Any]) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def find_publication_pdf(
    client: ApiClient,
    title: str,
    authors: str | None = None,
    year: int | None = None,
) -> dict[str, Any]:
    key = normalize_title(title)
    if not key:
        raise ValueError("A publication title is required")
    state = load_state()
    library = ensure_library(client)
    documents = list_documents(client, library["id"])
    found = state["found"].get(key)
    if found:
        existing = next(
            (document for document in documents if document.get("id") == found.get("document_id")),
            None,
        )
        if existing:
            return {
                "status": "found",
                "title": title,
                "attempts": state["search_attempts"].get(key, 0),
                "document": existing,
            }
        state["found"].pop(key, None)
    attempts = state["search_attempts"].get(key, 0)
    if attempts >= 2:
        return {
            "status": "missing",
            "title": title,
            "attempts": attempts,
            "candidates": [],
            "errors": [],
        }
    errors: list[dict[str, str]] = []
    candidates_seen: list[dict[str, str]] = []
    while attempts < 2:
        attempt = attempts + 1
        query_parts = [title]
        if authors:
            query_parts.append(authors)
        if year:
            query_parts.append(str(year))
        query_parts.append("PDF" if attempt == 1 else "filetype:pdf")
        query = " ".join(query_parts)
        try:
            candidates = web_search(client, query)
            candidates_seen.extend(candidates)
        except Exception as error:
            errors.append({"attempt": str(attempt), "error": str(error)})
            attempts = attempt
            state["search_attempts"][key] = attempts
            save_state(state)
            continue
        for candidate in candidates[:3]:
            url = candidate["url"]
            try:
                destination = (
                    workspace_root() / "downloads" / f"{re.sub(r'[^a-z0-9]+', '-', key)}.pdf"
                )
                path = download_pdf(url, destination)
                document, created = upload_pdf_if_new(client, library["id"], path, documents)
                state["found"][key] = {
                    "document_id": document.get("id"),
                    "name": document.get("name"),
                    "url": url,
                    "title": candidate.get("title") or title,
                }
                state["search_attempts"][key] = attempt
                save_state(state)
                return {
                    "status": "found",
                    "title": title,
                    "attempts": attempt,
                    "created": created,
                    "document": document,
                    "url": url,
                }
            except Exception as error:
                errors.append({"attempt": str(attempt), "url": url, "error": str(error)})
        attempts = attempt
        state["search_attempts"][key] = attempts
        save_state(state)
    return {
        "status": "missing",
        "title": title,
        "attempts": attempts,
        "candidates": candidates_seen,
        "errors": errors,
    }


def run_command(command: str, payload: dict[str, Any], client: ApiClient) -> Any:
    if command == "list_sources":
        return list_sources(client)
    if command == "ingest_uploads":
        return ingest_uploads(client, payload.get("paths"))
    if command == "search_sources":
        return search_sources(client, payload["query"], payload.get("limit", 5))
    if command == "read_source":
        return read_source(
            client, payload["document_id"], payload.get("offset", 0), payload.get("limit", 20000)
        )
    if command == "find_publication_pdf":
        return find_publication_pdf(
            client, payload["title"], payload.get("authors"), payload.get("year")
        )
    raise ValueError(f"Unknown command: {command}")


def main() -> None:
    if len(sys.argv) < 2:
        raise ValueError("Usage: sandbox_runtime.py COMMAND [JSON_PAYLOAD]")
    command = sys.argv[1]
    payload = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    result = run_command(command, payload, ApiClient())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
