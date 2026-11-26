"""Run gmailctl against temporary candidates built from the project YAML."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import json5
import yaml

from filters import build, nest_labels, require

ROOT = Path(__file__).resolve().parents[1]


def gmailctl(*args, capture=False):
    binary = os.environ.get('GMAILCTL')
    if not binary:
        local_binary = ROOT / '.tools' / 'gmailctl'
        binary = str(local_binary) if local_binary.is_file() else shutil.which('gmailctl')
    require(binary, 'Install gmailctl v0.13.0 on PATH or in .tools, or set GMAILCTL')
    config = Path(os.environ.get('GMAILCTL_CONFIG') or ROOT / '.gmailctl').expanduser()
    return subprocess.run(
        [binary, '--config', str(config), '--color=never', *args],
        cwd=ROOT, text=True, capture_output=capture, check=True,
    )


def expect_empty_project():
    require(not (ROOT / 'labels.yaml').exists() and not any((ROOT / 'rules').glob('*.yaml')),
            'Adopt requires a fresh project. Existing rule and label YAML will be kept.')


def write_candidate(root, path):
    path.write_text(json.dumps(build(root), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def import_warning(output):
    warning = output.strip()
    # gmailctl excludes these native filters from both download and reconciliation.
    require(not warning or (
        warning.startswith('Warning: Error getting one or more filters from Gmail: ')
        and warning.endswith('They will be ignored in the diff.')
    ), f'Unexpected gmailctl diagnostic:\n{warning}')
    return warning


def adopt(work):
    expect_empty_project()
    download = gmailctl('download', capture=True)
    warning = import_warning(download.stderr)
    # v0.13.0 downloads JSON with unquoted keys and line comments.
    doc = json5.loads(download.stdout, allow_duplicate_keys=False)
    require(isinstance(doc, dict) and doc.get('version') == 'v1alpha3'
            and set(doc) <= {'version', 'author', 'labels', 'rules', 'tests'},
            'Expected a gmailctl v1alpha3 download')
    rules = doc.get('rules')
    require(isinstance(rules, list) or rules is None, 'Downloaded rules must be a list')
    labels = doc.get('labels')

    draft_rules = work / 'rules'
    draft_rules.mkdir()
    for index, rule in enumerate(rules or [], start=1):
        require(isinstance(rule, dict) and set(rule) == {'filter', 'actions'},
                'Downloaded rules must have filter and actions')
        (draft_rules / f'imported-{index:04d}.yaml').write_text(
            yaml.safe_dump(rule, sort_keys=False, allow_unicode=True), encoding='utf-8',
        )
    (work / 'labels.yaml').write_text(
        yaml.safe_dump(nest_labels([] if labels is None else labels), sort_keys=False, allow_unicode=True),
        encoding='utf-8',
    )
    candidate = work / 'candidate.jsonnet'
    write_candidate(work, candidate)
    diff = gmailctl('diff', '-f', str(candidate), capture=True)
    require(not diff.stdout.strip() and import_warning(diff.stderr) == warning,
            f'Adoption requires an empty Gmail diff:\n{diff.stdout}{diff.stderr}'.rstrip())

    expect_empty_project()
    (ROOT / 'rules').mkdir(exist_ok=True)
    created = []
    try:
        # Publish labels last. Their presence enables plan and apply.
        for source in [*sorted(draft_rules.glob('*.yaml')), work / 'labels.yaml']:
            target = ROOT / source.relative_to(work)
            with target.open('x', encoding='utf-8') as output:
                created.append(target)
                output.write(source.read_text(encoding='utf-8'))
    except (OSError, KeyboardInterrupt):
        for path in reversed(created):
            path.unlink()
        raise
    if warning:
        print(warning, file=sys.stderr)
    print(f'Adopted {len(rules or [])} rules and {len(labels or [])} labels. Verified an empty Gmail diff.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['connect', 'adopt', 'test', 'plan', 'apply'])
    command = parser.parse_args().command
    if command == 'connect':
        gmailctl('init')
        return
    with tempfile.TemporaryDirectory(prefix='gmail-filters-') as directory:
        work = Path(directory)
        if command == 'adopt':
            adopt(work)
            return
        ready = (ROOT / 'labels.yaml').is_file()
        require(ready or command == 'test', 'Run just adopt before planning or applying changes')
        source = ROOT if ready else ROOT / 'examples'
        candidate = work / 'candidate.jsonnet'
        write_candidate(source, candidate)
        gmailctl('test', '-f', str(candidate))
        if command == 'plan':
            gmailctl('diff', '-f', str(candidate))
        elif command == 'apply':
            gmailctl('apply', '-f', str(candidate))


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        if exc.stderr:
            print(exc.stderr.rstrip(), file=sys.stderr)
        raise SystemExit(exc.returncode)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        sys.exit(f'Error: {exc}')
