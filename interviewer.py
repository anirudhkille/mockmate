"""Turns the local LLM into an interviewer: opening, next and follow-up questions.

When the Interviewer is given a `profile_id`, every question prompt is grounded
in the top resume/JD chunks retrieved (NumPy cosine similarity over fastembed
vectors stored in SQLite) for the chosen topic, within the 4096-token budget.
"""
from __future__ import annotations

import re
from threading import Event

import config
import prompts
import rag
from llm import LLM

_HISTORY_TURNS = 3
_ANSWER_PREVIEW_CHARS = 400
_FOLLOW_UP_ANSWER_CHARS = 1200
_LABEL_RE = re.compile(r"^[\s*]*(?:question|q)\s*\d*\s*[:.)\-][\s*]*", re.IGNORECASE)
_FALLBACK_QUESTION = "Tell me about a project you are proud of and the hardest part of it."


class Interviewer:
    def __init__(
        self,
        llm: LLM,
        role: str,
        difficulty: str,
        focus_topics: list[str] | None = None,
        *,
        profile_id: int | None = None,
        retrieve_k: int | None = None,
    ) -> None:
        if difficulty not in config.DIFFICULTIES:
            raise ValueError(f"difficulty must be one of {config.DIFFICULTIES}")
        self.llm = llm
        self.role = role
        self.difficulty = difficulty
        self.focus_topics = list(focus_topics or [])
        self.profile_id = profile_id
        self.retrieve_k = int(retrieve_k or config.RETRIEVE_K)
        self.history: list[tuple[str, str]] = []
        self.last_retrieved: list[dict] = []
        self.last_retrieval_error: str | None = None
        self._topic_cursor = 0
        self._current_topic = self.role

    # -- public API -----------------------------------------------------
    def first_question(
        self, weak_topics: list[str] | None = None, *, stop_event: Event | None = None
    ) -> str:
        system, prompt = self.first_question_prompt(weak_topics)
        return clean_question(self._ask(prompt, system, stop_event))

    def next_question(self, *, stop_event: Event | None = None) -> str:
        system, prompt = self.next_question_prompt()
        return clean_question(self._ask(prompt, system, stop_event))

    def follow_up(
        self, question: str, answer: str, *, stop_event: Event | None = None
    ) -> str:
        system, prompt = self.follow_up_prompt(question, answer)
        return clean_question(self._ask(prompt, system, stop_event))

    # -- prompt builders (the UI uses these to stream tokens) -----------
    def first_question_prompt(self, weak_topics: list[str] | None = None) -> tuple[str, str]:
        topics = self.focus_topics if weak_topics is None else weak_topics
        weak_block = ""
        if topics:
            weak_block = prompts.WEAK_TOPICS_BLOCK.format(topics=", ".join(topics))
        topic = topics[0] if topics else self.role
        self._current_topic = topic
        query = f"{self.role}. Topic: {topic}. Candidate's resume projects and skills, job requirements."
        return self._build_prompt(
            prompts.FIRST_QUESTION,
            {"weak_topics_block": weak_block},
            query,
        )

    def next_question_prompt(self) -> tuple[str, str]:
        weak_block = ""
        if self.focus_topics:
            weak_block = prompts.WEAK_TOPICS_BLOCK.format(topics=", ".join(self.focus_topics))
        if self.focus_topics:
            topic = self.focus_topics[self._topic_cursor % len(self.focus_topics)]
            self._topic_cursor += 1
        else:
            topic = self.role
        self._current_topic = topic
        previous = self.history[-1][0] if self.history else ""
        query = f"{self.role}. Topic: {topic}. Interview question about resume and job requirements."
        if previous:
            query += f" Avoid repeating: {_shorten(previous, 160)}"
        return self._build_prompt(
            prompts.NEXT_QUESTION,
            {"history": self._history_text(), "weak_topics_block": weak_block},
            query,
        )

    def follow_up_prompt(self, question: str, answer: str) -> tuple[str, str]:
        shortened_answer = _shorten(answer, _FOLLOW_UP_ANSWER_CHARS)
        query = (
            f"{self.role}. Topic: {self._current_topic}. "
            f"Question: {_shorten(question, 300)} Answer: {_shorten(answer, 600)}"
        )
        return self._build_prompt(
            prompts.FOLLOW_UP,
            {"question": question, "answer": shortened_answer},
            query,
        )

    def remember(self, question: str, answer: str) -> None:
        """Keep the last few turns around so the next question fits the flow."""
        self.history.append((question, answer))

    # -- retrieval and prompt assembly ----------------------------------
    def _build_prompt(
        self, template: str, values: dict, query: str
    ) -> tuple[str, str]:
        system = self._system()
        chunks = self._retrieve_chunks(query)
        budgets: list[int] = []
        for budget in (
            config.CONTEXT_TOKEN_BUDGET,
            config.CONTEXT_TOKEN_BUDGET // 2,
            400,
            config.RETRIEVE_MIN_BUDGET_TOKENS,
            0,
        ):
            token_budget = max(0, int(budget))
            if token_budget not in budgets:
                budgets.append(token_budget)

        prompt = ""
        for budget in budgets:
            context_text, used = rag.format_context(chunks, max_tokens=budget)
            context_block = (
                prompts.CONTEXT_BLOCK.format(context=context_text) if context_text else ""
            )
            prompt = template.format(context_block=context_block, **values)
            if self._fits(system, prompt):
                self.last_retrieved = used
                return system, prompt

        # Extremely unlikely (base prompt alone too long): clip as a last resort.
        self.last_retrieved = []
        max_chars = max(600, config.PROMPT_TOKEN_BUDGET * 3)
        return system, prompt[:max_chars]

    def _retrieve_chunks(self, query: str) -> list[dict]:
        self.last_retrieved = []
        self.last_retrieval_error = None
        if self.profile_id is None or not query.strip():
            return []
        try:
            return rag.retrieve(self.profile_id, query, k=self.retrieve_k)
        except Exception as exc:  # retrieval must never break the interview
            self.last_retrieval_error = str(exc)
            return []

    def _fits(self, system: str, prompt: str) -> bool:
        combined = f"{system}\n{prompt}"
        counter = getattr(self.llm, "count_tokens", None)
        if callable(counter):
            try:
                return counter(combined) <= config.PROMPT_TOKEN_BUDGET
            except Exception:
                pass
        return rag.approx_tokens(combined) <= config.PROMPT_TOKEN_BUDGET

    # -- internals ------------------------------------------------------
    def _system(self) -> str:
        return prompts.INTERVIEWER_SYSTEM.format(role=self.role, difficulty=self.difficulty)

    def _ask(
        self, prompt: str, system: str | None = None, stop_event: Event | None = None
    ) -> str:
        return self.llm.generate(
            prompt,
            system=system or self._system(),
            max_tokens=200,
            stop_event=stop_event,
        )

    def _history_text(self) -> str:
        if not self.history:
            return "(no previous questions)"
        lines: list[str] = []
        for question, answer in self.history[-_HISTORY_TURNS:]:
            lines.append(f"Q: {question}")
            lines.append(f"A: {_shorten(answer, _ANSWER_PREVIEW_CHARS)}")
        return "\n".join(lines)


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def clean_question(text: str) -> str:
    """Remove chatty labels such as 'Question:' or '**Q1:**' from model output."""
    text = text.strip().strip("*").strip()
    text = _LABEL_RE.sub("", text).strip().strip('"').strip()
    return text or _FALLBACK_QUESTION
