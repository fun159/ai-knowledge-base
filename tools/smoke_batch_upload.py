import argparse
import time

import httpx


TERMINAL_STATUSES = {"completed", "partial_failed", "failed"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test background batch ingestion.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=300)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    files = [
        ("files", ("batch-smoke-one.txt", b"first batch smoke knowledge", "text/plain")),
        (
            "files",
            (
                "batch-smoke-two.md",
                b"# Smoke Section\n\nsecond batch smoke knowledge",
                "text/markdown",
            ),
        ),
    ]
    job_id = None
    document_ids: list[int] = []
    try:
        started_at = time.monotonic()
        response = httpx.post(
            f"{args.base_url}/documents/upload-batch",
            files=files,
            timeout=30,
        )
        response.raise_for_status()
        accepted_in_seconds = time.monotonic() - started_at
        accepted = response.json()
        job_id = accepted["job_id"]
        print({"accepted_in_seconds": round(accepted_in_seconds, 3), "job_id": job_id}, flush=True)

        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            progress_response = httpx.get(
                f"{args.base_url}/ingestion-jobs/{job_id}",
                timeout=30,
            )
            progress_response.raise_for_status()
            progress = progress_response.json()
            if progress["status"] in TERMINAL_STATUSES:
                document_ids = [
                    item["document_id"]
                    for item in progress["items"]
                    if item["document_id"] is not None
                ]
                if progress["status"] != "completed":
                    raise RuntimeError(f"batch ingestion ended as {progress['status']}: {progress}")
                markdown_item = next(
                    item for item in progress["items"]
                    if item["filename"] == "batch-smoke-two.md"
                )
                chunks_response = httpx.get(
                    f"{args.base_url}/documents/{markdown_item['document_id']}/chunks",
                    timeout=30,
                )
                chunks_response.raise_for_status()
                heading_paths = [
                    chunk["heading_path"]
                    for chunk in chunks_response.json()["chunks"]
                ]
                if "Smoke Section" not in heading_paths:
                    raise RuntimeError(f"structured heading was not preserved: {heading_paths}")
                print(
                    {
                        "accepted_in_seconds": round(accepted_in_seconds, 3),
                        "status": progress["status"],
                        "completed_files": progress["completed_files"],
                        "failed_files": progress["failed_files"],
                        "stages": [item["stage"] for item in progress["items"]],
                        "heading_paths": heading_paths,
                    }
                )
                return
            time.sleep(0.5)
        raise TimeoutError(f"batch ingestion did not finish within {args.timeout:g} seconds")
    finally:
        if job_id is not None and not document_ids:
            progress_response = httpx.get(
                f"{args.base_url}/ingestion-jobs/{job_id}",
                timeout=30,
            )
            if progress_response.is_success:
                document_ids = [
                    item["document_id"]
                    for item in progress_response.json().get("items", [])
                    if item["document_id"] is not None
                ]
        for document_id in document_ids:
            httpx.delete(
                f"{args.base_url}/documents/{document_id}",
                timeout=30,
            ).raise_for_status()


if __name__ == "__main__":
    main()
