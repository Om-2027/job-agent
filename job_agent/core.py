import math
import re
from collections import Counter


STOP_WORDS = {
    "about", "after", "again", "also", "and", "are", "because", "been",
    "before", "being", "but", "can", "could", "for", "from", "have", "into",
    "its", "more", "most", "not", "our", "out", "over", "such", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "those", "through", "under", "use", "was", "were", "what", "when",
    "where", "which", "while", "with", "will", "within", "you", "your",
}


def tokenize(text):
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.-]{1,}", text.lower())
    return [
        word.strip(".-")
        for word in words
        if word.strip(".-") and word not in STOP_WORDS
    ]


def score_match(resume, job_description):
    job_keywords = set(tokenize(job_description))
    if not job_keywords:
        return 0, set(), set()

    matched = job_keywords & set(tokenize(resume))
    missing = job_keywords - matched
    return round(len(matched) / len(job_keywords) * 100), matched, missing


def split_into_chunks(text, max_words=120):
    if max_words < 1:
        raise ValueError("max_words must be positive")

    chunks = []
    current = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text.strip()):
        words = sentence.split()
        if not words:
            continue
        while len(words) > max_words:
            if current:
                chunks.append(" ".join(current))
                current = []
            chunks.append(" ".join(words[:max_words]))
            words = words[max_words:]
        if current and len(current) + len(words) > max_words:
            chunks.append(" ".join(current))
            current = []
        current.extend(words)
    if current:
        chunks.append(" ".join(current))
    return chunks


def rank_chunks(question, sources, limit=5):
    """Rank source chunks using a small TF-IDF score and return citations."""
    if limit < 1:
        raise ValueError("limit must be positive")

    query_terms = set(tokenize(question))
    if not query_terms:
        return []

    documents = []
    for source in sources:
        for index, text in enumerate(split_into_chunks(source["content"])):
            terms = Counter(tokenize(text))
            if terms:
                documents.append(
                    {
                        "source_id": source["id"],
                        "source_name": source["name"],
                        "chunk_index": index + 1,
                        "text": text,
                        "terms": terms,
                    }
                )

    if not documents:
        return []

    document_frequency = Counter()
    for document in documents:
        document_frequency.update(document["terms"].keys())

    ranked = []
    total_documents = len(documents)
    for document in documents:
        score = sum(
            (1 + math.log(count))
            * (math.log(1 + total_documents / document_frequency[term]))
            for term in query_terms
            if (count := document["terms"].get(term))
        )
        if score:
            ranked.append(
                {
                    "source_id": document["source_id"],
                    "source_name": document["source_name"],
                    "chunk_index": document["chunk_index"],
                    "text": document["text"],
                    "score": score,
                    "citation": (
                        f'{document["source_name"]} '
                        f'(chunk {document["chunk_index"]})'
                    ),
                }
            )

    return sorted(ranked, key=lambda item: item["score"], reverse=True)[:limit]
