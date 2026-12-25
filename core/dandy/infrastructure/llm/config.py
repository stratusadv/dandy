from typing import Any
from urllib.parse import urlparse

from dandy.domain.request.options import LlmOptions
from dandy.domain.request.request import LlmRequestBody
from dandy.infrastructure.http.intel import HttpRequestIntel, HttpResponseIntel
from dandy.infrastructure.http.url import Url
from dandy.shared.exceptions import DandyError
from dandy.shared.hashing import HashMixin
from dandy.shared.settings import settings
from dandy.shared.settings.load import get_settings_module_name

_DEFAULT_TRANSFER_KEYS = ['HOST', 'PORT', 'API_KEY']

_CONFIGS_NAME = 'LLM_CONFIGS'


class LlmConfig(HashMixin):
    def __init__(self, name: str) -> None:
        self.name: str = name

        settings_configs = getattr(settings, _CONFIGS_NAME)
        settings_module_name = get_settings_module_name()

        if not isinstance(settings_configs, dict) or not settings_configs:
            message = (
                f'Your "{_CONFIGS_NAME}" in your "{settings_module_name}" '
                'module is configured incorrectly.'
            )
            raise DandyError(message)

        if 'DEFAULT' not in settings_configs:
            message = (
                f'You need a "DEFAULT" in your "{_CONFIGS_NAME}" '
                f'in your "{settings_module_name}" module.'
            )
            raise DandyError(message)

        config = settings_configs.get(name)

        if config is None:
            message = (
                f'The "{name}" in "{_CONFIGS_NAME}" in your '
                f'"{settings_module_name}" module is not configured.'
            )
            raise DandyError(message)

        if not isinstance(config, dict):
            message = (
                f'the "{_CONFIGS_NAME}" in the "{settings_module_name}" '
                'module are configured incorrectly.'
            )
            raise DandyError(message)

        for key in _DEFAULT_TRANSFER_KEYS:
            if key in config and not config[key]:
                message = (
                    f'The "{key}" in "{_CONFIGS_NAME}.{name}" in your '
                    f'"{settings_module_name}" cannot be empty.'
                )
                raise DandyError(message)

            config[key] = config[key] if config.get(key) else settings_configs['DEFAULT'][key]

        if config.get('CONTEXT_SIZE') is None:
            config['CONTEXT_SIZE'] = (settings_configs['DEFAULT'] or {}).get('CONTEXT_SIZE')

        if config.get('PROMPT_CACHE_KEY') is None:
            config['PROMPT_CACHE_KEY'] = (settings_configs['DEFAULT'] or {}).get('PROMPT_CACHE_KEY')

        self._settings_values: dict[str, object] = {
            key.lower(): value for key, value in config.items()
        }

        self.http_request_intel: HttpRequestIntel = HttpRequestIntel(
            method='POST',
            url=Url(
                host=self.get_settings_value('host', required=True),
                port=self.get_settings_value('port', required=True),
                path_parameters=self.get_settings_value('path_parameters'),
                query_parameters=self.get_settings_value('query_parameters'),
            ),
            headers=self.get_settings_value('headers') or {},
            bearer_token=self.get_settings_value('api_key')
            or self.get_settings_value('bearer_token'),
        )

        self.model: str = self.get_settings_value('model', required=True)

        context_size_value = self.get_settings_value('context_size')

        try:
            self.context_size: int = int(context_size_value) if context_size_value else 0
        except (TypeError, ValueError):
            self.context_size = 0

        self.prompt_retry_count: int = self._settings_values.get('prompt_retry_count', 2)

        self.prompt_cache_key: str | None = self.get_settings_value('prompt_cache_key')

        self.options: LlmOptions = LlmOptions()

        self._set_options_from_config()

        self.http_request_intel.url.path_parameters = ['v1', 'chat', 'completions']

    def hash_state(self) -> Any:
        """The state the hash levels digest, with the api key deliberately excluded.

        Dynamic seam: options is a pydantic model that accepts extra fields, so
        the state dict's value types are open-ended.
        """
        # upstream-documented risk, verified against cache/flight dumps: hashing
        # the api key lets it leak into cache keys, digests, and logs, so it is
        # deliberately left out of the hash.
        return {
            'name': self.name,
            'model': self.model,
            'host': self.http_request_intel.url.host,
            'port': self.http_request_intel.url.port,
            'context_size': self.context_size,
            'prompt_retry_count': self.prompt_retry_count,
            'prompt_cache_key': self.prompt_cache_key,
            'options': self.options,
        }

    def generate_request_body(self) -> LlmRequestBody:
        request_body_kwargs = self.options.model_dump(exclude_none=True)

        if self.prompt_cache_key is not None:
            request_body_kwargs['prompt_cache_key'] = self.prompt_cache_key

        return LlmRequestBody(
            model=self.model, **request_body_kwargs, stream=settings.LLM_STREAM_RESPONSES
        )

    @staticmethod
    def get_response_content(response_intel: HttpResponseIntel) -> str:
        return response_intel.json_data['choices'][0]['message']['content']

    def get_settings_value(self, key: str, required: bool = False) -> Any:
        # Dynamic seam: a settings entry is any value the user wrote in LLM_CONFIGS
        # (strings, ports, dicts, ints), keyed by name.
        value = self._settings_values.get(key)

        if required and value is None:
            message = (
                f'The "{key.upper()}" was not found in your settings '
                f'and is required by "{self.__class__.__name__}".'
            )
            raise DandyError(message)

        return value

    @property
    def host(self) -> str:
        return self.http_request_intel.url.host

    @host.setter
    def host(self, value: str) -> None:
        self.http_request_intel.url.host = value
        self.http_request_intel.url.parsed_url = urlparse(value)

    @property
    def port(self) -> int:
        return self.http_request_intel.url.port

    @port.setter
    def port(self, value: int) -> None:
        self.http_request_intel.url.port = value

    @property
    def api_key(self) -> str | None:
        return self.http_request_intel.bearer_token

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.http_request_intel.bearer_token = value
        self.http_request_intel.generate_headers()

    def reset(self) -> None:
        self.http_request_intel.json_data = None
        self._set_options_from_config()

    def _set_options_from_config(self) -> None:
        options = self._settings_values.get('options', None)

        if isinstance(options, dict):
            self.options = LlmOptions(**options)
