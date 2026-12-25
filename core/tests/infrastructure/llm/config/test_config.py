from unittest import TestCase, mock

from dandy.infrastructure.llm.config import LlmConfig
from dandy.shared.settings import settings


class TestLlmConfigContextSize(TestCase):
    def test_default_config_reads_context_size(self) -> None:
        config = LlmConfig('DEFAULT')

        self.assertEqual(config.context_size, 65536)

    def test_thinking_config_reads_its_own_context_size(self) -> None:
        config = LlmConfig('THINKING')

        self.assertEqual(config.context_size, 262144)

    def test_context_size_inherits_from_default(self) -> None:
        config = LlmConfig('AUDIO')

        self.assertEqual(config.context_size, 65536)


class TestLlmConfigOptions(TestCase):
    def test_max_completion_tokens_comes_from_options(self) -> None:
        config = LlmConfig('THINKING')
        request_body = config.generate_request_body()

        self.assertEqual(request_body.max_completion_tokens, config.options.max_completion_tokens)

    def test_max_completion_tokens_override_is_sent(self) -> None:
        config = LlmConfig('DEFAULT')
        config.options.max_completion_tokens = 1234

        request_body = config.generate_request_body()

        self.assertEqual(request_body.max_completion_tokens, 1234)

    def test_prompt_retry_count_defaults_to_two(self) -> None:
        config = LlmConfig('DEFAULT')

        self.assertEqual(config.prompt_retry_count, 2)

    def test_prompt_retry_count_reads_from_config_settings(self) -> None:
        original_configs = settings.LLM_CONFIGS
        new_configs = dict(original_configs)
        new_configs['DEFAULT'] = dict(original_configs['DEFAULT'])
        new_configs['DEFAULT']['PROMPT_RETRY_COUNT'] = 5

        with mock.patch.object(settings, 'LLM_CONFIGS', new_configs):
            config = LlmConfig('DEFAULT')

        self.assertEqual(config.prompt_retry_count, 5)

    def test_prompt_retry_count_is_not_an_llm_option(self) -> None:
        config = LlmConfig('DEFAULT')

        self.assertNotIn('prompt_retry_count', config.options.model_dump())


class TestLlmConfigPromptCacheKey(TestCase):
    def build_configs(self, default_entry: dict, named_entry: dict | None = None) -> dict:
        configs = dict(settings.LLM_CONFIGS)
        configs['DEFAULT'] = {**configs['DEFAULT'], **default_entry}

        if named_entry is not None:
            configs['THINKING'] = {**configs['THINKING'], **named_entry}

        return configs

    def test_no_key_is_sent_by_default(self) -> None:
        config = LlmConfig('DEFAULT')
        request_body = config.generate_request_body()

        self.assertIsNone(config.prompt_cache_key)
        self.assertNotIn('prompt_cache_key', request_body.model_dump())

    def test_the_settings_entry_reaches_the_request_body(self) -> None:
        with mock.patch.object(
            settings, 'LLM_CONFIGS', self.build_configs({'PROMPT_CACHE_KEY': 'project-alpha'})
        ):
            config = LlmConfig('DEFAULT')
            request_body = config.generate_request_body()

        self.assertEqual(config.prompt_cache_key, 'project-alpha')
        self.assertEqual(request_body.model_dump()['prompt_cache_key'], 'project-alpha')

    def test_the_key_inherits_from_default(self) -> None:
        with mock.patch.object(
            settings, 'LLM_CONFIGS', self.build_configs({'PROMPT_CACHE_KEY': 'project-alpha'})
        ):
            config = LlmConfig('AUDIO')

        self.assertEqual(config.prompt_cache_key, 'project-alpha')

    def test_a_config_can_override_the_inherited_key(self) -> None:
        with mock.patch.object(
            settings,
            'LLM_CONFIGS',
            self.build_configs(
                {'PROMPT_CACHE_KEY': 'project-alpha'}, {'PROMPT_CACHE_KEY': 'thinking-only'}
            ),
        ):
            self.assertEqual(LlmConfig('AUDIO').prompt_cache_key, 'project-alpha')
            self.assertEqual(LlmConfig('THINKING').prompt_cache_key, 'thinking-only')

    def test_the_key_survives_reset(self) -> None:
        with mock.patch.object(
            settings, 'LLM_CONFIGS', self.build_configs({'PROMPT_CACHE_KEY': 'project-alpha'})
        ):
            config = LlmConfig('DEFAULT')
            config.reset()
            request_body = config.generate_request_body()

        self.assertEqual(request_body.model_dump()['prompt_cache_key'], 'project-alpha')

    def test_the_key_is_part_of_the_config_hash(self) -> None:
        plain = LlmConfig('DEFAULT')

        with mock.patch.object(
            settings, 'LLM_CONFIGS', self.build_configs({'PROMPT_CACHE_KEY': 'project-alpha'})
        ):
            keyed = LlmConfig('DEFAULT')

        self.assertNotEqual(plain.deep_hash(), keyed.deep_hash())


class TestLlmConfigIdentityProperties(TestCase):
    def test_host_port_api_key_read_from_request_intel(self) -> None:
        config = LlmConfig('DEFAULT')

        self.assertEqual(config.host, config.http_request_intel.url.host)
        self.assertEqual(config.port, config.http_request_intel.url.port)
        self.assertEqual(config.api_key, config.http_request_intel.bearer_token)

    def test_host_setter_updates_url_and_parsed_url(self) -> None:
        config = LlmConfig('DEFAULT')

        config.host = 'http://alt.example'

        self.assertEqual(config.host, 'http://alt.example')
        self.assertEqual(config.http_request_intel.url.host, 'http://alt.example')
        self.assertEqual(config.http_request_intel.url.parsed_url.netloc, 'alt.example')
        self.assertFalse(config.http_request_intel.url.is_https)

    def test_port_setter_updates_url(self) -> None:
        config = LlmConfig('DEFAULT')

        config.port = 8443

        self.assertEqual(config.port, 8443)
        self.assertEqual(config.http_request_intel.url.port, 8443)

    def test_api_key_setter_updates_bearer_token(self) -> None:
        config = LlmConfig('DEFAULT')

        config.api_key = 'sk-test'

        self.assertEqual(config.api_key, 'sk-test')
        self.assertEqual(config.http_request_intel.bearer_token, 'sk-test')


class TestLlmConfigStreamResponses(TestCase):
    def test_the_request_body_streams_by_default(self) -> None:
        request_body = LlmConfig('DEFAULT').generate_request_body()

        self.assertTrue(request_body.stream)
        self.assertTrue(request_body.model_dump()['stream'])

    def test_the_setting_reaches_the_request_body(self) -> None:
        with mock.patch.object(settings, 'LLM_STREAM_RESPONSES', new=False):
            request_body = LlmConfig('DEFAULT').generate_request_body()

        self.assertFalse(request_body.stream)
        self.assertFalse(request_body.model_dump()['stream'])
