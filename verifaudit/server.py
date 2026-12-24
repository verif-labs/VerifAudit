"""Optional local web interface. No databases, outbound calls or file retention."""

import argparse
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from verifaudit.core import verify_document
from verifaudit.document import MAX_DOCUMENT_BYTES, parse_document, safe_message

WEB = Path(__file__).parent / "web"
# Envelope uses JSON strings to preserve duplicate keys in the supplied export.
MAX_REQUEST_BYTES = 2 * MAX_DOCUMENT_BYTES + 8 * 1024 * 1024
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
