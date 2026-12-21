"""RAG middleware — in-house convention search and comment enrichment (qualitative only, separate from detection).

retriever: calls the Dev1 KMS search API (no direct DB/embedding access — risks 1 and 2)
augment  : search results → rag_context format for comments (qualitative guide)
"""
