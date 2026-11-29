import json
from typing import Any, Self

import requests

from dandy.shared.cancellation import stop_signal
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError
from dandy.infrastructure.http.streaming import assemble_streamed_completion_body
from dandy.infrastructure.http.timeout import get_connection_timeout
from dandy.infrastructure.http.url import Url
from dandy.domain.intel.intel import BaseIntel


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
        return self.text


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

    @property
    def json_str(self) -> str:
        return json.dumps(self.json_data)

    def model_post_init(self, __context: Any, /) -> None:
        self.generate_headers()

    def as_requests_request(self) -> requests.Request:
        if isinstance(self.url, Url):
            self.url = self.url.to_str()

        return requests.Request(
            method=self.method,
            url=self.url,
            params=self.params,
            headers=self.headers,
            cookies=self.cookies,
            data=self.data,
            files=self.files,
            json=self.json_data,
        )

    def to_http_response_intel(self) -> HttpResponseIntel:
        url = self.url.to_str() if isinstance(self.url, Url) else self.url

        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        if self.stream:
            return self._to_streamed_http_response_intel(url)

        response = requests.request(**self._requests_kwargs(url), timeout=get_connection_timeout())

        return HttpResponseIntel.from_requests_response(response)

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
        }

    def _to_streamed_http_response_intel(self, url: str) -> HttpResponseIntel:
        response = requests.request(
            **self._requests_kwargs(url), stream=True, timeout=get_connection_timeout()
        )

        try:
            if not response.ok:
                return HttpResponseIntel.from_requests_response(response)

            json_data = assemble_streamed_completion_body(response.iter_lines())
        finally:
            response.close()

        return HttpResponseIntel(
            status_code=response.status_code,
            reason=response.reason,
            text=json.dumps(json_data),
            json_data=json_data,
        )

    def generate_headers(self) -> None:
        if self.bearer_token is not None:
            if self.headers is None:
                self.headers = {}

            self.headers['Authorization'] = f'Bearer {self.bearer_token}'
