"""MockMate - terminal mock interview coach (Milestone 1).

Run it with:
    python terminal_app.py

The model is loaded once, then a 5-question mock interview runs in the
terminal. Every graded answer is saved to SQLite.
"""
from __future__ import annotations

import sys
import textwrap

import psutil

import config
import memory
from interviewer import Interviewer
from llm import LLMError, get_llm
from scorer import Scorer, ScoringError


def main() -> int:
    _prepare_console()
    _print_banner()
    memory.init_db()

    print_ram("before model load")
    try:
        llm = get_llm()
    except LLMError as exc:
        print(f"\n[error] {exc}")
        return 1
    print_ram("after model load")
    print(
        f"[model] {llm.model_path.name} | context {config.N_CTX} tokens | "
        f"{config.N_THREADS} CPU threads"
    )

    role = ask("Role you are interviewing for", default=config.DEFAULT_ROLE)
    difficulty = choose_difficulty()

    weak_topics = memory.get_weakest_topics(3)
    if weak_topics:
        print(f"\n[focus] weak topics from earlier sessions: {', '.join(weak_topics)}")

    due_questions = memory.get_due_review_questions(1)
    if due_questions:
        topic = due_questions[0]["topic"] or "general"
        print(f"[review] a low-scoring question is due for another try ({topic})")

    interviewer = Interviewer(llm, role=role, difficulty=difficulty)
    scorer = Scorer(llm)
    session_id = memory.start_session(role=role, difficulty=difficulty)
    results: list[dict] = []
    pending_follow_up: tuple[str, str] | None = None

    try:
        for number in range(1, config.QUESTIONS_PER_SESSION + 1):
            print(f"\n{'-' * 70}")
            print(f"Question {number}/{config.QUESTIONS_PER_SESSION}")
            print(f"{'-' * 70}")

            review_of: int | None = None
            is_follow_up = False

            if number == 1 and due_questions:
                item = due_questions[0]
                question = item["question"]
                review_of = int(item["id"])
                print("(Revisiting a question you scored low on before.)")
            elif pending_follow_up is not None:
                previous_question, previous_answer = pending_follow_up
                question = interviewer.follow_up(previous_question, previous_answer)
                is_follow_up = True
            elif number == 1:
                question = interviewer.first_question(weak_topics)
            else:
                question = interviewer.next_question()

            print()
            print(textwrap.fill(question, width=88))
            answer = read_answer()
            if not answer:
                print("  (skipped)")
                interviewer.remember(question, "(no answer)")
                pending_follow_up = None
                continue

            print("\n  Grading your answer, this can take a few seconds...")
            try:
                result = scorer.score(
                    role=role, difficulty=difficulty, question=question, answer=answer
                )
            except (ScoringError, LLMError) as exc:
                print(f"  [error] {exc}")
                interviewer.remember(question, answer)
                pending_follow_up = None
                continue

            print_feedback(result)
            memory.save_exchange(
                session_id=session_id,
                question=question,
                answer=answer,
                result=result,
                is_follow_up=is_follow_up,
                review_of=review_of,
            )
            interviewer.remember(question, answer)
            results.append(result)

            short_answer = len(answer.split()) < config.FOLLOW_UP_MIN_WORDS
            pending_follow_up = (question, answer) if short_answer and not is_follow_up else None
            if pending_follow_up is not None:
                print("\n  (Short answer - expect a follow-up next.)")
    except KeyboardInterrupt:
        print("\n\n[interrupted] keeping the answers graded so far...")
    finally:
        average = sum(r["score"] for r in results) / len(results) if results else None
        memory.finish_session(session_id, average)

    print_summary(session_id, results)
    print_ram("at exit")
    print(f"\nSaved to {config.DB_PATH}. Run again to keep training.")
    return 0


# --- terminal helpers ---------------------------------------------------

def _prepare_console() -> None:
    """Never crash on characters the Windows console cannot display."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, OSError):
            pass


def _print_banner() -> None:
    print("=" * 70)
    print("MockMate - offline mock interview coach (terminal edition)")
    print("=" * 70)


def print_ram(label: str) -> None:
    process_gb = psutil.Process().memory_info().rss / (1024 ** 3)
    virtual = psutil.virtual_memory()
    print(
        f"[RAM] {label}: MockMate {process_gb:.2f} GB | "
        f"system {virtual.used / 1024 ** 3:.1f}/{virtual.total / 1024 ** 3:.1f} GB"
    )


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        raise SystemExit(0) from None
    return value or default


def choose_difficulty() -> str:
    options = ", ".join(config.DIFFICULTIES)
    while True:
        value = ask(f"Difficulty ({options})", default="medium").lower()
        if value in config.DIFFICULTIES:
            return value
        print(f"  Please choose one of: {options}")


def read_answer() -> str:
    print("Your answer (empty line to finish, or empty line right away to skip):")
    lines: list[str] = []
    while True:
        try:
            line = input("> " if not lines else "  ")
        except EOFError:
            break
        if not line.strip():
            break
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def print_feedback(result: dict) -> None:
    print(f"\n  Score: {result['score']}/10")
    print("  Strengths:")
    for item in result["strengths"]:
        print(textwrap.fill(f"- {item}", width=86, initial_indent="    ", subsequent_indent="      "))
    print("  Improvements:")
    for item in result["improvements"]:
        print(textwrap.fill(f"- {item}", width=86, initial_indent="    ", subsequent_indent="      "))
    print("  Model answer:")
    print(textwrap.fill(result["model_answer"], width=86, initial_indent="    ", subsequent_indent="    "))
    if result["topics"]:
        print(f"  Topics: {', '.join(result['topics'])}")


def print_summary(session_id: int, results: list[dict]) -> None:
    print(f"\n{'=' * 70}")
    print("Session summary")
    print("=" * 70)
    if not results:
        print("  No answers were graded this session.")
        return

    average = sum(r["score"] for r in results) / len(results)
    best = max(r["score"] for r in results)
    worst = min(r["score"] for r in results)
    print(f"  Answers graded : {len(results)}")
    print(f"  Average score  : {average:.1f}/10  (best {best}, weakest {worst})")

    stats = memory.session_stats(session_id)
    if stats["topics"]:
        topics = ", ".join(f"{name} ({score:.1f})" for name, score in stats["topics"])
        print(f"  Topics covered : {topics}")

    weak_topics = memory.get_weakest_topics(3)
    if weak_topics:
        print(f"\n  Next session will focus on: {', '.join(weak_topics)}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCancelled.")
        raise SystemExit(130) from None
