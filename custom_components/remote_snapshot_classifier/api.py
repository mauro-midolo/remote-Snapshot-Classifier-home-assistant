"""Client for an OpenAI-compatible chat completions API (NVIDIA build.nvidia.com)."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

# Reasoning can take a while on a busy free endpoint.
REQUEST_TIMEOUT = 180
MAX_TOKENS_REASONING = 8192
MAX_TOKENS = 1024


class ApiError(Exception):
    """The API request failed."""


class ApiAuthError(ApiError):
    """The API key is invalid or not allowed to use the model."""


class ApiModelNotFoundError(ApiError):
    """The model does not exist at this endpoint."""


class ApiRateLimitError(ApiError):
    """Too many requests."""


class ApiTokensExhaustedError(ApiError):
    """The model reached max_tokens (usually while reasoning) without an answer."""


class ApiClient:
    """Send chat completion requests."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        base_url: str,
        model: str,
        reasoning: bool,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.reasoning = reasoning

    async def async_chat(
        self,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        reasoning: bool | None = None,
    ) -> str:
        """Return the text answer of the model. Raises ApiError.

        ``reasoning`` overrides the client setting for this request.
        """
        if reasoning is None:
            reasoning = self.reasoning
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens or (MAX_TOKENS_REASONING if reasoning else MAX_TOKENS),
            "temperature": 0.6 if reasoning else 0.0,
            "top_p": 0.95 if reasoning else 1.0,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": reasoning},
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        try:
            async with self._session.post(
                self._url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                if response.status >= 400:
                    await self._raise_for_status(response)
                data = await response.json(content_type=None)
        except TimeoutError as err:
            raise ApiError(f"No answer from {self._url} within {REQUEST_TIMEOUT} s") from err
        except (aiohttp.ClientError, ValueError) as err:
            raise ApiError(f"Request to {self._url} failed: {err}") from err
        return self._content(data)

    async def async_validate(self) -> None:
        """Check the API key and the model with a tiny text request."""
        await self.async_chat(
            [
                {"role": "system", "content": "/no_think"},
                {"role": "user", "content": "Reply with the word OK."},
            ],
            max_tokens=MAX_TOKENS,
        )

    @staticmethod
    async def _raise_for_status(response: aiohttp.ClientResponse) -> None:
        try:
            body = (await response.text())[:300]
        except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError):
            body = ""
        message = f"HTTP {response.status}: {body}".strip()
        if response.status in (401, 403):
            raise ApiAuthError(message)
        if response.status == 404:
            raise ApiModelNotFoundError(message)
        if response.status == 429:
            raise ApiRateLimitError(message)
        raise ApiError(message)

    @staticmethod
    def _content(data: Any) -> str:
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as err:
            raise ApiError(f"Unexpected API response: {str(data)[:300]}") from err
        content = message.get("content")
        if isinstance(content, list):  # content parts
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        if choice.get("finish_reason") == "length" or (not content and reasoning):
            # A cut answer (or one still inside <think>) cannot be used.
            raise ApiTokensExhaustedError(
                "The model used all its tokens (while reasoning) and gave no complete answer"
            )
        if not content:
            raise ApiError("The model gave an empty answer")
        _LOGGER.debug("Model answer: %s", content)
        return str(content)
