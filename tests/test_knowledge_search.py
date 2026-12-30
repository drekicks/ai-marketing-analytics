"""Exercise the actual retrieval predicates with an isolated knowledge index."""

import pytest
from sqlalchemy import create_engine, event

from app.utils import knowledge_search


@pytest.fixture
def knowledge_index(monkeypatch):
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS ai")
        connection.exec_driver_sql("""
            CREATE TABLE ai.knowledge_chunks (
                id INTEGER PRIMARY KEY, source TEXT, category TEXT, title TEXT, content TEXT, embedding REAL
            )
        """)
        for source, distance in (("metrics.md", 0.1), ("segments.md", 0.2), ("unassigned.md", 0)):
            connection.exec_driver_sql(
                "INSERT INTO ai.knowledge_chunks (source, category, title, content, embedding) VALUES (?, ?, ?, ?, ?)",
                [(source, "Shared metrics", "Conversion Rate", f"{source} definition {index}", distance)
                 for index in range(7)],
            )
        connection.exec_driver_sql("""
            INSERT INTO ai.knowledge_chunks (source, category, title, content, embedding)
            VALUES ('metrics.md', 'CRM-only glossary', 'Other', 'CRM category hit', 0.9)
        """)

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def substitute_vector_operator(_conn, _cursor, statement, parameters, _context, _many):
        # Use scalar distances in SQLite. The application's filters, ranking and limit still run.
        return statement.replace("embedding <=> CAST(? AS vector)", "abs(embedding - ?)"), parameters

    calls = []

    def embed(question):
        calls.append(question)
        return 0.0

    monkeypatch.setattr(knowledge_search, "get_database_engine", lambda: engine)
    monkeypatch.setattr(knowledge_search, "create_embedding", embed)
    yield calls
    engine.dispose()


def test_category_search_is_scoped_and_bounded(knowledge_index):
    results = knowledge_search.search_knowledge_base("List shared metrics", limit=2)
    assert [item["source"] for item in results] == ["metrics.md", "metrics.md"]
    assert not knowledge_index


def test_semantic_search_filters_sources_before_limit(knowledge_index):
    # unassigned.md is closest to the question but is not a listed knowledge source.
    question = "Find something uncategorised"
    results = knowledge_search.search_knowledge_base(question, limit=99)
    assert knowledge_index == [question]
    assert len(results) == knowledge_search.MAX_KNOWLEDGE_RESULTS
    assert "unassigned.md" not in {item["source"] for item in results}
    assert [item["source"] for item in results] == ["metrics.md"] * knowledge_search.MAX_KNOWLEDGE_RESULTS
