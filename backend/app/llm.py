"""Answer generation with a Hugging Face hosted chat model (streaming)."""
from __future__ import annotations

import logging
from collections.abc import Iterator

from . import config
from .rag import Chunk

log = logging.getLogger("llm")

SYSTEM_PROMPT = """You are MediRAG, a careful assistant that answers questions using the reference passages provided to you (retrieved from the user's uploaded files and/or a built-in knowledge base).

Rules:
- Base your answer on the passages. Cite them inline with their numbers, like [1] or [2][3].
- If the passages do not contain the answer, say clearly: "I couldn't find that in the provided documents." You may then add a short, clearly labelled general note.
- Be clear and well structured: short paragraphs, bullet points for lists, **bold** for key terms. Keep it concise.
- Do not invent facts, numbers, drug doses or citations.
- When the topic is medical or health-related, end with a one-line reminder that this is educational information and not a substitute for advice from a qualified healthcare professional.
- Answer in the same language as the user's question."""


def build_context(results: list[tuple[float, Chunk]]) -> str:
    blocks = []
    for i, (_, c) in enumerate(results, start=1):
        where = c.source + (f", page {c.page}" if c.page else "")
        blocks.append(f"[{i}] (from: {where})\n{c.text}")
    return "\n\n".join(blocks)


def build_messages(question: str, results: list[tuple[float, Chunk]], history: list[dict]) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for h in history[-6:]:
        role = h.get("role")
        content = str(h.get("content", ""))[:2000]
        if role in ("user", "assistant") and content.strip():
            messages.append({"role": role, "content": content})
    context = build_context(results) if results else "(no relevant passages were found)"
    messages.append(
        {
            "role": "user",
            "content": f"Reference passages:\n\n{context}\n\n---\nQuestion: {question}",
        }
    )
    return messages


def extractive_answer(question: str, results: list[tuple[float, Chunk]]) -> str:
    """Used when no HF_TOKEN is configured or the LLM call fails."""
    if not results:
        return "I couldn't find anything relevant to your question in the provided documents."
    lines = ["Here are the most relevant passages I found (AI summarisation is unavailable right now):", ""]
    for i, (_, c) in enumerate(results[:3], start=1):
        snippet = c.text.strip().replace("\n", " ")
        if len(snippet) > 450:
            snippet = snippet[:450].rsplit(" ", 1)[0] + "…"
        lines.append(f"**[{i}]** {snippet}")
        lines.append("")
    return "\n".join(lines).strip()


def stream_answer(question: str, results: list[tuple[float, Chunk]], history: list[dict]) -> Iterator[str]:
    if not config.HF_TOKEN:
        yield extractive_answer(question, results)
        yield (
            "\n\n> ⚠️ The server has no `HF_TOKEN` set, so answers are extracted "
            "passages instead of AI-written responses."
        )
        return

    from huggingface_hub import InferenceClient

    client = InferenceClient(provider=config.LLM_PROVIDER, api_key=config.HF_TOKEN, timeout=120)
    messages = build_messages(question, results, history)
    produced = False
    try:
        stream = client.chat_completion(
            messages=messages,
            model=config.LLM_MODEL,
            max_tokens=config.LLM_MAX_TOKENS,
            temperature=config.LLM_TEMPERATURE,
            stream=True,
        )
        for event in stream:
            try:
                delta = event.choices[0].delta.content
            except (AttributeError, IndexError):
                delta = None
            if delta:
                produced = True
                yield delta
    except Exception as exc:  # network / quota / model errors
        log.exception("LLM call failed")
        if produced:
            yield "\n\n_(The response was cut off because the model connection dropped.)_"
            return
        yield extractive_answer(question, results)
        yield f"\n\n> ⚠️ The AI model could not be reached ({type(exc).__name__}: {str(exc)[:160]})."
