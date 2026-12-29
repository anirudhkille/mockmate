"""Extract structured facts from a resume with the local LLM (grammar JSON mode)."""
from __future__ import annotations

import json
import re
from threading import Event

import config
import prompts
from llm import LLM

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_REQUIRED_KEYS = ("skills", "projects", "companies", "years_experience")


class ResumeParseError(RuntimeError):
    """The model could not produce usable structured resume JSON."""


def extract_resume_facts(
    llm: LLM, resume_text: str, stop_event: Event | None = None
) -> dict:
    """Return {skills, projects, companies, years_experience} validated."""
    text = (resume_text or "").strip()
    if not text:
        raise ResumeParseError(
            "There is no resume text to analyse. Upload a resume on the Profile screen first."
        )
    resume = text[: config.RESUME_MAX_CHARS]
    base_prompt = prompts.RESUME_EXTRACTION.format(resume=resume)
    prompt = base_prompt
    for _attempt in range(2):
        raw = llm.generate(
            prompt,
            system=prompts.RESUME_EXTRACTION_SYSTEM,
            json_mode=True,
            max_tokens=config.MAX_TOKENS,
            temperature=config.SCORER_TEMPERATURE,
            stop_event=stop_event,
        )
        facts = parse_resume_facts(raw)
        if facts is not None:
            return facts
        if stop_event is not None and stop_event.is_set():
            break
        prompt = base_prompt + "\n\n" + prompts.RESUME_RETRY.format(raw=raw)
    raise ResumeParseError(
        "The model could not extract valid resume facts. You can fill the fields in manually."
    )


def parse_resume_facts(text: str) -> dict | None:
    """Validate and normalise the model's JSON reply, or return None."""
    data = _extract_json(text)
    if data is None:
        return None
    if not any(key in data for key in _REQUIRED_KEYS):
        return None

    years = _parse_years(data.get("years_experience"))
    if years is None:
        return None

    return {
        "skills": _string_list(data.get("skills"), limit=30),
        "projects": _string_list(data.get("projects"), limit=20),
        "companies": _string_list(data.get("companies"), limit=20),
        "years_experience": years,
    }


def _parse_years(value) -> float | None:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return round(max(0.0, min(60.0, number)), 1)


def _string_list(value, *, limit: int) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = value
    else:
        items = []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            parts = [
                str(item.get(key)).strip()
                for key in ("name", "title", "description", "role")
                if item.get(key)
            ]
            text = ": ".join(parts[:2])
        else:
            text = " ".join(str(item).split())
        text = text.strip().strip("-•*").strip()
        if not text:
            continue
        if len(text) > 240:
            text = text[:237].rstrip() + "..."
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def _extract_json(text: str) -> dict | None:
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
