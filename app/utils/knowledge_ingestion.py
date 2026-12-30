import argparse

from sqlalchemy import text

from app.utils.database import get_database_engine
from app.utils.embedding_service import create_embedding
from app.utils.knowledge_chunker import chunk_document
from app.utils.knowledge_loader import load_knowledge_documents


def build_knowledge_chunks(source: str | None = None):
    chunks = []
    for document in load_knowledge_documents():
        if source is None or document["source"] == source:
            chunks.extend(chunk_document(document))
    return chunks


def ingest_knowledge(source: str | None = None):
    chunks = build_knowledge_chunks(source)
    if not chunks:
        raise ValueError(f"No knowledge chunks found for {source or 'the knowledge directory'}.")

    indexed_chunks = [dict(chunk, embedding=str(create_embedding(chunk["content"]))) for chunk in chunks]
    with get_database_engine().begin() as conn:
        if source is None:
            conn.execute(text("TRUNCATE TABLE ai.knowledge_chunks"))
        else:
            conn.execute(text("LOCK TABLE ai.knowledge_chunks IN SHARE ROW EXCLUSIVE MODE"))
            conn.execute(text("DELETE FROM ai.knowledge_chunks WHERE source = :source"), {"source": source})

        conn.execute(
            text("""
                INSERT INTO ai.knowledge_chunks (source, title, content, embedding, category)
                VALUES (:source, :title, :content, CAST(:embedding AS vector), :category)
            """),
            indexed_chunks,
        )
    print(f"Ingested {len(chunks)} knowledge chunks.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Index the knowledge documents.")
    parser.add_argument("--source", help="Refresh one Markdown file by name.")
    ingest_knowledge(parser.parse_args().source)
