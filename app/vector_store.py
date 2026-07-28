import chromadb
from sentence_transformers import SentenceTransformer

client = chromadb.PersistentClient(path="./data/chroma")

collection = client.get_or_create_collection(
    name="knowledge_chunks"
)

model = SentenceTransformer(
    "paraphrase-multilingual-MiniLM-L12-v2"
)


def add_chunks(chunks: list[dict]):
    texts = [chunk["content"] for chunk in chunks]
    embeddings = model.encode(texts).tolist()
    ids = [str(chunk["id"]) for chunk in chunks]

    collection.upsert(
        ids=ids,
        documents=texts,
        embeddings=embeddings,
        metadatas=[
            {
                "document_id": chunk["document_id"],
                "chunk_index": chunk["chunk_index"],
            }
            for chunk in chunks
        ],
    )


def search_chunks(query: str, top_k: int = 3):
    query_embedding = model.encode([query]).tolist()

    return collection.query(
        query_embeddings=query_embedding,
        n_results=top_k,
    )