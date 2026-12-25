"""The LLM connector: one request/response cycle of the conversation with a model.

`LlmConnector` is the seam between Dandy and an OpenAI-compatible chat
completions endpoint. It owns the conversation's request body and drives the
cycle; the concerns around it are separate modules:

- `request` — filling the request body from the config and the call's arguments.
- `retry` — the validation and empty-completion retry chains and the history
  scaffolding they leave behind.
- `response` — reading the completion: choice extraction, tool-call parsing,
  text-vs-JSON validation, and repairing history the endpoint rejected.

The package path `dandy.infrastructure.llm.connector` stays the import surface
for `LlmService`, `Decision`, and the diligence handlers.
"""

from dandy.infrastructure.llm.connector.core import LlmConnector

__all__ = ['LlmConnector']
