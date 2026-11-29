"""Versioned prompt files (ENG-8). The file name is the version recorded with every result."""
from dataclasses import dataclass
from functools import cache
from pathlib import Path

PROMPT_DIR = Path(__file__).parent


@dataclass(frozen=True)
class Prompt:
    version: str  # e.g. "classify_v1"
    text: str


@cache
def load(name: str) -> Prompt:
    path = PROMPT_DIR / f"{name}.md"
    if not path.is_file():
        raise FileNotFoundError(f"no prompt file {path.name} in {PROMPT_DIR}")
    return Prompt(version=name, text=path.read_text(encoding="utf-8").strip())
