import argparse
import hashlib
import json
import re
from pathlib import Path

from app.config import settings
from app.database import engine
from app.document_versions import DocumentVersionStore
from app.ingestion import DocumentIngestionService, PendingUpload
from app.rag.adapters.docling_converter import DoclingMarkdownConverter
from app.rag.chunking import StructureAwareChunker
from app.rag.parsing import DocumentParser, DocumentParsingError, ParsedDocument
from app.rag.runtime import create_knowledge_base


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Rebuild a PDF as a separate formula-enriched document version."
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("--filename", help="Stored filename for the new version")
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Persist the new version; the default is a parse-only dry run",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        help="Write the parsed Markdown to this integrity-checked JSON cache",
    )
    parser.add_argument(
        "--reuse-cache",
        action="store_true",
        help="Reuse --cache instead of running formula recognition again",
    )
    parser.add_argument(
        "--supersedes-document-id",
        type=int,
        help="Attach this rebuild as the next version of an existing document",
    )
    parser.add_argument(
        "--version-label",
        help="Optional human-readable version note (maximum 100 characters)",
    )
    return parser.parse_args()


def formula_stats(markdown: str) -> dict:
    latex_formulas = re.findall(
        r"\$\$.*?\$\$|(?<!\$)\$[^$\n]+\$",
        markdown,
        flags=re.DOTALL,
    )
    return {
        "decoded_formula_count": len(latex_formulas),
        "unresolved_formula_count": markdown.count("<!-- formula-not-decoded -->"),
        "decoded_formula_samples": [
            re.sub(r"\s+", " ", formula).strip()[:180]
            for formula in latex_formulas[:5]
        ],
    }


def content_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def write_parse_cache(
    path: Path,
    *,
    source_sha256: str,
    parsed: ParsedDocument,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source_sha256": source_sha256,
                "parser": parsed.parser,
                "unresolved_formula_count": parsed.unresolved_formula_count,
                "markdown": parsed.text,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def read_parse_cache(
    path: Path,
    *,
    source_sha256: str,
    stored_filename: str,
) -> ParsedDocument:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise DocumentParsingError("公式解析缓存版本不受支持。")
    if payload.get("source_sha256") != source_sha256:
        raise DocumentParsingError("公式解析缓存与源 PDF 不匹配。")
    markdown = str(payload.get("markdown", "")).strip()
    if not markdown:
        raise DocumentParsingError("公式解析缓存中没有可索引的 Markdown。")
    return ParsedDocument(
        filename=stored_filename,
        text=markdown,
        parser=str(payload.get("parser") or "docling"),
        unresolved_formula_count=int(payload.get("unresolved_formula_count") or 0),
    )


class PreparsedDocumentParser:
    """Return one verified parse so commit never repeats expensive formula inference."""

    def __init__(
        self,
        parsed: ParsedDocument,
        *,
        expected_sha256: str,
    ) -> None:
        self._parsed = parsed
        self._expected_sha256 = expected_sha256

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        if content_sha256(content) != self._expected_sha256:
            raise DocumentParsingError("待入库 PDF 与已解析内容不匹配。")
        return ParsedDocument(
            filename=Path(filename).name,
            text=self._parsed.text,
            parser=self._parsed.parser,
            unresolved_formula_count=self._parsed.unresolved_formula_count,
        )


def main() -> None:
    args = parse_args()
    source = args.source.resolve(strict=True)
    content = source.read_bytes()
    source_sha256 = content_sha256(content)
    stored_filename = args.filename or f"{source.stem}-formula-v2{source.suffix.lower()}"
    document_parser = DocumentParser(
        DoclingMarkdownConverter(
            formula_enrichment=True,
            formula_model_preset=settings.docling_formula_model,
        ),
        max_file_size=max(settings.max_upload_bytes, len(content)),
        max_pages=settings.max_document_pages,
    )

    if args.reuse_cache:
        if args.cache is None:
            raise SystemExit("--reuse-cache 必须与 --cache 一起使用。")
        parsed = read_parse_cache(
            args.cache,
            source_sha256=source_sha256,
            stored_filename=stored_filename,
        )
    else:
        parsed = document_parser.parse(stored_filename, content)
        if args.cache is not None:
            write_parse_cache(
                args.cache,
                source_sha256=source_sha256,
                parsed=parsed,
            )

    if not args.commit:
        chunks = StructureAwareChunker().chunk(parsed.text)
        print(json.dumps({
            "mode": "dry_run",
            "source": str(source),
            "stored_filename": stored_filename,
            "parser": parsed.parser,
            "chunk_count": len(chunks),
            **formula_stats(parsed.text),
        }, ensure_ascii=False, indent=2))
        return

    knowledge_base = create_knowledge_base(
        engine,
        retrieval_mode=settings.retrieval_mode,
        chroma_path=settings.chroma_path,
        embedding_model=settings.embedding_model,
        reranker_mode=settings.reranker_mode,
        reranker_model=settings.reranker_model,
        reranker_backend=settings.reranker_backend,
        reranker_max_candidates=settings.reranker_max_candidates,
        reranker_cache_size=settings.reranker_cache_size,
        answerability_guard_enabled=settings.answerability_guard_enabled,
        answerability_keyword_threshold=settings.answerability_keyword_threshold,
        answerability_vector_threshold=settings.answerability_vector_threshold,
        answerability_reranker_threshold=settings.answerability_reranker_threshold,
        answerability_reranked_signal=settings.answerability_reranked_signal,
    )
    service = DocumentIngestionService(
        engine,
        PreparsedDocumentParser(parsed, expected_sha256=source_sha256),
        knowledge_base,
        StructureAwareChunker(),
        DocumentVersionStore(engine),
        vector_index_enabled=settings.retrieval_mode == "hybrid",
    )
    result = service.ingest_immediately(
        PendingUpload(
            filename=stored_filename,
            content_type="application/pdf",
            content=content,
            supersedes_document_id=args.supersedes_document_id,
            version_label=args.version_label,
        )
    )
    print(json.dumps({"mode": "committed", **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
