import base64
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pydantic import BaseModel

from dandy.domain.request.request import LlmRequestBody
from dandy.infrastructure.llm.config import LlmConfig
from dandy.shared.files import get_file_path_or_exception
from dandy.shared.media import get_image_mime_type_from_base64_string


class TestRequest(TestCase):
    def test_config_request_body(self):
        request_body = LlmConfig('DEFAULT').generate_request_body()

        with open(
            get_file_path_or_exception(
                Path('assets', 'images', 'vision_test_people_and_animal.jpg')
            ),
            'rb',
        ) as img:
            test_image_bytes = base64.b64encode(img.read())
            test_image_string = test_image_bytes.decode('utf-8')

        request_body.messages.add_message(
            role='system',
            text='You are a helpful assistant.',
            image_base64_strings=[test_image_string],
        )

        self.assertEqual(request_body.messages[0].content[0].type, 'text')
        self.assertEqual(request_body.messages[0].content[0].text, 'You are a helpful assistant.')

        self.assertEqual(request_body.messages[0].content[1].type, 'image_url')
        self.assertEqual(
            request_body.messages[0].content[1].image_url.url,
            f'data:{get_image_mime_type_from_base64_string(test_image_string)};base64,{test_image_string}',
        )

        request_body_dict = request_body.to_dict()

        self.assertEqual(type(request_body_dict), dict)

    def test_response_format_default_is_not_shared_across_instances(self):
        first = LlmRequestBody(model='test-model')
        second = LlmRequestBody(model='test-model')

        self.assertIsNot(first.response_format, second.response_format)
        first.json_schema = {'type': 'object'}
        self.assertEqual(second.json_schema, ...)

    def test_json_schema_returns_none_when_response_format_is_none(self):
        request_body = LlmRequestBody(model='test-model')
        request_body.response_format = None

        self.assertIsNone(request_body.json_schema)

        request_body.reset_response_format()
        request_body.json_schema = {'type': 'object'}
        self.assertEqual(request_body.json_schema, {'type': 'object'})

    def test_model_dump_skips_double_message_serialization_and_respects_exclude(self):
        request_body = LlmRequestBody(model='test-model')
        request_body.messages.add_message(role='user', text='hello')

        seen_excludes = []
        original_dump = BaseModel.model_dump

        def _spy_dump(self_model, *args, **kwargs):
            if self_model is request_body:
                seen_excludes.append(kwargs.get('exclude'))
            return original_dump(self_model, *args, **kwargs)

        with patch.object(BaseModel, 'model_dump', _spy_dump):
            dumped = request_body.model_dump()
            dumped_without_messages = request_body.model_dump(exclude={'messages'})

        self.assertIn('messages', dumped)
        self.assertEqual(len(dumped['messages']), 1)
        self.assertNotIn('messages', dumped_without_messages)
        self.assertTrue(all('messages' in ex for ex in seen_excludes))

    def test_estimated_token_count_caches_schema_estimate_until_changed(self):
        request_body = LlmRequestBody(model='test-model')
        request_body.json_schema = {'type': 'object', 'properties': {'a': {'type': 'string'}}}

        first_count = request_body.estimated_token_count

        with patch(
            'dandy.domain.request.request.get_estimated_token_count_for_string',
            side_effect=AssertionError('schema token count should be cached'),
        ):
            self.assertEqual(request_body.estimated_token_count, first_count)

        # In-place mutation must invalidate the cached token count.
        request_body.json_schema['properties']['extra_field'] = {
            'type': 'string',
            'description': 'A much longer schema property added in place.',
        }
        mutated_count = request_body.estimated_token_count
        self.assertGreater(mutated_count, first_count)

        request_body.json_schema = {
            'type': 'object',
            'properties': {'a': {'type': 'string'}, 'b': {'type': 'integer'}},
        }
        self.assertGreater(request_body.estimated_token_count, first_count)
