import re

from sqlalchemy import bindparam, text

from app.utils.database import get_database_engine
from app.utils.embedding_service import create_embedding
from app.utils.knowledge_chunker import chunk_document
from app.utils.knowledge_loader import KNOWLEDGE_SOURCES, load_knowledge_documents

MAX_KNOWLEDGE_RESULTS = 5

_TITLE_ALIASES = {
    "Recency Segment": ("recency", "lapsed", "pre lapsed"),
}


def _normalize(text_value: str) -> str:
    return " ".join(re.findall(r"\w+", text_value.casefold()))


def _contains_phrase(question: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {question} "


def _match_category(question: str, categories) -> str | None:
    matches = (category for category in categories if _contains_phrase(question, _normalize(category)))
    return max(matches, key=lambda category: (len(_normalize(category)), category), default=None)


def search_knowledge_base(question: str, limit: int = MAX_KNOWLEDGE_RESULTS):
    sources = KNOWLEDGE_SOURCES
    limit = min(limit, MAX_KNOWLEDGE_RESULTS)
    if limit <= 0:
        return []

    category_query = text("""
        SELECT DISTINCT category
        FROM ai.knowledge_chunks
        WHERE source IN :sources AND category IS NOT NULL
    """).bindparams(bindparam("sources", expanding=True))

    engine = get_database_engine()
    with engine.connect() as conn:
        categories = conn.execute(category_query, {"sources": sources}).scalars().all()
        category = _match_category(_normalize(question), categories)
        if category is not None:
            query = text("""
                SELECT id, source, category, title, content, 1.0 AS similarity
                FROM ai.knowledge_chunks
                WHERE source IN :sources AND category = :category
                ORDER BY id
                LIMIT :limit
            """).bindparams(bindparam("sources", expanding=True))
            return conn.execute(query, {"sources": sources, "category": category, "limit": limit}).mappings().all()

    embedding = create_embedding(question)
    query = text("""
        SELECT id, source, category, title, content,
               1 - (embedding <=> CAST(:embedding AS vector)) AS similarity
        FROM ai.knowledge_chunks
        WHERE source IN :sources AND embedding IS NOT NULL
        ORDER BY embedding <=> CAST(:embedding AS vector), id
        LIMIT :limit
    """).bindparams(bindparam("sources", expanding=True))
    with engine.connect() as conn:
        return conn.execute(
            query, {"sources": sources, "embedding": str(embedding), "limit": limit}
        ).mappings().all()


def search_glossary(question: str, limit: int):
    """Match documented titles and aliases without a database or model."""
    sources = KNOWLEDGE_SOURCES
    limit = min(limit, MAX_KNOWLEDGE_RESULTS)
    if limit <= 0:
        return []
    question = _normalize(question)
    chunks = [
        chunk
        for document in load_knowledge_documents(sources)
        for chunk in chunk_document(document)
    ]
    title_matches = []
    for chunk in chunks:
        title = chunk["title"]
        labels = [title, *re.split(r"[()]", title), *_TITLE_ALIASES.get(title, ())]
        for label in labels:
            phrase = _normalize(label)
            if _contains_phrase(question, phrase):
                title_matches.append((phrase, chunk))

    if title_matches:
        matches = []
        matched_phrases = []
        # Prefer a longer title to one it contains.
        for phrase, chunk in sorted(title_matches, key=lambda match: -len(match[0])):
            if any(_contains_phrase(other, phrase) for other in matched_phrases):
                continue
            matched_phrases.append(phrase)
            if chunk not in matches:
                matches.append(chunk)
        return matches[:limit]

    category = _match_category(question, {chunk["category"] for chunk in chunks if chunk["category"]})
    return [chunk for chunk in chunks if chunk["category"] == category][:limit] if category else []
