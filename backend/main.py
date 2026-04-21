import base64
import logging
import os
import tempfile
import uuid
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from markitdown import MarkItDown
from pydantic import BaseModel, Field


app = FastAPI(title="Opportunity PDF OCR Service", version="1.0.0")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s"
)
logger = logging.getLogger("pdf-ocr-service")

MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "3"))
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
API_KEY = os.getenv("API_KEY")
converter = MarkItDown()


class ProcessPdfRequest(BaseModel):
    opportunityId: str = Field(..., min_length=15, max_length=18)
    fileName: str = Field(..., min_length=4, max_length=255)
    fileBase64: str = Field(..., min_length=1)


class ProcessPdfResponse(BaseModel):
    success: bool
    markdown: Optional[str] = None
    text: Optional[str] = None
    message: Optional[str] = None
    requestId: str
    meta: Optional[dict] = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/process-pdf", response_model=ProcessPdfResponse)
def process_pdf(payload: ProcessPdfRequest, x_api_key: Optional[str] = Header(default=None)) -> ProcessPdfResponse:
    request_id = str(uuid.uuid4())
    logger.info("request_id=%s event=received opportunity_id=%s file_name=%s", request_id, payload.opportunityId, payload.fileName)

    if API_KEY and x_api_key != API_KEY:
        logger.warning("request_id=%s event=auth_failed", request_id)
        raise HTTPException(status_code=401, detail="Invalid API key.")

    if not payload.fileName.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf files are supported.")

    try:
        pdf_bytes = base64.b64decode(payload.fileBase64, validate=True)
    except Exception as decode_error:
        logger.warning("request_id=%s event=invalid_base64 error=%s", request_id, str(decode_error))
        raise HTTPException(status_code=400, detail="Invalid Base64 payload.") from decode_error

    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Decoded PDF file is empty.")
    if len(pdf_bytes) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"PDF exceeds max allowed size of {MAX_FILE_MB} MB."
        )

    temp_file_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp_file:
            temp_file.write(pdf_bytes)
            temp_file_path = temp_file.name

        result = converter.convert(temp_file_path)
        markdown = getattr(result, "markdown", None)
        text = getattr(result, "text_content", None)

        response = ProcessPdfResponse(
            success=True,
            markdown=markdown,
            text=text,
            message="PDF processed successfully.",
            requestId=request_id,
            meta={"chars": len(text or markdown or ""), "fileName": payload.fileName}
        )
        logger.info(
            "request_id=%s event=processed chars=%s",
            request_id,
            response.meta["chars"]
        )
        return response
    except HTTPException:
        raise
    except Exception as processing_error:
        logger.exception("request_id=%s event=processing_failed", request_id)
        raise HTTPException(status_code=500, detail="Failed to process PDF.") from processing_error
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            os.remove(temp_file_path)
