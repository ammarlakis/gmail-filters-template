"""Load YAML rules and nested labels for gmailctl."""

from pathlib import Path

import yaml


class UniqueLoader(yaml.SafeLoader):
    pass

def mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise ValueError(f"Non-string or duplicate YAML key: {key!r}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result

UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)

def require(condition, message):
    if not condition:
        raise ValueError(message)

def expression(value):
    if isinstance(value, dict) and 'isEscaped' in value:
        require(type(value['isEscaped']) is bool, 'isEscaped must be a YAML boolean')
        value = {k: v for k, v in value.items() if k != 'isEscaped'}
    require(isinstance(value, dict) and len(value) == 1, 'Each filter must contain exactly one operator')
    op, arg = next(iter(value.items()))
    if op in ('and', 'or'):
        require(isinstance(arg, list) and len(arg) > 0, f'{op} requires a nonempty list')
        for item in arg:
            expression(item)
    elif op == 'not':
        expression(arg)
    else:
        require(op in ('from', 'to', 'subject', 'has', 'list', 'cc', 'bcc', 'replyto', 'deliveredto', 'query'), f'Unsupported filter operator: {op}')
        require(isinstance(arg, str) and bool(arg.strip()), f'{op} requires a nonempty string')

def actions(value, empty=False):
    require(isinstance(value, dict) and (empty or bool(value)), 'Actions must be a mapping (nonempty for rules)')
    for key, val in value.items():
        if key == 'labels':
            require(isinstance(val, list) and bool(val) and all(isinstance(v, str) and v.strip() for v in val), 'labels requires nonempty strings')
        elif key == 'forward':
            require(isinstance(val, str) and val.strip(), 'forward requires a destination')
        elif key == 'category':
            require(val in ('personal', 'social', 'updates', 'forums', 'promotions', 'purchases'), 'Unknown category')
        else:
            require(key in ('archive', 'delete', 'markRead', 'star', 'markSpam', 'markImportant'), f'Unsupported action: {key}')
            require(type(val) is bool, f'{key} must be a YAML boolean')
            require(key != 'markSpam' or val is False, 'markSpam only supports false')

def read_yaml(path):
    return yaml.load(path.read_text(encoding='utf-8'), Loader=UniqueLoader)

def flatten_labels(tree, prefix=''):
    require(isinstance(tree, dict), 'Expected a mapping of label names in labels.yaml')
    labels = []
    for name, node in tree.items():
        require(name.strip() and '/' not in name, f'Use one label name per key: {name!r}')
        node = {} if node is None else node
        require(isinstance(node, dict), f'Expected nested labels under {name}')
        path = f'{prefix}/{name}' if prefix else name
        label = {'name': path}
        children = node.copy()
        managed = children.pop('_label', True)
        require(type(managed) is bool, f'{path}: _label must be a boolean')
        if '_color' in children:
            color = children.pop('_color')
            require(managed and isinstance(color, dict) and set(color) == {'background', 'text'},
                    f'{path}: _color requires background and text on a managed label')
            label['color'] = color
        if managed:
            labels.append(label)
        labels.extend(flatten_labels(children, path))
    return labels

def nest_labels(labels):
    """Keep parent labels distinct from path segments used only for grouping."""
    require(isinstance(labels, list), 'Downloaded labels must be a list')
    tree = {}
    names = set()
    for label in labels:
        require(isinstance(label, dict) and set(label) <= {'name', 'color'},
                'Expected a downloaded label name and optional color')
        name = label.get('name')
        require(isinstance(name, str) and name not in names, 'Expected unique downloaded label names')
        names.add(name)
        parts = name.split('/')
        require(all(part.strip() for part in parts) and not {'_label', '_color'}.intersection(parts[1:]),
                f'Cannot represent label path {name!r} in nested YAML')
        node = tree
        for part in parts:
            node = node.setdefault(part, {'_label': False})
        node.pop('_label', None)
        if 'color' in label:
            node['_color'] = label['color']
    return tree

def validate_test(test):
    require(isinstance(test, dict) and set(test) == {'name', 'messages', 'actions'},
            'Each fixture needs name, messages and actions')
    require(isinstance(test['name'], str) and test['name'].strip(), 'Fixture name must be a nonempty string')
    require(isinstance(test['messages'], list) and test['messages'], 'Each fixture needs at least one message')
    for message in test['messages']:
        require(isinstance(message, dict) and message, 'Messages must be nonempty mappings')
        for key, value in message.items():
            if key in ('from', 'subject', 'body', 'replyto'):
                require(isinstance(value, str), f'Message {key} must be a string')
            else:
                require(key in ('to', 'cc', 'bcc', 'deliveredto', 'lists') and isinstance(value, list)
                        and all(isinstance(item, str) for item in value), f'Invalid message field: {key}')
    actions(test['actions'], empty=True)

def build(root: Path):
    config = {'version': 'v1alpha3', 'rules': [], 'tests': []}
    for path in sorted((root / 'rules').glob('*.yaml')):
        try:
            doc = read_yaml(path)
            require(isinstance(doc, dict) and {'filter', 'actions'} <= set(doc) <= {'filter', 'actions', 'tests'},
                    'Each rule needs filter and actions with optional tests')
            expression(doc['filter'])
            actions(doc['actions'])
            tests = doc.get('tests', [])
            require(isinstance(tests, list), 'Rule tests must be a list')
            for test in tests:
                validate_test(test)
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError(f'{path}: {exc}') from exc
        config['rules'].append({'filter': doc['filter'], 'actions': doc['actions']})
        config['tests'].extend(tests)

    labels = root / 'labels.yaml'
    if labels.exists():
        config['labels'] = flatten_labels(read_yaml(labels))
    account = root / 'account.yaml'
    if account.exists():
        metadata = read_yaml(account)
        require(isinstance(metadata, dict) and set(metadata) <= {'author'},
                'account.yaml accepts optional author metadata')
        config.update(metadata)
    return config
