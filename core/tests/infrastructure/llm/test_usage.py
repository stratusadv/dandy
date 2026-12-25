from unittest import TestCase

from dandy.infrastructure.llm.usage import prompt_cache_summary


def body_with_usage(usage: object) -> dict:
    return {'choices': [{'message': {'content': 'ok'}}], 'usage': usage}


class TestPromptCacheSummary(TestCase):
    def test_vllm_shape_names_read_and_write(self) -> None:
        body = body_with_usage(
            {
                'prompt_tokens': 10240,
                'completion_tokens': 12,
                'prompt_tokens_details': {'cached_tokens': 8192, 'created_cache_tokens': 2048},
            }
        )

        self.assertEqual(
            prompt_cache_summary(body),
            'cache read 8192 prompt tokens of 10240, wrote 2048 new cache tokens',
        )

    def test_openai_shape_without_the_write_counter(self) -> None:
        body = body_with_usage(
            {
                'prompt_tokens': 10240,
                'completion_tokens': 12,
                'prompt_tokens_details': {'cached_tokens': 8192},
            }
        )

        self.assertEqual(prompt_cache_summary(body), 'cache read 8192 prompt tokens of 10240')

    def test_zero_read_is_a_measurement_not_an_absence(self) -> None:
        body = body_with_usage(
            {'prompt_tokens': 500, 'prompt_tokens_details': {'cached_tokens': 0}}
        )

        self.assertEqual(prompt_cache_summary(body), 'cache read 0 prompt tokens of 500')

    def test_prompt_total_is_omitted_when_absent(self) -> None:
        body = body_with_usage({'prompt_tokens_details': {'cached_tokens': 4096}})

        self.assertEqual(prompt_cache_summary(body), 'cache read 4096 prompt tokens')

    def test_write_only_report_is_named(self) -> None:
        body = body_with_usage(
            {'prompt_tokens_details': {'cached_tokens': None, 'created_cache_tokens': 64}}
        )

        self.assertEqual(prompt_cache_summary(body), 'wrote 64 new cache tokens')

    def test_body_without_usage_reports_nothing(self) -> None:
        self.assertIsNone(prompt_cache_summary({'choices': [{'message': {'content': 'ok'}}]}))

    def test_usage_without_cache_details_reports_nothing(self) -> None:
        self.assertIsNone(prompt_cache_summary(body_with_usage({'prompt_tokens': 10})))

    def test_non_numeric_details_report_nothing(self) -> None:
        body = body_with_usage({'prompt_tokens_details': {'cached_tokens': 'lots'}})

        self.assertIsNone(prompt_cache_summary(body))

    def test_boolean_is_not_a_token_count(self) -> None:
        body = body_with_usage({'prompt_tokens_details': {'cached_tokens': True}})

        self.assertIsNone(prompt_cache_summary(body))

    def test_usage_of_the_wrong_shape_reports_nothing(self) -> None:
        self.assertIsNone(prompt_cache_summary(body_with_usage('10240 tokens')))
        self.assertIsNone(prompt_cache_summary(body_with_usage(None)))
        self.assertIsNone(prompt_cache_summary({'usage': {'prompt_tokens_details': ['a']}}))

    def test_non_body_reports_nothing(self) -> None:
        self.assertIsNone(prompt_cache_summary(None))
        self.assertIsNone(prompt_cache_summary([]))
