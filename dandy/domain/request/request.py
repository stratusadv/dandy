import copy
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from dandy.domain.message.history import MessageHistory
from dandy.domain.tokens.estimate import get_estimated_token_count_for_string
from dandy.shared.hashing import HashMixin, dump_model


def _default_response_format() -> dict:
    return {
        'type': 'json_schema',
        'json_schema': {'name': 'response_data', 'strict': True, 'schema': ...},
    }


class LlmRequestBody(HashMixin, BaseModel):
    model: str
    messages: MessageHistory = Field(default_factory=MessageHistory)
    stream: bool = False
    tools: list[dict] | None = None
    tool_choice: str | dict | None = None
    prompt_cache_key: str | None = None

    response_format: dict | None = Field(default_factory=_default_response_format)

    _schema_token_count_cache: tuple[Any, int] | None = PrivateAttr(default=None)

    model_config = ConfigDict(extra='allow')

    def hash_state(self) -> Any:
        return dump_model(super().model_dump)

    @property
    def estimated_token_count(self) -> int:
        response_format_token_count = 0

        if self.response_format is not None:
            schema = self.response_format['json_schema']['schema']
            cached = self._schema_token_count_cache

            if cached is not None and cached[0] == schema:
                response_format_token_count = cached[1]
            else:
                response_format_token_count = get_estimated_token_count_for_string(str(schema))
                self._schema_token_count_cache = (
                    copy.deepcopy(schema),
                    response_format_token_count,
                )

        return self.messages.estimated_token_count + response_format_token_count

    @property
    def json_schema(self) -> dict | None:
        if self.response_format is None:
            return None

        return self.response_format['json_schema']['schema']

    @json_schema.setter
    def json_schema(self, json_schema: dict) -> None:
        if self.response_format is not None:
            self.response_format['json_schema']['schema'] = json_schema
            self._schema_token_count_cache = None

    def reset_response_format(self) -> None:
        self.response_format = _default_response_format()
        self._schema_token_count_cache = None

    def model_dump(self, *args, **kwargs) -> dict:
        caller_exclude = kwargs.get('exclude')
        exclude_messages = False

        if caller_exclude is None:
            dump_exclude: Any = {'messages'}
        elif isinstance(caller_exclude, set):
            exclude_messages = 'messages' in caller_exclude
            dump_exclude = caller_exclude | {'messages'}
        elif isinstance(caller_exclude, dict):
            exclude_messages = caller_exclude.get('messages') is True
            dump_exclude = {**caller_exclude, 'messages': True}
        else:
            exclude_messages = 'messages' in caller_exclude
            dump_exclude = {*caller_exclude, 'messages'}

        kwargs['exclude'] = dump_exclude
        kwargs.setdefault('exclude_none', True)
        model_dict = super().model_dump(*args, **kwargs)

        if not exclude_messages:
            model_dict['messages'] = [message.model_dump() for message in self.messages.messages]

        return model_dict

    def reset_messages(self) -> None:
        self.messages = MessageHistory()

    def to_dict(self) -> dict:
        model_dict = self.model_dump()

        formated_messages = []

        for message in model_dict['messages']:
            for content in message['content']:
                if content['type'] == 'text':
                    formated_messages.append({'role': message['role'], 'content': content['text']})
                elif content['type'] == 'image_url':
                    formated_messages.append(
                        {
                            'role': message['role'],
                            'content': content['image_url']['url'].split(';base64,', 1)[1],
                        }
                    )

        model_dict['messages'] = formated_messages

        return model_dict
