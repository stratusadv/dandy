import json
from typing import Any, Self

import requests

from dandy.domain.intel.intel import BaseIntel
from dandy.infrastructure.http.session import _get_http_session
from dandy.infrastructure.http.streaming import assemble_streamed_completion_body
from dandy.infrastructure.http.timeout import get_connection_timeout
from dandy.infrastructure.http.url import Url
from dandy.shared.cancellation import check_cancelled

_STREAM_LINE_CHUNK_SIZE = 8192


class HttpResponseIntel(BaseIntel):
    status_code: int
    reason: str | None = None
    text: str | None = None
    json_data: dict | list | None = None

    @classmethod
    def from_requests_response(cls, requests_response: requests.Response) -> Self:
        try:
            json_data = requests_response.json()
        except ValueError:
            json_data = {}

        return cls(
            status_code=requests_response.status_code,
            reason=requests_response.reason,
            text=requests_response.text,
            json_data=json_data,
        )

    @property
    def json_str(self) -> str | None:
        if self.text is not None:
            return self.text

        if self.json_data is not None:
            return json.dumps(self.json_data)

        return None


class HttpRequestIntel(BaseIntel):
    method: str
    url: str | Url
    params: dict | None = None
    headers: dict | None = None
    cookies: dict | None = None
    data: dict | None = None
    files: dict | None = None
    json_data: dict | list | None = None
    bearer_token: str | None = None
    stream: bool = False
    allow_redirects: bool = False

    def __repr__(self) -> str:
        redacted_token = '<redacted>' if self.bearer_token is not None else None
        return (
            f'HttpRequestIntel(method={self.method!r}, url={self.url!r}, '
            f'stream={self.stream!r}, bearer_token={redacted_token!r})'
        )

    @property
    def json_str(self) -> str:
        return json.dumps(self.json_data)

    def model_post_init(self, __context: Any, /) -> None:
        self.generate_headers()

    def as_requests_request(self) -> requests.Request:
        url = self.url.to_str() if isinstance(self.url, Url) else self.url

        return requests.Request(
            method=self.method,
            url=url,
            params=self.params,
            headers=self.headers,
            cookies=self.cookies,
            data=self.data,
            files=self.files,
            json=self.json_data,
        )

    def to_http_response_intel(self) -> HttpResponseIntel:
        url = self.url.to_str() if isinstance(self.url, Url) else self.url

        check_cancelled()

        if self.stream:
            return self._to_streamed_http_response_intel(url)

        response = _get_http_session().request(
            **self._requests_kwargs(url), timeout=get_connection_timeout()
        )

        try:
            return HttpResponseIntel.from_requests_response(response)
        finally:
            response.close()

    def _requests_kwargs(self, url: str) -> dict:
        return {
            'method': self.method,
            'url': url,
            'params': self.params,
            'headers': self.headers,
            'cookies': self.cookies,
            'data': self.data,
            'files': self.files,
            'json': self.json_data,
            'allow_redirects': self.allow_redirects,
        }

    def _to_streamed_http_response_intel(self, url: str) -> HttpResponseIntel:
        response = _get_http_session().request(
            **self._requests_kwargs(url), stream=True, timeout=get_connection_timeout()
        )

        try:
            if not response.ok:
                return HttpResponseIntel.from_requests_response(response)

            json_data = assemble_streamed_completion_body(
                response.iter_lines(chunk_size=_STREAM_LINE_CHUNK_SIZE)
            )
        finally:
            response.close()

        return HttpResponseIntel(
            status_code=response.status_code, reason=response.reason, json_data=json_data
        )

    def generate_headers(self) -> None:
        if self.bearer_token is not None:
            if self.headers is None:
                self.headers = {}

            self.headers['Authorization'] = f'Bearer {self.bearer_token}'
