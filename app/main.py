from fastapi.staticfiles import StaticFiles
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

deepseek_client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)
from fastapi import FastAPI, File, UploadFile
from sqlalchemy import text
# from app.vector_store import add_chunks
from app.database import engine

app = FastAPI(title="智答库 API")
app.mount("/ui", StaticFiles(directory="static", html=True), name="static")

# 数据库连接
@app.get("/")
def root():
    return {"message": "智答库 API 正在运行"}


@app.get("/health")
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "ok",
            "database": "connected",
        }
    except Exception as error:
        return {
            "status": "error",
            "database": str(error),
        }


@app.post("/documents/upload")
async def upload_document(file: UploadFile = File(...)):
    content = await file.read()
    text_content = content.decode("utf-8")

    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                INSERT INTO documents (filename, file_type, content)
                VALUES (:filename, :file_type, :content)
                """
            ),
            {
                "filename": file.filename,
                "file_type": file.content_type or "text/plain",
                "content": text_content,
            },
        )

        document_id = result.lastrowid

        chunks = split_text(text_content)

        for index, chunk in enumerate(chunks):
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks
                    (document_id, chunk_index, content)
                    VALUES (:document_id, :chunk_index, :content)
                    """
                ),
                {
                    "document_id": document_id,
                    "chunk_index": index,
                    "content": chunk,
                },
            )

    return {
        "message": "文档上传并处理成功",
        "document_id": document_id,
        "filename": file.filename,
        "chunk_count": len(chunks),
    }

# 增加“查看已上传文档”的接口
@app.get("/documents")
def list_documents():
    with engine.connect() as connection:
        result = connection.execute(
            text(
                """
                SELECT id, filename, file_type, created_at
                FROM documents
                ORDER BY created_at DESC
                """
            )
        )

        documents = [
            {
                "id": row.id,
                "filename": row.filename,
                "file_type": row.file_type,
                "created_at": str(row.created_at),
            }
            for row in result
        ]

    return {
        "documents": documents,
        "total": len(documents),
    }

# 添加切分函数
def split_text(content: str, chunk_size: int = 300):
    return [
        content[i:i + chunk_size]
        for i in range(0, len(content), chunk_size)
    ]

# 添加处理文档接口
@app.post("/documents/{document_id}/process")
def process_document(document_id: int):
    with engine.begin() as connection:
        document = connection.execute(
            text(
                """
                SELECT id, content
                FROM documents
                WHERE id = :document_id
                """
            ),
            {"document_id": document_id},
        ).mappings().first()

        if document is None:
            return {"error": "文档不存在"}

        chunks = split_text(document["content"])

        connection.execute(
            text(
                """
                DELETE FROM document_chunks
                WHERE document_id = :document_id
                """
            ),
            {"document_id": document_id},
        )

        for index, chunk in enumerate(chunks):
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks
                    (document_id, chunk_index, content)
                    VALUES (:document_id, :chunk_index, :content)
                    """
                ),
                {
                    "document_id": document_id,
                    "chunk_index": index,
                    "content": chunk,
                },
            )

    return {
        "message": "文档处理成功",
        "document_id": document_id,
        "chunk_count": len(chunks),
    }

# # 添加建立索引接口
# @app.post("/documents/{document_id}/index")
# def index_document(document_id: int):
#     with engine.connect() as connection:
#         chunks = connection.execute(
#             text(
#                 """
#                 SELECT id, document_id, chunk_index, content
#                 FROM document_chunks
#                 WHERE document_id = :document_id
#                 ORDER BY chunk_index
#                 """
#             ),
#             {"document_id": document_id},
#         ).mappings().all()

#     if not chunks:
#         return {
#             "error": "没有找到文本块，请先处理文档"
#         }

#     add_chunks([dict(chunk) for chunk in chunks])

#     return {
#         "message": "向量索引创建成功",
#         "document_id": document_id,
#         "chunk_count": len(chunks),
#     }

# 添加基础检索接口
@app.get("/search")
def search_documents(keyword: str):
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT
                    d.filename,
                    c.chunk_index,
                    c.content
                FROM document_chunks c
                JOIN documents d ON d.id = c.document_id
                WHERE c.content LIKE :keyword
                ORDER BY c.document_id, c.chunk_index
                LIMIT 5
                """
            ),
            {"keyword": f"%{keyword}%"},
        ).mappings().all()

    return {
        "query": keyword,
        "results": [dict(row) for row in rows],
    }
 
#  添加问答接口
@app.get("/ask")
def ask_question(question: str):
    with engine.connect() as connection:
     rows = connection.execute(
     text(
        """
        SELECT d.filename, c.content
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.content LIKE :keyword
          AND d.id = (
              SELECT MAX(id)
              FROM documents
          )
        LIMIT 5
        """
    ),
    {"keyword": f"%{question}%"},
).mappings().all()
    if not rows:
        return {
            "answer": "知识库中没有找到相关内容。",
            "sources": [],
        }

    context = "\n\n".join(
        f"来源：{row['filename']}\n内容：{row['content']}"
        for row in rows
    )

    response = deepseek_client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {
                "role": "system",
                "content": (
                    "你是一个知识库问答助手。"
                    "只能根据提供的资料回答。"
                    "如果资料中没有答案，请明确说不知道。"
                ),
            },
            {
                "role": "user",
                "content": f"资料：\n{context}\n\n问题：{question}",
            },
        ],
    )

    answer = response.choices[0].message.content

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO chat_history (question, answer)
                VALUES (:question, :answer)
                """
            ),
            {
                "question": question,
                "answer": answer,
            },
        )

    unique_sources = list(dict.fromkeys(
    row["filename"] for row in rows
))

    return {
    "answer": answer,
    "sources": unique_sources,
}

# 删除文档功能
@app.delete("/documents/{document_id}")
def delete_document(document_id: int):
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                DELETE FROM documents
                WHERE id = :document_id
                """
            ),
            {"document_id": document_id},
        )

    if result.rowcount == 0:
        return {
            "message": "文档不存在",
            "document_id": document_id,
        }

    return {
        "message": "文档删除成功",
        "document_id": document_id,
    }