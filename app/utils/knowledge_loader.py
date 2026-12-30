from app.config.paths import KNOWLEDGE_DIR

# The index already stores these filenames in its source field.
KNOWLEDGE_SOURCES = ("metrics.md", "segments.md", "data_products.md", "data_quality.md")

def load_knowledge_documents(sources: tuple[str, ...] | None = None):
    documents = []

    paths = sorted(KNOWLEDGE_DIR.glob("*.md")) if sources is None else (KNOWLEDGE_DIR / source for source in sources)
    for file_path in paths:
        content = file_path.read_text(encoding="utf-8")

        documents.append(
            {
                "source": file_path.name,
                "content": content,
            }
        )
    return documents

# if __name__ == "__main__":
#     docs =load_knowledge_documents()
#
#     for doc in docs:
#         print(doc["source"])
#         print(len(doc["content"]))
#         print("-" * 50)
