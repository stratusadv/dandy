from dandy_ide.domain.settings_schema import (
    index_schema,
    is_group,
    leaf_of,
    nest_values,
    path_of,
    read_values,
    resolve,
)

SCHEMA = {
    'appearance': {
        'type': 'object',
        'title': 'Appearance',
        'properties': {
            'theme': {
                'type': 'string',
                'enum': ['dark', 'light'],
                'default': 'dark',
                'title': 'Theme',
            },
            'ui_scale': {'type': 'string', 'default': 'auto', 'title': 'UI scale'},
        },
    },
    'agent': {
        'type': 'object',
        'title': 'Agent',
        'properties': {
            'mode': {
                'type': 'string',
                'enum': ['mock', 'live'],
                'default': 'mock',
                'title': 'Agent mode',
            },
            'deep': {
                'title': 'Deep',
                'properties': {'inner': {'type': 'boolean', 'default': True, 'title': 'Inner'}},
            },
        },
    },
    'flat': {'type': 'boolean', 'default': False, 'title': 'Flat'},
}

LEVELS, LEAVES, GROUPS = index_schema(SCHEMA)


def test_a_group_is_any_spec_with_properties():
    assert is_group({'properties': {}}) is True
    assert is_group({'type': 'object', 'title': 'Group'}) is True
    assert is_group({'type': 'boolean', 'default': True}) is False
    assert is_group('nonsense') is False


def test_indexing_walks_every_level():
    assert LEVELS[()] == ['appearance', 'agent', 'flat']
    assert LEVELS[('appearance',)] == ['theme', 'ui_scale']
    assert LEVELS[('agent', 'deep')] == ['inner']
    assert sorted(LEAVES) == [
        'agent.deep.inner',
        'agent.mode',
        'appearance.theme',
        'appearance.ui_scale',
        'flat',
    ]
    assert sorted(GROUPS) == ['agent', 'agent.deep', 'appearance']


def test_path_helpers_split_where_the_menu_does():
    assert path_of(('appearance', 'theme')) == 'appearance.theme'
    assert leaf_of('agent.deep.inner') == 'inner'


def test_a_reference_resolves_by_path_group_and_leaf_name():
    paths = [*LEAVES, *GROUPS]
    assert resolve(paths, 'appearance.theme') == 'appearance.theme'
    assert resolve(paths, 'agent_mode') == 'agent.mode'
    assert resolve(paths, 'theme') == 'appearance.theme'
    assert resolve(paths, 'inner') == 'agent.deep.inner'
    assert resolve(paths, 'deep') == 'agent.deep'
    assert resolve(LEAVES, 'deep') is None


def test_an_ambiguous_or_unknown_reference_resolves_to_nothing():
    ambiguous = {'one.theme': {}, 'two.theme': {}}
    assert resolve(ambiguous, 'theme') is None
    assert resolve(ambiguous, 'two.theme') == 'two.theme'
    assert resolve(LEAVES, 'missing') is None
    assert resolve(LEAVES, '') is None


def test_values_are_read_from_the_nested_shape():
    collected = read_values(
        LEVELS, LEAVES, {'appearance': {'theme': 'light'}, 'agent': {'deep': {'inner': False}}}
    )
    assert collected == {'appearance.theme': 'light', 'agent.deep.inner': False}


def test_a_flat_file_is_read_through_the_legacy_spellings():
    collected = read_values(
        LEVELS,
        LEAVES,
        {'theme': 'light', 'agent_mode': 'live', 'appearance.ui_scale': '2', 'unknown': 1},
    )
    assert collected == {
        'appearance.theme': 'light',
        'agent.mode': 'live',
        'appearance.ui_scale': '2',
    }


def test_the_nested_shape_outvotes_a_leftover_flat_key():
    collected = read_values(LEVELS, LEAVES, {'theme': 'light', 'appearance': {'theme': 'dark'}})
    assert collected == {'appearance.theme': 'dark'}


def test_nesting_rebuilds_the_schema_shape():
    collected = read_values(LEVELS, LEAVES, {'theme': 'light', 'agent_mode': 'live'})
    collected.setdefault('agent.deep.inner', True)
    collected.setdefault('flat', False)
    collected.setdefault('appearance.ui_scale', 'auto')
    assert nest_values(LEVELS, collected) == {
        'appearance': {'theme': 'light', 'ui_scale': 'auto'},
        'agent': {'mode': 'live', 'deep': {'inner': True}},
        'flat': False,
    }
