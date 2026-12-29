"""Small wrapper around llama-cpp-python.

The model is slow to load, so `get_llm()` caches one instance for the whole
process. Use `generate()` for normal replies and `stream()` when you want
tokens printed as they arrive.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from threading import Event
from typing import Any, Iterator

from llama_cpp import Llama

import config


class LLMError(RuntimeError):
    """A friendly error for anything that goes wrong with the local model."""


class LLM:
    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        n_ctx: int | None = None,
        n_threads: int | None = None,
        temperature: float | None = None,
    ) -> None:
        path = Path(model_path or config.MODEL_PATH)
        if not path.is_file():
            raise LLMError(
                f"Model file not found: {path}\n"
                "Download a GGUF model into the models/ folder (see README.md) "
                "or set the MOCKMATE_MODEL environment variable to its path."
            )
        self.model_path = path
        self.n_ctx = n_ctx or config.N_CTX
        self.n_threads = n_threads or config.N_THREADS
        self.temperature = config.TEMPERATURE if temperature is None else temperature
        try:
            self._llama = Llama(
                model_path=str(path),
                n_ctx=self.n_ctx,
                n_threads=self.n_threads,
                n_batch=config.N_BATCH,
                n_gpu_layers=config.N_GPU_LAYERS,
                verbose=False,
            )
        except Exception as exc:  # llama.cpp can raise many different types
            raise LLMError(f"Could not load the model at {path}: {exc}") from exc

    def count_tokens(self, text: str) -> int:
        """Count prompt tokens with llama.cpp, with a conservative fallback."""
        if not text:
            return 0
        try:
            tokens = self._llama.tokenize(text, add_bos=False, special=False)
            return len(tokens)
        except Exception:
            try:
                tokens = self._llama.tokenize(
                    text.encode("utf-8"), add_bos=False, special=False
                )
                return len(tokens)
            except Exception:
                return max(1, (len(text) + 2) // 3)

    def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
        stop_event: Event | None = None,
    ) -> str:
        """Return the model's reply to one prompt as a string.

        When `stop_event` is given, generation streams internally and stops
        between tokens as soon as the event is set.
        """
        if stop_event is not None:
            chunks = self.stream(
                prompt,
                system=system,
                json_mode=json_mode,
                max_tokens=max_tokens,
                temperature=temperature,
                stop_event=stop_event,
            )
            return "".join(chunks).strip()
        options: dict[str, Any] = {
            "messages": self._messages(prompt, system),
            "max_tokens": max_tokens or config.MAX_TOKENS,
            "temperature": self.temperature if temperature is None else temperature,
            "top_p": config.TOP_P,
        }
        if json_mode:
            # llama.cpp grammar mode: the reply is forced to be valid JSON.
            options["response_format"] = {"type": "json_object"}
        return self._complete(options)

    def stream(
        self,
        prompt: str,
        *,
        system: str | None = None,
        json_mode: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
        stop_event: Event | None = None,
    ) -> Iterator[str]:
        """Yield the reply in chunks, for printing as it is generated."""
        options: dict[str, Any] = {
            "messages": self._messages(prompt, system),
            "max_tokens": max_tokens or config.MAX_TOKENS,
            "temperature": self.temperature if temperature is None else temperature,
            "top_p": config.TOP_P,
            "stream": True,
        }
        if json_mode:
            options["response_format"] = {"type": "json_object"}
        try:
            started = time.perf_counter()
            produced = 0
            first_token_at = 0.0
            chunks = self._llama.create_chat_completion(**options)
            try:
                for chunk in chunks:
                    if stop_event is not None and stop_event.is_set():
                        break
                    text = chunk["choices"][0]["delta"].get("content")
                    if text:
                        if not produced:
                            first_token_at = time.perf_counter() - started
                        produced += 1
                        yield text
            finally:
                # Closing the stream tells llama.cpp to stop generating.
                close = getattr(chunks, "close", None)
                if callable(close):
                    close()
                elapsed = time.perf_counter() - started
                if produced and elapsed > 0:
                    print(
                        f"[llm] {produced} tokens in {elapsed:.1f}s "
                        f"({produced / elapsed:.1f} tok/s, "
                        f"first token after {first_token_at:.1f}s)",
                        file=sys.stderr,
                    )
        except Exception as exc:
            raise LLMError(f"The model failed while generating: {exc}") from exc

    def _complete(self, options: dict[str, Any]) -> str:
        try:
            response = self._llama.create_chat_completion(**options)
        except Exception as exc:
            raise LLMError(f"The model failed while generating: {exc}") from exc
        return response["choices"][0]["message"]["content"].strip()

    @staticmethod
    def _messages(prompt: str, system: str | None) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return messages


_llm: LLM | None = None


def get_llm() -> LLM:
    """Load the model once and reuse it (loading takes a while)."""
    global _llm
    if _llm is None:
        _llm = LLM()
    return _llm
