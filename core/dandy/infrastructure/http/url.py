from typing import Any
from urllib.parse import urlencode, urlparse, ParseResult, quote


from pydantic import BaseModel


class Url(BaseModel):
    host: str
    port: int = 443
    path_parameters: list[str] | None = None
    query_parameters: dict[str, str] | None = None
    parsed_url: ParseResult = None

    def model_post_init(self, __context: Any, /) -> None:
        self.parsed_url = urlparse(self.host)

    def __str__(self) -> str:
        return self.to_str()

    @property
    def path(self) -> str:
        return self.path_parameters_to_str + self.query_parameters_to_str

    @property
    def is_https(self) -> bool:
        return self.parsed_url.scheme == 'https'

    @property
    def path_parameters_to_str(self) -> str:
        initial_path = self.parsed_url.path.removesuffix('/')

        if self.path_parameters:
            return (
                initial_path
                + '/'
                + '/'.join([quote(parameter, safe='') for parameter in self.path_parameters])
            )

        return ''

    @property
    def query_parameters_to_str(self) -> str:
        if self.query_parameters:
            query = urlencode(self.query_parameters)
            return '?' + query

        return ''

    def to_str(self) -> str:
        if self.parsed_url.scheme and self.parsed_url.scheme not in ('http', 'https'):
            message = f'Unsupported URL scheme "{self.parsed_url.scheme}"; expected http or https.'
            raise ValueError(message)
        return f'{self.parsed_url.scheme}://{self.parsed_url.netloc}:{self.port}{self.path}'
