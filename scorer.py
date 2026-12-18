"""Grades an answer with the local LLM and returns strict, validated JSON."""
from __future__ import annotations

import json
import re
from threading import Event

import config
import prompts
from llm import LLM

_MAX_ANSWER_CHARS = 6000
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


class ScoringError(RuntimeError):
    """The model could not produce a valid score, even after one retry."""


class Scorer:
    def __init__(self, llm: LLM) -> None:
        self.llm = llm

    def score(
        self,
        *,
        role: str,
        difficulty: str,
        question: str,
        answer: str,
        stop_event: Event | None = None,
    ) -> dict:
        """Return {score, strengths, improvements, model_answer, topics}.

        Asks the model twice at most: if the first reply is not valid JSON,
        the bad reply is sent back once with a request to fix it.
        """
        if len(answer) > _MAX_ANSWER_CHARS:
            answer = answer[:_MAX_ANSWER_CHARS] + "\n[... answer truncated ...]"

        base_prompt = prompts.SCORER.format(
            role=role, difficulty=difficulty, question=question, answer=answer
        )
        prompt = base_prompt
        for _attempt in range(2):  # first try + one retry
            raw = self.llm.generate(
                prompt,
                system=prompts.SCORER_SYSTEM,
                json_mode=True,
                temperature=config.SCORER_TEMPERATURE,
                stop_event=stop_event,
            )
            result = _parse_and_validate(raw)
            if result is not None:
                return result
            if stop_event is not None and stop_event.is_set():
                break
            prompt = base_prompt + "\n\n" + prompts.SCORER_RETRY.format(raw=raw)
        raise ScoringError("The model returned invalid JSON twice, so this answer was not graded.")


def _parse_and_validate(text: str) -> dict | None:
    """Return a cleaned result dict, or None if the reply is unusable."""
    data = _extract_json(text)
    if data is None:
        return None
    try:
        score = int(round(float(data.get("score"))))
    except (TypeError, ValueError):
        return None
    if not 1 <= score <= 10:
        return None
    model_answer = data.get("model_answer")
    if not isinstance(model_answer, str) or not model_answer.strip():
        return None
    topics = _string_list(data.get("topics"), fallback=["general"], minimum=1, maximum=3)
    return {
        "score": score,
        "strengths": _string_list(
            data.get("strengths"), fallback=["The answer was recorded."], minimum=2, maximum=3
        ),
        "improvements": _string_list(
            data.get("improvements"),
            fallback=["Add more concrete detail next time."],
            minimum=2,
            maximum=3,
        ),
        "model_answer": model_answer.strip(),
        "topics": [topic.lower() for topic in topics],
    }


def _extract_json(text: str) -> dict | None:
    """Try the raw reply, a fenced code block, then the outermost {...}."""
    candidates = [text.strip()]
    fenced = _FENCE_RE.search(text)
    if fenced:
        candidates.append(fenced.group(1).strip())
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _string_list(value, *, fallback: list[str], minimum: int, maximum: int) -> list[str]:
    items: list[str] = []
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
    items = items[:maximum]
    while len(items) < minimum:
        items.append(fallback[len(items) % len(fallback)])
    return items
