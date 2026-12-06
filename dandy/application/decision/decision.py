from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any

from dandy.domain.decision.exceptions import (
    DecisionExternalError,
    DecisionNoChoicesExternalError,
    DecisionTooManyChoicesExternalError,
    DecisionUsageError,
)
from dandy.domain.decision.intel import (
    DecisionChoiceIntel,
    DecisionChoicesIntel,
    DecisionValuesIntel,
)
from dandy.domain.decision.prompts import (
    decision_guidelines_prompt,
    decision_no_choices_error_prompt,
    decision_too_many_choices_error_prompt,
)
from dandy.domain.prompt.prompt import Prompt
from dandy.domain.request.prompts import service_system_prompt
from dandy.infrastructure.llm.connector import LlmConnector
from dandy.infrastructure.recorder.decision_events import (
    recorder_add_chosen_values_event,
    recorder_add_process_decision_value_event,
)
from dandy.infrastructure.recorder.llm_events import recorder_add_llm_failure_event

if TYPE_CHECKING:
    from dandy.application.llm.mixin import LlmServiceMixin
    from dandy.infrastructure.llm.config import LlmConfig


class Decision:
    def __init__(self, recorder_event_id: str, llm_service_mixin: LlmServiceMixin) -> None:
        self.recorder_event_id: str = recorder_event_id
        self._llm_service_mixin: LlmServiceMixin = llm_service_mixin
        self._llm_connector: LlmConnector | None = None

        self.keys_description: str | None = None
        self.keys_values: dict[str, Any] | None = None
        self._keyed_mapping_cache: tuple[dict[str, Any], dict[str, tuple[str, Any]]] | None = None

        # Dynamic seam: decision values are any type the caller maps a choice to.

    @property
    def llm_config(self) -> LlmConfig:
        return self._llm_service_mixin.llm.config

    def __getitem__(self, item: str) -> Any:
        # Dynamic seam: the value behind a choice key is whatever the caller mapped.
        return self.keys_values[item]

    @property
    def _keyed_mapping_choices_dict(self) -> dict[str, str]:
        return {key: value[0] for key, value in self._keyed_mapping.items()}

    @property
    def _keyed_mapping(self) -> dict[str, tuple[str, ...]]:
        cached = self._keyed_mapping_cache
        if cached is not None and cached[0] is self.keys_values:
            return cached[1]

        keyed_mapping = {
            str(key_number): (choice, value)
            for key_number, (choice, value) in enumerate(self.keys_values.items(), start=1)
        }
        self._keyed_mapping_cache = (self.keys_values, keyed_mapping)

        return keyed_mapping

    def as_enum(self) -> Enum:
        return Enum(
            f'{self.__class__.__name__}Enum',
            {value[0]: key for key, value in self._keyed_mapping.items()},
        )

    def _get_selected_key(self, choice_key: str) -> Any:
        # Dynamic seam: selected values are any type the caller mapped a choice to.
        return self._keyed_mapping[choice_key][0]

    def _get_selected_value(self, choice_key: str) -> Any:
        # Dynamic seam: selected values are any type the caller mapped a choice to.
        return self._keyed_mapping[choice_key][1]

    def process(
        self,
        prompt: Prompt | str,
        keys_description: str,
        keys_values: dict[str, Any],
        max_return_values: int | None = None,
    ) -> DecisionValuesIntel:
        # Dynamic seam: each choice may map to any payload type the caller needs.
        for key in keys_values:
            if not isinstance(key, str):
                message = (
                    f'all keys in `keys_values` must be strings to be selected, '
                    f'found {key} ({type(key)}).'
                )
                raise DecisionUsageError(message)

        self.keys_description = keys_description
        self.keys_values = keys_values
        self._keyed_mapping_cache = None

        keyed_mapping = self._keyed_mapping
        decision_values_intel = DecisionValuesIntel()
        chosen_mappings = {}

        recorder_add_process_decision_value_event(decision=self, event_id=self.recorder_event_id)

        for decision_enum in self._process_decision_prompt_to_intel(prompt, max_return_values):
            selected_key, decision_value = keyed_mapping[decision_enum.value]

            decision_values_intel.append(decision_value)
            try:
                hash(decision_value)
                mapping_key = decision_value
            except TypeError:
                mapping_key = repr(decision_value)

            chosen_mappings[mapping_key] = str(selected_key)

        if chosen_mappings:
            recorder_add_chosen_values_event(
                chosen_values_keys=chosen_mappings, event_id=self.recorder_event_id
            )

        return decision_values_intel

    def _process_decision_prompt_to_intel(
        self, prompt: Prompt | str, max_return_values: int | None = None
    ) -> DecisionChoicesIntel:
        decision_enum_class = self.as_enum()

        if max_return_values is None or max_return_values > 1:
            intel_class = DecisionChoicesIntel[decision_enum_class]
        else:
            intel_class = DecisionChoiceIntel[decision_enum_class]

        self._llm_connector = LlmConnector(
            recorder_event_id=self.recorder_event_id,
            system_prompt=self._generate_service_system_prompt(max_return_values=max_return_values),
            llm_config=self.llm_config,
            intel_class=intel_class,
        )

        return_keys_intel = self._process_return_keys_intel(
            self._llm_connector.prompt_to_intel(
                prompt=prompt if isinstance(prompt, Prompt) else Prompt(prompt),
                intel_class=intel_class,
            ),
            decision_enum_class=decision_enum_class,
        )

        while self._llm_connector.has_retry_attempts_available:
            try:
                self._validate_return_keys_intel(return_keys_intel, max_return_values)
                break

            except DecisionNoChoicesExternalError as error:
                recorder_add_llm_failure_event(error, self.recorder_event_id)

                if self._llm_connector.has_retry_attempts_available:
                    return_keys_intel = self._process_return_keys_intel(
                        self._llm_connector.retry_request_to_intel(
                            retry_event_description=(
                                'Decision keys intel object came back empty, '
                                'retrying with no key(s) prompt.'
                            ),
                            retry_user_prompt=decision_no_choices_error_prompt(),
                        ),
                        decision_enum_class=decision_enum_class,
                    )
                else:
                    raise

            except DecisionTooManyChoicesExternalError as error:
                recorder_add_llm_failure_event(error, self.recorder_event_id)

                if self._llm_connector.has_retry_attempts_available:
                    return_keys_intel = self._process_return_keys_intel(
                        self._llm_connector.retry_request_to_intel(
                            retry_event_description=(
                                'Decision keys intel object came back with too many keys, '
                                'retrying with too many key(s) prompt.'
                            ),
                            retry_user_prompt=decision_too_many_choices_error_prompt(
                                returned_count=len(return_keys_intel),
                                max_count=max_return_values if max_return_values is not None else 0,
                            ),
                        ),
                        decision_enum_class=decision_enum_class,
                    )

                else:
                    raise

        try:
            self._validate_return_keys_intel(return_keys_intel, max_return_values)

        except DecisionExternalError as error:
            recorder_add_llm_failure_event(error, self.recorder_event_id)
            raise

        return return_keys_intel

    def _process_return_keys_intel(
        self,
        return_keys_intel: DecisionChoicesIntel | DecisionChoiceIntel,
        decision_enum_class: Enum | None = None,
    ) -> DecisionChoicesIntel:
        if isinstance(return_keys_intel, DecisionChoiceIntel):
            enum_class = decision_enum_class if decision_enum_class is not None else self.as_enum()
            return_keys_intel = DecisionChoicesIntel[enum_class](keys=[return_keys_intel.key.value])

        return return_keys_intel

    def _generate_service_system_prompt(self, max_return_values: int | None) -> Prompt:
        return service_system_prompt(
            role=f'{self.keys_description} Relationship Identifier',
            task=(
                f'Identify the "{self.keys_description}" that best matches '
                'the user provided information or request.'
            ),
            guidelines=decision_guidelines_prompt(
                keys_description=self.keys_description,
                keyed_mapping_choices_dict=self._keyed_mapping_choices_dict,
                max_return_values=max_return_values,
            ),
        )

    def _validate_return_keys_intel(
        self,
        return_keys_intel: DecisionChoicesIntel | DecisionChoiceIntel,
        max_return_values: int | None = None,
    ) -> None:
        if len(return_keys_intel) == 0:
            message = f'No {self.keys_description} found.'
            raise DecisionNoChoicesExternalError(message)

        if max_return_values is not None and len(return_keys_intel) > max_return_values:
            message = f'Too many {self.keys_description} found.'
            raise DecisionTooManyChoicesExternalError(message)
