from app.context.processors.logs import LogsProcessor
from app.context.processors.code import CodeProcessor
from app.context.processors.document import DocumentProcessor
from app.context.processors.json_proc import JSONProcessor
from app.context.processors.chat import ChatProcessor
from app.context.processors.base import BaseProcessor, ProcessorResult, ProcessedChunk

_PROCESSOR_MAP = {
    "logs": LogsProcessor,
    "code": CodeProcessor,
    "document": DocumentProcessor,
    "json": JSONProcessor,
    "chat": ChatProcessor,
}


def get_processor(source_type: str) -> BaseProcessor:
    cls = _PROCESSOR_MAP.get(source_type, DocumentProcessor)
    return cls()
