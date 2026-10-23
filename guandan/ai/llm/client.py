"""Compatibility import for existing DeepSeek clients and saved profiles."""
from .transport import (
    ChatCompletionsClient, LLMClientError, LLMAuthError,
    LLMRateLimitError, LLMTimeoutError, LLMIncompleteError, LLMNetworkError,
)

DeepSeekAPIClient = ChatCompletionsClient
