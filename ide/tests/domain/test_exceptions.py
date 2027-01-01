import inspect

import pytest

from dandy_ide.domain import exceptions

ABSTRACT_BASES = {
    'DandyError': None,
    'DandyConfigurationError': 'Configuration',
    'DandyUsageError': 'Usage',
    'DandyExternalError': 'External',
    'DandyFlowError': 'Flow',
}


def all_exception_classes():
    return [
        member
        for name, member in vars(exceptions).items()
        if inspect.isclass(member) and issubclass(member, Exception)
    ]


def concrete_exception_classes():
    return [member for member in all_exception_classes() if member.__name__ not in ABSTRACT_BASES]


def test_every_class_in_the_module_is_an_exception():
    assert len(all_exception_classes()) == len(
        [name for name, member in vars(exceptions).items() if inspect.isclass(member)]
    )


def test_the_tree_has_exactly_the_five_named_bases():
    named_in_module = [
        name for name in vars(exceptions) if name.startswith('Dandy') and name.endswith('Error')
    ]
    assert sorted(named_in_module) == sorted(ABSTRACT_BASES)


def test_every_branch_descends_directly_from_the_root():
    for name in ABSTRACT_BASES:
        if name == 'DandyError':
            continue
        assert vars(exceptions)[name].__bases__ == (exceptions.DandyError,), name


@pytest.mark.parametrize('branch_name', [name for name in ABSTRACT_BASES if ABSTRACT_BASES[name]])
def test_each_branch_carries_its_own_suffix(branch_name):
    assert getattr(exceptions, branch_name).__name__.endswith(ABSTRACT_BASES[branch_name] + 'Error')


def test_every_concrete_exception_sits_under_exactly_one_branch():
    branches = [getattr(exceptions, name) for name, suffix in ABSTRACT_BASES.items() if suffix]
    for error in concrete_exception_classes():
        parents = [branch for branch in branches if issubclass(error, branch)]
        assert len(parents) == 1, error.__name__


def test_every_concrete_exception_name_ends_with_its_branch_suffix():
    branches = [getattr(exceptions, name) for name, suffix in ABSTRACT_BASES.items() if suffix]
    for error in concrete_exception_classes():
        branch = next(branch for branch in branches if issubclass(error, branch))
        suffix = ABSTRACT_BASES[branch.__name__]
        assert error.__name__.endswith(suffix + 'Error'), error.__name__
        assert error is not branch


def test_stop_control_is_a_branch_of_its_own_and_not_a_fault():
    for fault in (
        exceptions.DandyUsageError,
        exceptions.DandyExternalError,
        exceptions.DandyConfigurationError,
    ):
        assert not issubclass(exceptions.DandyFlowError, fault)


def test_a_port_failure_is_named_in_the_domain_tree():
    assert issubclass(exceptions.DocumentNotReadableExternalError, exceptions.DandyExternalError)
