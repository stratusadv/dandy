import inspect
from typing import Any, Callable
from unittest import TestCase

from pydantic import ValidationError

from dandy.domain.message.message import Message
from dandy.domain.message.history import MessageHistory
from dandy.domain.tool.exceptions import ToolUsageError
from dandy.domain.tool.tool import BaseTool, to_tool_instances
from tests.application.tool.intelligence.tools import (
    DescribedWeatherTool,
    NoParametersTool,
    RequiredWeatherTool,
    WeatherTool,
)


class NoHandleTool(BaseTool):
    name = 'no_handle_tool'


class MissingNameTool(BaseTool):
    def handle(self) -> str:
        return ''


class ActionOutputTool(BaseTool):
    name = 'action_output_tool'
    action_label = 'Reading'

    def handle(self, path: str = '') -> str:
        return f'Handled {path}.'

    def action_output(self, **kwargs: Any) -> str:
        return kwargs['path']


class TestBaseTool(TestCase):
    def test_subclass_defines_class_attributes(self):
        tool = WeatherTool()

        self.assertEqual(tool.name, 'get_weather')
        self.assertEqual(tool.description, 'Get the current weather for a location.')

    def test_base_tool_is_abstract(self):
        self.assertTrue(inspect.isabstract(BaseTool))
        self.assertEqual(BaseTool.__abstractmethods__, frozenset({'handle'}))

    def test_cannot_instantiate_without_handle(self):
        with self.assertRaises(TypeError):
            NoHandleTool()

    def test_abstract_handle_raises_not_implemented(self):
        with self.assertRaises(NotImplementedError):
            BaseTool.handle(WeatherTool(), location='Paris')

    def test_to_function_dict_from_handle_signature(self):
        tool_dict = WeatherTool().to_function_dict()

        self.assertEqual(tool_dict['type'], 'function')
        self.assertEqual(tool_dict['function']['name'], 'get_weather')
        self.assertEqual(
            tool_dict['function']['description'], 'Get the current weather for a location.'
        )

        parameters = tool_dict['function']['parameters']

        self.assertEqual(parameters['type'], 'object')
        self.assertEqual(set(parameters['properties'].keys()), {'location', 'units'})
        self.assertEqual(parameters['properties']['location']['type'], 'string')
        self.assertNotIn('required', parameters)

    def test_to_function_dict_carries_annotated_parameter_descriptions(self):
        parameters = DescribedWeatherTool().to_function_dict()['function']['parameters']

        self.assertEqual(
            parameters['properties']['location']['description'], 'City or postal code to look up.'
        )
        self.assertEqual(
            parameters['properties']['units']['description'], 'Temperature scale for the result.'
        )
        self.assertEqual(parameters['required'], ['location'])
        self.assertEqual(parameters['properties']['units']['default'], 'celsius')

    def test_annotated_parameter_descriptions_do_not_change_validation(self):
        parameters_intel_class = DescribedWeatherTool().get_parameters_intel_class()

        model = parameters_intel_class.model_validate({'location': 'Paris'})

        self.assertEqual(model.location, 'Paris')
        self.assertEqual(model.units, 'celsius')

        with self.assertRaises(ValidationError):
            parameters_intel_class.model_validate({})

    def test_to_function_dict_without_parameters(self):
        parameters = NoParametersTool().to_function_dict()['function']['parameters']

        self.assertEqual(parameters['type'], 'object')
        self.assertEqual(parameters['properties'], {})

    def test_to_function_dict_with_required_parameter(self):
        parameters = RequiredWeatherTool().to_function_dict()['function']['parameters']

        self.assertEqual(set(parameters['properties'].keys()), {'location', 'units'})
        self.assertEqual(parameters['required'], ['location'])

    def test_to_function_dict_without_name_raises(self):
        with self.assertRaises(ToolUsageError):
            MissingNameTool().to_function_dict()

    def test_handle_derives_intel_class_from_signature(self):
        tool = WeatherTool()

        parameters_intel_class = tool.get_parameters_intel_class()

        self.assertIsNotNone(parameters_intel_class)

        model = parameters_intel_class.model_validate({'location': 'Paris'})

        self.assertEqual(model.location, 'Paris')
        self.assertEqual(model.units, 'celsius')

    def test_handle_derived_intel_class_is_cached(self):
        tool = WeatherTool()

        parameters_intel_class_a = tool.get_parameters_intel_class()
        parameters_intel_class_b = tool.get_parameters_intel_class()

        self.assertIs(parameters_intel_class_a, parameters_intel_class_b)

    def test_class_handle_derived_intel_shared_and_function_dict_returns_isolated_copy(self):
        tool_a = WeatherTool()
        tool_b = WeatherTool()

        self.assertIs(tool_a.get_parameters_intel_class(), tool_b.get_parameters_intel_class())
        params_a = tool_a.to_function_dict()['function']['parameters']
        params_b = tool_b.to_function_dict()['function']['parameters']
        self.assertEqual(params_a, params_b)
        self.assertIsNot(params_a, params_b)

        params_a['properties']['injected'] = {'type': 'string'}
        self.assertNotIn(
            'injected', tool_b.to_function_dict()['function']['parameters']['properties']
        )

    def test_dynamic_property_handle_does_not_share_class_cache(self):
        class DynamicHandleTool(BaseTool):
            def __init__(self, name: str, fn: Callable) -> None:
                self.name = name
                self._fn = fn
                super().__init__()

            @property
            def handle(self) -> Callable:
                return self._fn

        def fn_a(alpha: str) -> str:
            return alpha

        def fn_b(beta: int) -> str:
            return str(beta)

        tool_a = DynamicHandleTool('tool_a', fn_a)
        tool_b = DynamicHandleTool('tool_b', fn_b)

        self.assertIn('alpha', tool_a.to_function_dict()['function']['parameters']['properties'])
        self.assertIn('beta', tool_b.to_function_dict()['function']['parameters']['properties'])
        self.assertNotIn('alpha', tool_b.to_function_dict()['function']['parameters']['properties'])

    def test_action_label_defaults_to_empty_and_output_to_none(self):
        tool = WeatherTool()

        self.assertEqual(tool.action_label, '')
        self.assertIsNone(tool.action_output(location='Paris'))

    def test_can_mutate_state_defaults_to_false(self) -> None:
        tool = WeatherTool()

        self.assertFalse(tool.can_mutate_state)

    def test_is_dangerous_and_can_affect_system_default_to_false(self) -> None:
        tool = WeatherTool()

        self.assertFalse(tool.is_dangerous)
        self.assertFalse(tool.can_affect_system)

    def test_action_output_returns_override_detail(self):
        tool = ActionOutputTool()

        self.assertEqual(tool.action_label, 'Reading')
        self.assertEqual(tool.action_output(path='src/foo.py'), 'src/foo.py')

    def test_to_tool_instances_mixes_classes_and_instances(self):
        instances = to_tool_instances([WeatherTool, WeatherTool(), RequiredWeatherTool])

        self.assertEqual(len(instances), 3)
        for tool in instances:
            self.assertIsInstance(tool, BaseTool)
        self.assertEqual(instances[0].name, 'get_weather')
        self.assertEqual(instances[2].name, 'get_weather')


class TestMessageToolWireFormat(TestCase):
    def test_tool_message_dump(self):
        message_history = MessageHistory()

        message_history.add_message(role='tool', tool_call_id='call_1', text='70 degrees')

        dumped_message = message_history[0].model_dump()

        self.assertEqual(dumped_message['role'], 'tool')
        self.assertEqual(dumped_message['content'], '70 degrees')
        self.assertEqual(dumped_message['tool_call_id'], 'call_1')

    def test_assistant_tool_calls_dump(self):
        message = Message(role='assistant')
        message.tool_calls = [
            {
                'id': 'call_1',
                'type': 'function',
                'function': {'name': 'get_weather', 'arguments': '{"location": "Paris"}'},
            }
        ]

        dumped_message = message.model_dump()

        self.assertEqual(dumped_message['role'], 'assistant')
        self.assertIsNone(dumped_message['content'])
        self.assertEqual(dumped_message['tool_calls'][0]['function']['name'], 'get_weather')

    def test_ordinary_user_message_dump(self):
        message = Message(role='user')
        message.add_content_from_text('Hello world')

        dumped_message = message.model_dump()

        self.assertEqual(dumped_message['role'], 'user')
        self.assertEqual(dumped_message['content'][0]['text'], 'Hello world')
        self.assertNotIn('tool_call_id', dumped_message)
        self.assertNotIn('tool_calls', dumped_message)
