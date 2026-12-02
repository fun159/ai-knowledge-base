import re


COMMON_CHINESE_TERMS = {
    "什么", "怎么", "如何", "哪些", "一个", "这个", "那个", "请问", "可以",
    "一下", "关于", "是否", "为什么", "有没有", "内容", "资料", "文档",
}


def split_text(content: str, chunk_size: int = 700, overlap: int = 120) -> list[str]:
    """Split text on paragraph/sentence seams and preserve limited overlap."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be non-negative and smaller than chunk_size")

    content = re.sub(r"\r\n?", "\n", content).strip()
    if not content:
        return []

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n+", content) if part.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        parts = re.split(r"(?<=[。！？.!?；;])\s*", paragraph)
        for part in (item.strip() for item in parts if item.strip()):
            if len(part) > chunk_size:
                if current:
                    chunks.append(current)
                    current = ""
                step = chunk_size - overlap
                chunks.extend(part[start:start + chunk_size] for start in range(0, len(part), step))
                continue

            candidate = f"{current}\n{part}".strip() if current else part
            if len(candidate) <= chunk_size:
                current = candidate
            else:
                chunks.append(current)
                current = f"{current[-overlap:]}\n{part}".strip() if overlap else part

    if current:
        chunks.append(current)
    return chunks


def decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文件编码，请将文档另存为 UTF-8、GBK 或 GB18030 格式后重试。")


def query_terms(question: str) -> set[str]:
    normalized = question.lower().strip()
    terms = {
        term
        for term in re.findall(r"[a-z0-9][a-z0-9_.-]{1,}", normalized)
        if len(term) >= 2
    }

    for sequence in re.findall(r"[\u4e00-\u9fff]+", normalized):
        for size in (2, 3):
            terms.update(
                sequence[index:index + size]
                for index in range(len(sequence) - size + 1)
                if sequence[index:index + size] not in COMMON_CHINESE_TERMS
            )
    return terms
