"""Exception hierarchy for the project.

    AIAgentError
    |
    +-- ConfigurationError
    |     +-- MissingSettingError
    |     +-- InvalidSettingError
    |
    +-- ValidationError
    |     +-- UnsupportedFileTypeError
    |     +-- EmptyFileError
    |     +-- TooManyFilesError
    |     +-- UploadTooLargeError
    |
    +-- AccountError
    |     +-- SignInError
    |     +-- TooManyAttemptsError
    |     +-- NotAllowedError
    |     +-- AccountStoreError
    |
    +-- NotFoundError
    |
    +-- ConflictError
    |     +-- IdempotencyConflict
    |
    +-- StorageError
    |     +-- StorageConnectionError
    |     +-- UploadError
    |     +-- DownloadError
    |     |     +-- ObjectNotFoundError
    |     +-- LocalFileNotFoundError      (also a FileNotFoundError)
    |
    +-- ParsingError
    |     +-- PdfNotFoundError            (also a FileNotFoundError)
    |     +-- InvalidPdfError
    |
    +-- LLMError
    |     +-- LLMConfigurationError
    |     +-- LLMTimeoutError
    |     +-- LLMRateLimitError
    |     +-- LLMResponseError
    |
    +-- WorkflowError
    |     +-- ActivityFailedError
    |     +-- TemporalConnectionError
    |     +-- WorkflowExecutionError
    |
    +-- NotificationError
    |     +-- EmailNotConfiguredError
    |     +-- EmailSendError
    |
    +-- VoiceError
          +-- VoiceConfigurationError
          +-- VoiceUnavailableError
          +-- TranscriptionError
          +-- SynthesisError

Catch `AIAgentError` for anything the project raised on purpose; catch a
subtree (`StorageError`) when the handling is the same across a domain.
"""

from shared.exceptions.base import AIAgentError
from shared.exceptions.config import ConfigurationError, InvalidSettingError, MissingSettingError
from shared.exceptions.llm import (
    LLMConfigurationError,
    LLMError,
    LLMRateLimitError,
    LLMResponseError,
    LLMTimeoutError,
)
from shared.exceptions.notification import EmailNotConfiguredError, EmailSendError, NotificationError
from shared.exceptions.parsing import InvalidPdfError, ParsingError, PdfNotFoundError
from shared.exceptions.request import ConflictError, IdempotencyConflict, NotFoundError
from shared.exceptions.storage import (
    DownloadError,
    LocalFileNotFoundError,
    ObjectNotFoundError,
    StorageConnectionError,
    StorageError,
    UploadError,
)
from shared.exceptions.validation import (
    EmptyFileError,
    TooManyFilesError,
    UnsupportedFileTypeError,
    UploadTooLargeError,
    ValidationError,
)
from shared.exceptions.voice import (
    SynthesisError,
    TranscriptionError,
    VoiceConfigurationError,
    VoiceError,
    VoiceUnavailableError,
)
from shared.exceptions.workflow import ActivityFailedError, TemporalConnectionError, WorkflowError, WorkflowExecutionError

__all__ = [
    "ConflictError",
    "IdempotencyConflict",
    "NotFoundError",
    "AIAgentError",
    "ActivityFailedError",
    "ConfigurationError",
    "DownloadError",
    "EmailNotConfiguredError",
    "EmailSendError",
    "EmptyFileError",
    "InvalidPdfError",
    "InvalidSettingError",
    "LLMConfigurationError",
    "LLMError",
    "LLMRateLimitError",
    "LLMResponseError",
    "LLMTimeoutError",
    "LocalFileNotFoundError",
    "MissingSettingError",
    "NotificationError",
    "ObjectNotFoundError",
    "ParsingError",
    "PdfNotFoundError",
    "StorageConnectionError",
    "SynthesisError",
    "StorageError",
    "TooManyFilesError",
    "TranscriptionError",
    "TemporalConnectionError",
    "UnsupportedFileTypeError",
    "UploadError",
    "UploadTooLargeError",
    "ValidationError",
    "VoiceConfigurationError",
    "VoiceError",
    "VoiceUnavailableError",
    "WorkflowError",
    "WorkflowExecutionError",
]
