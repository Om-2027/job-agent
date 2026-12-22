import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def generate_grounded_answer(question, retrieved_chunks, timeout=30):
    """Generate an answer only from retrieved excerpts using an OpenAI API key."""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Set OPENAI_API_KEY to enable generated answers")
    if not retrieved_chunks:
        return "I couldn't find relevant information in your saved sources."

    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    context = "\n\n".join(
        f"[{chunk['citation']}]\n{chunk['text']}" for chunk in retrieved_chunks
    )
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Answer using only the supplied source excerpts. Cite every "
                    "factual statement with the exact bracketed source citation. "
                    "If the excerpts do not contain the answer, say so plainly. "
                    "Never invent dates, academic history, or resume details."
                ),
            },
            {
                "role": "user",
                "content": f"Question:\n{question}\n\nSource excerpts:\n{context}",
            },
        ],
    }
    request = Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(
            f"LLM API returned HTTP {error.code}; check API access and model settings"
        ) from error
    except URLError as error:
        raise RuntimeError("Could not reach the configured LLM API") from error
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError) as error:
        raise RuntimeError("LLM API returned an invalid response") from error

    try:
        return result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise RuntimeError("LLM API response did not contain an answer") from error
