"""CLI helper to test policy retrieval: python -m app.kb "your question"."""

import sys
from app.kb.retriever import get_retriever


def main() -> None:
    retriever = get_retriever()
    if len(sys.argv) < 2:
        print(
            f"Loaded {retriever.document_count()} documents "
            f"({len(retriever.chunks)} sections)."
        )
        print('Usage: python -m app.kb "restocking fee after 14 days for Pro tier"')
        return

    query = " ".join(sys.argv[1:])
    result = retriever.search(query, top_k=5)
    print(f"Query: {result.query}")
    print(
        f"Max score: {result.max_score} | term_coverage: {result.term_coverage} "
        f"| low_confidence: {result.low_confidence}"
    )
    print("-" * 60)
    if not result.chunks:
        print("No matching sections found.")
        return
    for chunk in result.chunks:
        print(f"[{chunk.citation}] {chunk.section_title} (score={chunk.score:.3f}, eff={chunk.effective_date})")
        first_line = chunk.text.splitlines()[0][:140]
        print(f"  {first_line}")


if __name__ == "__main__":
    main()
