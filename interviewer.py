"""Turns the local LLM into an interviewer: opening, next and follow-up questions."""
from __future__ import annotations

import re
from threading import Event

import config
import prompts
from llm import LLM

_HISTORY_TURNS = 3
_ANSWER_PREVIEW_CHARS = 400
_LABEL_RE = re.compile(r"^[\s*]*(?:question|q)\s*\d*\s*[:.)\-][\s*]*", re.IGNORECASE)
_FALLBACK_QUESTION = "Tell me about a project you are proud of and the hardest part of it."


class Interviewer:
    def __init__(
        self,
        llm: LLM,
        role: str,
        difficulty: str,
        focus_topics: list[str] | None = None,
    ) -> None:
        if difficulty not in config.DIFFICULTIES:
            raise ValueError(f"difficulty must be one of {config.DIFFICULTIES}")
        self.llm = llm
        self.role = role
        self.difficulty = difficulty
        self.focus_topics = list(focus_topics or [])
        self.history: list[tuple[str, str]] = []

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
        return self._system(), prompts.FIRST_QUESTION.format(weak_topics_block=weak_block)

    def next_question_prompt(self) -> tuple[str, str]:
        weak_block = ""
        if self.focus_topics:
            weak_block = prompts.WEAK_TOPICS_BLOCK.format(topics=", ".join(self.focus_topics))
        return self._system(), prompts.NEXT_QUESTION.format(
            history=self._history_text(), weak_topics_block=weak_block
        )

    def follow_up_prompt(self, question: str, answer: str) -> tuple[str, str]:
        return self._system(), prompts.FOLLOW_UP.format(question=question, answer=answer)

    def remember(self, question: str, answer: str) -> None:
        """Keep the last few turns around so the next question fits the flow."""
        self.history.append((question, answer))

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
