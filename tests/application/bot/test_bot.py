from unittest import TestCase

from dandy.application.bot.bot import Bot
from dandy.infrastructure.recorder.recorder import Recorder
from tests.application.bot.intelligence.bots import MoneyBagBot
from tests.application.bot.intelligence.intel import MoneyBagIntel
from tests.shared.decorators import run_llm_configs


class _RecordingSubBot(Bot):
    def process(self, value: str = 'ok') -> str:
        return value


class _RecordingChildBot(_RecordingSubBot):
    def process(self, value: str = 'ok') -> str:
        return super().process(value)


class _FailingBot(Bot):
    def __init__(self) -> None:
        super().__init__()
        self.should_fail = True
        self.error_cls: type[BaseException] = RuntimeError

    def process(self) -> str:
        if self.should_fail:
            raise self.error_cls('boom')
        return 'recovered'


class _NonBotProcessMixin:
    def process(self, value: str = 'mixin') -> str:
        return f'from-{value}'


class _MixinInheritedBot(_NonBotProcessMixin, Bot):
    pass


class TestBot(TestCase):
    def test_bot_import(self):
        _ = Bot()

        self.assertTrue(True)

    def test_subclass_does_not_override_getattribute_and_records_once(self) -> None:
        self.assertNotIn('__getattribute__', _RecordingSubBot.__dict__)
        self.assertNotIn('__getattribute__', _RecordingChildBot.__dict__)

        recording_name = 'test_bot_process_records_once'
        Recorder.start_recording(recording_name)
        try:
            result = _RecordingChildBot().process('hello')
            self.assertEqual(result, 'hello')
        finally:
            Recorder.stop_recording(recording_name)

        recording = Recorder.get_recording(recording_name)
        # One process start event + one result event (super().process() not double-recorded).
        self.assertEqual(len(recording.event_store.events), 2)
        Recorder.delete_recording(recording_name)

    def test_mixin_inherited_process_is_wrapped_for_recording(self) -> None:
        recording_name = 'test_bot_mixin_process_recorded'
        Recorder.start_recording(recording_name)
        try:
            result = _MixinInheritedBot().process('mix')
            self.assertEqual(result, 'from-mix')
        finally:
            Recorder.stop_recording(recording_name)

        recording = Recorder.get_recording(recording_name)
        self.assertEqual(len(recording.event_store.events), 2)
        Recorder.delete_recording(recording_name)

    def test_recorder_flag_resets_after_process_exception_and_base_exception(self) -> None:
        for error_cls in (RuntimeError, KeyboardInterrupt):
            with self.subTest(error_cls=error_cls.__name__):
                bot = _FailingBot()
                bot.error_cls = error_cls
                recording_name = f'test_bot_process_{error_cls.__name__}_resets_flag'
                Recorder.start_recording(recording_name)
                try:
                    with self.assertRaises(error_cls):
                        bot.process()
                    self.assertFalse(bot._recorder_called)

                    bot.should_fail = False
                    self.assertEqual(bot.process(), 'recovered')
                finally:
                    Recorder.stop_recording(recording_name)

                recording = Recorder.get_recording(recording_name)
                # 1 start event on failure + 2 events (start + result) on subsequent success.
                self.assertEqual(len(recording.event_store.events), 3)
                Recorder.delete_recording(recording_name)

    @run_llm_configs()
    def test_bot_intel_class_include(self, llm_config: str):
        money_bag_bot = MoneyBagBot(llm_config=llm_config)

        money_bag = money_bag_bot.process(
            user_input='I have 14 coins', intel_class=MoneyBagIntel, include={'coins'}
        )

        self.assertEqual(money_bag.coins, 14)
        self.assertEqual(money_bag.bills, None)
        self.assertEqual(money_bag.gems, None)

    @run_llm_configs()
    def test_bot_intel_class_exclude(self, llm_config: str):
        money_bag_bot = MoneyBagBot(llm_config=llm_config)

        money_bag = money_bag_bot.process(
            # This commented prompt freezes or locks the llm in indefinite inference !!!
            # user_input='Please give me 22 coins and 17 gems.',
            user_input=(
                'I would love to have more gems with some high value and coins '
                'in my bag to increase personal value above zero.'
            ),
            intel_class=MoneyBagIntel,
            exclude={'bills': True, 'gems': {'quality': True}},
        )

        gems_value = 0

        if money_bag.gems is not None:
            for gem in money_bag.gems:
                gems_value = gem.value

        self.assertGreater(money_bag.coins, 0)
        self.assertEqual(money_bag.bills, None)
        self.assertGreater(gems_value, 0)

    @run_llm_configs()
    def test_bot_intel_object_include(self, llm_config: str):
        money_bag_bot = MoneyBagBot(llm_config=llm_config)

        coins = 10
        bills = 50

        old_money_bag = MoneyBagIntel(coins=coins, bills=bills)

        additional_coins = 15

        new_money_bag = money_bag_bot.process(
            user_input=f'I have {coins} coins can you please add {additional_coins} more?',
            intel_object=old_money_bag,
            include={'coins'},
        )

        self.assertEqual(new_money_bag.coins, coins + additional_coins)
        self.assertEqual(new_money_bag.bills, bills)
        self.assertEqual(new_money_bag.gems, None)

    def test_bot_options_init(self):
        MoneyBagBot(llm_temperature=0.5)
