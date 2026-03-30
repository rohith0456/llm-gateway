"""Task and source type classifier."""
from __future__ import annotations

import re
from app.models.request import TaskType, SourceType


# Keyword → task heuristics
_TASK_PATTERNS: list[tuple[re.Pattern, TaskType]] = [
    (re.compile(r"\b(debug|error|exception|traceback|stack trace|why.*(fail|crash|broke))\b", re.I), "debug"),
    (re.compile(r"\b(summar(ize|y)|tldr|brief|overview)\b", re.I), "summarize"),
    (re.compile(r"\b(compar(e|ison)|vs\.?|difference between|pros and cons)\b", re.I), "compare"),
    (re.compile(r"\b(write|implement|refactor|fix|optimize).*(code|function|class|method|script)\b", re.I), "code"),
    (re.compile(r"\b(extract|find|list|enumerate|what are|identify)\b", re.I), "extract"),
    (re.compile(r"\b(chat|talk|discuss|tell me|explain)\b", re.I), "chat"),
    (re.compile(r"\b(what|who|where|when|how|why|which)\b", re.I), "qa"),
]

_SOURCE_PATTERNS: list[tuple[re.Pattern, SourceType]] = [
    (re.compile(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}|\[ERROR\]|\[INFO\]|\[WARN\]|ERROR:|WARN:|INFO:|DEBUG:)", re.I), "logs"),
    (re.compile(r"(def |class |import |from .* import|function |const |let |var |public |private )", ), "code"),
    (re.compile(r"^\s*[\[{]", re.M), "json"),
    (re.compile(r"^(user|human|assistant|ai):\s+", re.I | re.M), "chat"),
    (re.compile(r"(Abstract|Introduction|Conclusion|References|\bSection\b|\bFigure\b)", re.I), "document"),
]


def classify_task(query: str, hint: TaskType | None = None) -> TaskType:
    if hint and hint != "general":
        return hint
    for pattern, task in _TASK_PATTERNS:
        if pattern.search(query):
            return task
    return "general"


def classify_source(context: str, hint: SourceType | None = None) -> SourceType:
    if hint and hint != "mixed":
        return hint
    if not context.strip():
        return "mixed"
    scores: dict[SourceType, int] = {}
    for pattern, src in _SOURCE_PATTERNS:
        matches = len(pattern.findall(context[:5000]))
        scores[src] = scores.get(src, 0) + matches
    if not scores:
        return "mixed"
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 2 else "mixed"
