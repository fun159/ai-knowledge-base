"""Load the sample documents and labels into a dedicated demo knowledge base."""

import argparse
import getpass
import json
import os
import time
from pathlib import Path

import httpx


DEMO_NAME = "智答库 Pro · 星桥演示"
DEMO_DESCRIPTION = "智答库 Pro 自带的虚构发布手册和值班手册"
DEMO_DIRECTORY = Path(__file__).resolve().parents[1] / "demo" / "documents"
POSITIVE = "星桥服务的回滚观察窗口为多少分钟？"
NEGATIVE = "星桥服务的备用机房监控网址是什么？"
SOURCE = "release-handbook.md"
ANSWER_EVIDENCE = "回滚观察窗口为 20 分钟"


def request(client: httpx.Client, method: str, path: str, **kwargs):
    response = client.request(method, path, **kwargs)
    response.raise_for_status()
    return response.json()


def demo_space(client: httpx.Client) -> int:
    items = request(client, "GET", "/knowledge-bases")["knowledge_bases"]
    matches = [item for item in items if item["name"] == DEMO_NAME]
    if len(matches) > 1 or (matches and matches[0]["description"] != DEMO_DESCRIPTION):
        raise RuntimeError("演示知识库名称冲突，请确认现有同名知识库。")
    if matches:
        return matches[0]["id"]
    return request(
        client, "POST", "/knowledge-bases",
        json={"name": DEMO_NAME, "description": DEMO_DESCRIPTION},
    )["id"]


def upload_samples(client: httpx.Client, timeout: float) -> dict:
    samples = [DEMO_DIRECTORY / name for name in (SOURCE, "incident-playbook.md")]

    def documents() -> dict:
        rows = request(client, "GET", "/documents")["documents"]
        return {row["filename"]: row["id"] for row in rows if row["is_current"]}

    existing = documents()
    files = [
        ("files", (sample.name, sample.read_bytes(), "text/markdown"))
        for sample in samples if sample.name not in existing
    ]
    if not files:
        return existing
    job_id = request(client, "POST", "/documents/upload-batch", files=files)["job_id"]
    print(f"演示上传任务 {job_id}", flush=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = request(client, "GET", f"/ingestion-jobs/{job_id}")
        if job["status"] == "completed":
            return documents()
        if job["status"] in {"failed", "partial_failed"}:
            raise RuntimeError(f"演示上传未完成，查看任务 {job_id}。")
        time.sleep(1)
    raise TimeoutError(f"等待任务 {job_id} 超时，可到任务接口查看进度。")


def seed_cases(client: httpx.Client, source_id: int) -> None:
    chunks = request(client, "GET", f"/documents/{source_id}/chunks")["chunks"]
    evidence = next((chunk for chunk in chunks if ANSWER_EVIDENCE in chunk["content"]), None)
    if evidence is None:
        raise RuntimeError("演示手册中不存在预期的回滚证据。")
    existing = request(client, "GET", "/evaluation-cases")["cases"]
    questions = {case["question"] for case in existing}
    for question, chunk_ids, category in (
        (POSITIVE, [evidence["id"]], "fact"),
        (NEGATIVE, [], "unanswerable"),
    ):
        if question not in questions:
            request(client, "POST", "/evaluation-cases", json={
                "question": question,
                "chunk_ids": chunk_ids,
                "category": category,
                "answerable": bool(chunk_ids),
            })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--prompt-api-key", action="store_true", help="Prompt for a key without echoing it.")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--ask", action="store_true", help="Also run the two Q&A requests using the configured model.")
    args = parser.parse_args()
    api_key = (
        getpass.getpass("API Key: ")
        if args.prompt_api_key else os.getenv("ZHIDAKU_DEMO_API_KEY")
    )
    headers = {"X-API-Key": api_key} if api_key else {}
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=60) as client:
        request(client, "GET", "/ready")
        knowledge_base_id = demo_space(client)
        client.headers["X-Knowledge-Base-ID"] = str(knowledge_base_id)
        docs = upload_samples(client, args.timeout)
        seed_cases(client, docs[SOURCE])
        result = request(client, "GET", "/search", params={"keyword": POSITIVE})
        if not any(
            item["filename"] == SOURCE and ANSWER_EVIDENCE in item["content"]
            for item in result["results"]
        ):
            raise RuntimeError("检索没有召回预期证据，请检查当前检索与拒答配置。")
        summary = {"knowledge_base_id": knowledge_base_id, "positive_evidence_found": True}
        if args.ask:
            positive = request(client, "GET", "/ask", params={"question": POSITIVE})
            negative = request(client, "GET", "/ask", params={"question": NEGATIVE})
            summary["citation_status"] = positive["citation_status"]
            summary["negative_abstained"] = negative["abstained"]
            if (
                positive["citation_status"] != "verified"
                or "20" not in positive["answer"]
                or not any(item["filename"] == SOURCE for item in positive["citations"])
                or not negative["abstained"]
            ):
                raise RuntimeError(f"问答验收未达到预期：{summary}")
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
