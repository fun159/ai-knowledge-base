import argparse
from io import BytesIO

import httpx
from docx import Document


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test the live DOCX ingestion path.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    return parser.parse_args()


def build_docx() -> bytes:
    buffer = BytesIO()
    document = Document()
    document.add_heading("浏览器上传验收", 0)
    document.add_paragraph("标准 DOCX MIME 类型长度超过五十个字符，数据库必须完整保存。")
    document.save(buffer)
    return buffer.getvalue()


def main() -> None:
    args = parse_args()
    document_id = None
    try:
        response = httpx.post(
            f"{args.base_url}/documents/upload",
            files={"file": ("browser-upload.docx", build_docx(), DOCX_MIME)},
            timeout=180,
        )
        response.raise_for_status()
        upload = response.json()
        document_id = upload["document_id"]

        documents = httpx.get(f"{args.base_url}/documents", timeout=30)
        documents.raise_for_status()
        stored = next(
            item for item in documents.json()["documents"]
            if item["id"] == document_id
        )
        print(
            {
                "parser": upload["parser"],
                "index_status": upload["index_status"],
                "stored_mime_length": len(stored["file_type"]),
                "file_size_bytes": stored["file_size_bytes"],
            }
        )
    finally:
        if document_id is not None:
            httpx.delete(f"{args.base_url}/documents/{document_id}", timeout=30).raise_for_status()


if __name__ == "__main__":
    main()
