from unittest import TestCase, mock

from faker import Faker

from dandy import Recorder
from dandy.application.bot.bot import Bot
from dandy.application.decision.decision import Decision
from dandy.domain.decision.exceptions import DecisionExternalError, DecisionUsageError
from dandy.infrastructure.http.intel import HttpResponseIntel
from tests.consts import live_llm_test
from tests.domain.decision.intelligence.decisions import FunDecisionBot
from tests.nines.decorators import nines_testing


class TestDecision(TestCase):
    def test_invalid_decision(self):
        with self.assertRaises(DecisionUsageError):
            _ = Bot().llm.decision.prompt_to_values(
                prompt='I would like to see a single cat.',
                keys_description='Numbers to a String',
                keys_values={123: 'this decision mapping value is invalid as it needs string keys'},
            )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_single_choice_builds_enum_once_and_caches_keyed_mapping(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = HttpResponseIntel(
            status_code=200, json_data={'choices': [{'message': {'content': '{"key": "1"}'}}]}
        )

        bot = Bot()
        decision = Decision(recorder_event_id='test-decision', llm_service_mixin=bot)

        with mock.patch.object(Decision, 'as_enum', wraps=decision.as_enum) as spy_as_enum:
            result = decision.process(
                prompt='Pick alpha',
                keys_description='Letters',
                keys_values={'alpha': 'A', 'beta': 'B'},
                max_return_values=1,
            )

        self.assertEqual(list(result), ['A'])
        self.assertEqual(spy_as_enum.call_count, 1)
        self.assertIs(decision._keyed_mapping, decision._keyed_mapping)

    @live_llm_test
    def test_decision(self):
        values = FunDecisionBot(llm_temperature=0.0).process(
            'I enjoy seeing my dog every day and think animals are really cool, '
            'and I would be glad to get a free puppy. Give me two choices of things to do!',
            2,
        )

        self.assertEqual(2, len(values))
        self.assertIn(391, values)
        self.assertIn(782, values)

    @live_llm_test
    @nines_testing()
    def test_big_user_decision(self):
        fake = Faker()

        pk = 976

        user_dictionary = {}

        for _ in range(fake.random_int(min=100, max=500)):
            pk += fake.random_int(min=5, max=50)
            user_dictionary[f'{fake.unique.name()}'] = pk

        name = fake.random_element(user_dictionary.keys())

        Recorder.start_recording('test_big_user_decision')

        values = Bot().llm.decision.prompt_to_values(
            prompt=f'I am looking for {name}',
            keys_description='Employee First and Last Names',
            keys_values=user_dictionary,
        )

        Recorder.stop_recording('test_big_user_decision')
        Recorder.to_html_file('test_big_user_decision')

        self.assertEqual(name, {val: key for key, val in user_dictionary.items()}[values[0]])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_no_keys_decision_retry(self, mock_post_request: mock.MagicMock):
        mock_post_request.return_value = HttpResponseIntel(
            status_code=200, json_data={'choices': [{'message': {'content': '{"keys": []}'}}]}
        )

        with self.assertRaises(DecisionExternalError):
            FunDecisionBot().process('I really like my pet dog and hope to get another one', 2)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_to_many_keys_decision_retry(self, mock_post_request: mock.MagicMock):
        mock_post_request.return_value = HttpResponseIntel(
            status_code=200,
            json_data={'choices': [{'message': {'content': '{"keys": ["1", "2", "3", "4"]}'}}]},
        )

        with self.assertRaises(DecisionExternalError):
            FunDecisionBot().process('I really like my pet dog and hope to get another one', 2)
