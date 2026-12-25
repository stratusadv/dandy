from dandy.shared.exceptions import (
    DandyConfigurationError,
    DandyError,
    DandyExternalError,
    DandyFlowError,
    DandyUsageError,
)

__all__ = [
    'DandyConfigurationError',
    'DandyError',
    'DandyExternalError',
    'DandyFlowError',
    'DandyUsageError',
    'DeviationUnacknowledgedUsageError',
    'DocumentNotReadableExternalError',
    'EntityNotFoundUsageError',
    'GitOperationExternalError',
    'InvalidPlanUsageError',
    'InvalidSpecificationUsageError',
    'PathOutsideRootUsageError',
    'SpecQuestionsUnansweredUsageError',
    'UnknownPanelUsageError',
    'UnknownSettingUsageError',
]


class DocumentNotReadableExternalError(DandyExternalError): ...


class GitOperationExternalError(DandyExternalError): ...


class UnknownPanelUsageError(DandyUsageError): ...


class UnknownSettingUsageError(DandyUsageError): ...


class PathOutsideRootUsageError(DandyUsageError): ...


class EntityNotFoundUsageError(DandyUsageError): ...


class InvalidSpecificationUsageError(DandyUsageError): ...


class InvalidPlanUsageError(DandyUsageError): ...


class DeviationUnacknowledgedUsageError(DandyUsageError): ...


class SpecQuestionsUnansweredUsageError(DandyUsageError): ...
