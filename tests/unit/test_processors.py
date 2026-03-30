"""Unit tests for source-specific context processors."""
from __future__ import annotations

import json

import pytest

from app.context.processors.logs import LogsProcessor
from app.context.processors.code import CodeProcessor
from app.context.processors.document import DocumentProcessor
from app.context.processors.json_proc import JSONProcessor
from app.context.processors.chat import ChatProcessor


_BUDGET = 4096


class TestLogsProcessor:
    def setup_method(self):
        self.processor = LogsProcessor()

    def test_collapses_repeated_lines(self, sample_logs):
        result = self.processor.process(sample_logs, "why login fails", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        # Repeated lines collapsed — the representative appears once, not 3 times
        assert combined.count("Session token validation failed") <= 2

    def test_preserves_error_lines(self, sample_logs):
        result = self.processor.process(sample_logs, "token error", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "TokenExpired" in combined or "token validation" in combined.lower()

    def test_produces_chunks(self, sample_logs):
        result = self.processor.process(sample_logs, "login failure", _BUDGET)
        assert len(result.chunks) > 0

    def test_reduces_token_estimate(self, sample_logs):
        result = self.processor.process(sample_logs, "why login fails", _BUDGET)
        original = result.metadata.get("original_token_estimate", 0)
        compressed = result.metadata.get("compressed_token_estimate", 0)
        assert compressed <= original

    def test_empty_input(self):
        result = self.processor.process("", "query", _BUDGET)
        assert result.chunks == []

    def test_error_lines_ranked_higher(self, sample_logs):
        result = self.processor.process(sample_logs, "login failure", _BUDGET)
        # All chunks scored; error-line chunk should have score >= 0.5
        max_score = max(c.relevance_score for c in result.chunks)
        assert max_score >= 0.5


class TestCodeProcessor:
    def setup_method(self):
        self.processor = CodeProcessor()

    def test_keeps_relevant_function(self, sample_code):
        result = self.processor.process(sample_code, "how does authenticate_user work", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "authenticate_user" in combined

    def test_produces_chunks(self, sample_code):
        result = self.processor.process(sample_code, "authentication", _BUDGET)
        assert len(result.chunks) > 0

    def test_function_chunks_have_ids(self, sample_code):
        result = self.processor.process(sample_code, "password", _BUDGET)
        func_chunks = [c for c in result.chunks if c.chunk_id.startswith("func_")]
        assert len(func_chunks) > 0

    def test_empty_input(self):
        result = self.processor.process("", "query", _BUDGET)
        # Empty input: either no chunks or a flat chunk with empty content
        assert result is not None


class TestDocumentProcessor:
    def setup_method(self):
        self.processor = DocumentProcessor()

    def test_removes_boilerplate_page_numbers(self):
        text = "# Introduction\nThis is important content.\n\nPage 1 of 10\n\n# Conclusion\nEnd."
        result = self.processor.process(text, "introduction", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "Page 1 of 10" not in combined

    def test_splits_by_section(self):
        text = "## Section A\nContent A here.\n\n## Section B\nContent B here."
        result = self.processor.process(text, "content A", _BUDGET)
        assert len(result.chunks) >= 1

    def test_keeps_relevant_sections(self):
        text = "## Authentication\nLogin tokens expire after 24h.\n\n## Billing\nInvoices generated monthly."
        result = self.processor.process(text, "token expiry", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "token" in combined.lower()

    def test_empty_input(self):
        result = self.processor.process("", "query", _BUDGET)
        assert result is not None


class TestJSONProcessor:
    def setup_method(self):
        self.processor = JSONProcessor()

    def test_parses_valid_json(self, sample_json):
        result = self.processor.process(sample_json, "user status", _BUDGET)
        assert len(result.chunks) > 0

    def test_focuses_on_relevant_fields(self, sample_json):
        result = self.processor.process(sample_json, "email status", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "email" in combined.lower() or "status" in combined.lower()

    def test_aggregates_large_array(self):
        data = [{"id": i, "name": f"user{i}", "status": "active"} for i in range(50)]
        text = json.dumps(data)
        result = self.processor.process(text, "user list", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "50" in combined or "count" in combined.lower()

    def test_handles_invalid_json(self):
        result = self.processor.process("not json at all", "query", _BUDGET)
        assert result is not None

    def test_empty_input(self):
        result = self.processor.process("", "query", _BUDGET)
        assert result is not None


class TestChatProcessor:
    def setup_method(self):
        self.processor = ChatProcessor()

    def test_parses_turns(self, sample_chat):
        result = self.processor.process(sample_chat, "login issue", _BUDGET)
        assert len(result.chunks) > 0

    def test_keeps_recent_turns_verbatim(self, sample_chat):
        result = self.processor.process(sample_chat, "iOS update", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "v2.4.2" in combined

    def test_summarizes_long_history(self, sample_chat):
        long_chat = sample_chat * 4  # 32 turns
        result = self.processor.process(long_chat, "login", _BUDGET)
        # Should have a summary chunk
        summary_chunks = [c for c in result.chunks if "summary" in c.chunk_id]
        assert len(summary_chunks) > 0

    def test_short_history_kept_verbatim(self):
        short = "user: Hello\nassistant: Hi there!\nuser: What time is it?"
        result = self.processor.process(short, "time", _BUDGET)
        combined = result.to_context_string(_BUDGET)
        assert "Hello" in combined

    def test_empty_input(self):
        result = self.processor.process("", "query", _BUDGET)
        assert result is not None
