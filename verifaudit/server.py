"""Optional local web interface. No databases, outbound calls or file retention."""

import argparse
import base64
import html
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from verifaudit.core import verify_document
from verifaudit.document import MAX_DOCUMENT_BYTES, parse_document, safe_message

WEB = Path(__file__).parent / "web"
# Envelope uses JSON strings to preserve duplicate keys in the supplied export.
MAX_REQUEST_BYTES = 2 * MAX_DOCUMENT_BYTES + 8 * 1024 * 1024
# URL-encoded UTF-8 bytes may each occupy three ASCII characters.
MAX_IMPORT_BYTES = 6 * MAX_DOCUMENT_BYTES + 1024
app = FastAPI(title="VerifAudit", version="0.1.0", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    )
    return response


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/healthz")
def health():
    return {"status": "ok"}


def invalid(message, status=400):
    return JSONResponse(
        status_code=status,
        content={
            "verified": False,
            "complete": False,
            "checks": [{"id": "input", "status": "failed", "error": message}],
        },
    )


def import_error(message: str, status: int) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<title>VerifAudit · Import error</title><link rel="stylesheet" href="/static/style.css">'
        f"<main><h1>Could not import audit</h1><p>{html.escape(message)}</p>"
        '<p><a href="/">Open the verifier and upload the JSON manually</a></p></main></html>',
        status_code=status,
    )


@app.post("/import", response_class=HTMLResponse)
async def import_audit(request: Request):
    # This is deliberately a document navigation, not a cross-origin API.
    # No URLs are fetched, no cookies/credentials are required, and no files
    # are retained. The regular same-origin verification API remains unchanged.
    if (
        request.headers.get("content-type", "").split(";")[0].strip()
        != "application/x-www-form-urlencoded"
    ):
        return import_error("Expected a browser form with audit JSON", 415)
    if (
        request.headers.get("sec-fetch-mode", "navigate") != "navigate"
        or request.headers.get("sec-fetch-dest", "document") != "document"
    ):
        return import_error("Open imported audits in a top-level browser tab", 403)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_IMPORT_BYTES:
            return import_error("Request exceeds size limit", 413)
        body.extend(chunk)
    try:
        fields = parse_qs(
            body.decode("ascii"),
            keep_blank_values=True,
            strict_parsing=True,
            encoding="utf-8",
            errors="strict",
            max_num_fields=2,
        )
        if (
            set(fields) - {"audit", "observed"}
            or len(fields.get("audit", [])) != 1
            or len(fields.get("observed", [])) > 1
        ):
            raise ValueError("Expected exactly one audit and optional observed JSON")
        audit = fields["audit"][0]
        observed = fields.get("observed", [""])[0]
        if not audit:
            raise ValueError("Missing audit JSON")
        if any(len(value.encode("utf-8")) > MAX_DOCUMENT_BYTES for value in (audit, observed)):
            return import_error("File exceeds the 16 MiB limit", 413)
    except (ValueError, UnicodeError) as exc:
        return import_error(safe_message(exc), 400)

    # Inert base64 preserves the exact UTF-8 bytes (including duplicate keys
    # and invalid JSON) without HTML parser normalization or markup injection.
    def imported_file(value: str, element_id: str) -> str:
        encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
        return f'<textarea id="{element_id}" hidden>{encoded}</textarea>'

    imported = imported_file(audit, "imported-audit")
    if observed:
        imported += imported_file(observed, "imported-observed")
    page = (WEB / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("<!-- IMPORTED_AUDIT -->", imported, 1))


@app.post("/api/v1/verify")
async def verify(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        return invalid("Expected application/json", 415)
    if request.headers.get("sec-fetch-site") == "cross-site":
        return invalid("Cross-site verification requests are not allowed", 403)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_REQUEST_BYTES:
            return invalid("Request exceeds size limit", 413)
        body.extend(chunk)
    try:
        wrapper = parse_document(bytes(body), MAX_REQUEST_BYTES)
        if not isinstance(wrapper.get("audit"), str) or (
            wrapper.get("observed") is not None and not isinstance(wrapper["observed"], str)
        ):
            raise ValueError("Expected audit and optional observed JSON strings")
        audit = parse_document(wrapper["audit"])
        observed = (
            parse_document(wrapper["observed"]) if wrapper.get("observed") is not None else None
        )
    except (ValueError, UnicodeError) as exc:
        return invalid(safe_message(exc))
    return await run_in_threadpool(verify_document, audit, observed)


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the local VerifAudit web interface")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8003)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)


if __name__ == "__main__":
    main()
