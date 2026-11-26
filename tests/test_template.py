import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
TAG = re.compile(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')


def run(cwd, *args, **options):
    result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, **options)
    if result.returncode:
        raise AssertionError(f'{args} failed:\n{result.stdout}{result.stderr}')
    return result.stdout


def git(path, *args):
    return run(path, 'git', *args)


def init_fixture(path):
    git(path, 'init', '-q', '-b', 'main')
    git(path, 'config', 'user.name', 'Template test')
    git(path, 'config', 'user.email', 'fixture@example.org')
    git(path, 'config', 'commit.gpgsign', 'false')
    git(path, 'config', 'core.hooksPath', str(path / '.git' / 'hooks-disabled'))


def previous_release():
    if not (ROOT / '.git').exists():
        return None
    if subprocess.run(['git', 'rev-parse', '--verify', 'HEAD'], cwd=ROOT, capture_output=True).returncode:
        return None
    current = TAG.fullmatch(os.environ.get('GITHUB_REF_NAME', ''))
    tags = git(ROOT, 'tag', '--list', '--merged', 'HEAD', '--sort=-version:refname').splitlines()
    for tag in tags:
        match = TAG.fullmatch(tag)
        if match and (not current or tuple(map(int, match.groups())) < tuple(map(int, current.groups()))):
            return tag
    return None


def add_template_files(destination):
    shutil.copy2(ROOT / 'copier.yaml', destination)
    shutil.copytree(ROOT / 'template', destination / 'template', ignore=shutil.ignore_patterns(
        '.git', '.venv', '.tools', '.gmailctl', 'local', '__pycache__', '*.pyc',
    ))


class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix='gmail-template-test-')
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.source = cls.scratch / 'source'
        cls.source.mkdir()
        init_fixture(cls.source)

        # Use the last release when available and seed a fixture release on the first run.
        previous = previous_release()
        if previous:
            major, minor, patch = map(int, TAG.fullmatch(previous).groups())
            next_version = f'v{major}.{minor}.{patch + 1}'
            archive = subprocess.check_output(
                ['git', 'archive', previous, 'copier.yaml', 'template'], cwd=ROOT,
            )
            with tarfile.open(fileobj=io.BytesIO(archive)) as files:
                files.extractall(cls.source, filter='data')
        else:
            previous = 'v0.0.0.dev0'
            next_version = 'v1.0.0'
            add_template_files(cls.source)
            readme = cls.source / 'template' / 'README.md.jinja'
            with readme.open('a', encoding='utf-8') as output:
                output.write('\nPrevious release fixture.\n')
        git(cls.source, 'add', 'copier.yaml', 'template')
        git(cls.source, 'commit', '-qm', 'Previous release fixture')
        git(cls.source, 'tag', previous)
        cls.previous = previous

        release = os.environ.get('GITHUB_REF_NAME', '') if os.environ.get('GITHUB_REF_TYPE') == 'tag' else ''
        cls.version = release if TAG.fullmatch(release) else next_version
        git(cls.source, 'rm', '-qr', 'copier.yaml', 'template')
        add_template_files(cls.source)
        git(cls.source, 'add', 'copier.yaml', 'template')
        git(cls.source, 'commit', '-qm', 'Candidate release fixture', '--allow-empty')
        git(cls.source, 'tag', cls.version)
        cls.fresh = cls.scratch / 'fresh'
        cls.render(cls.version, cls.fresh)

        binary = os.environ.get('GMAILCTL') or shutil.which('gmailctl')
        if not binary:
            raise AssertionError('Set GMAILCTL or install gmailctl v0.13.0 on PATH')
        cls.gmailctl = str(Path(binary).resolve())

    @classmethod
    def render(cls, version, destination):
        run(cls.scratch, 'copier', 'copy', '--defaults', '--vcs-ref', version,
            '-d', 'project_name=Example Inbox', str(cls.source), str(destination))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=self.scratch)
        self.addCleanup(scratch.cleanup)
        self.case = Path(scratch.name)
        self.project = self.case / 'project'
        shutil.copytree(self.fresh, self.project)
        self.log = self.case / 'gmailctl.jsonl'
        fake = self.case / 'gmailctl'
        launcher = ' '.join(map(shlex.quote, (sys.executable, str(ROOT / 'tests' / 'fake_gmailctl.py'))))
        fake.write_text(f'#!/bin/sh\nexec {launcher} "$@"\n', encoding='utf-8')
        fake.chmod(0o700)
        self.env = os.environ | {
            'PYTHON': sys.executable,
            'GMAILCTL': str(fake),
            'GMAILCTL_CONFIG': str(self.project / '.gmailctl'),
            'REAL_GMAILCTL': self.gmailctl,
            'FAKE_LOG': str(self.log),
        }

    def just(self, command, **options):
        return subprocess.run(['just', command], cwd=self.project, env=self.env,
                              text=True, capture_output=True, **options)

    def commands(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding='utf-8').splitlines()]

    def test_fresh_copy_and_examples(self):
        self.assertTrue((self.project / 'README.md').read_text().startswith('# Example Inbox\n'))
        answers = yaml.safe_load((self.project / '.copier-answers.yml').read_text())
        self.assertEqual(answers['_commit'], self.version)
        self.assertFalse(any((self.project / 'rules').glob('*.yaml')))
        for path in ('.github', 'tests', 'copier.yaml', 'labels.yaml', '.gmailctl'):
            self.assertFalse((self.project / path).exists(), path)
        for command in ('plan', 'apply'):
            result = self.just(command)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Run just adopt', result.stderr)
        self.assertEqual(self.commands(), [])
        result = self.just('test')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call['command'] for call in self.commands()], ['test'])
        self.assertFalse((self.project / '.gmailctl').exists())
        self.assertFalse(Path(self.commands()[0]['args'][1]).exists())

    def test_connect_adopt_plan_and_confirm_apply(self):
        self.env['FAKE_VERIFY_ADOPTION'] = '1'
        for command in ('connect', 'adopt', 'plan'):
            result = self.just(command)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.just('apply', input='n\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Apply? [y/N]', result.stdout)
        calls = self.commands()
        self.assertEqual([call['command'] for call in calls],
                         ['init', 'download', 'diff', 'test', 'diff', 'test', 'apply'])
        for call in calls:
            self.assertEqual(call['config'], str(self.project / '.gmailctl'))
            if call['args']:
                self.assertFalse(Path(call['args'][1]).exists())
        self.assertEqual(calls[3]['args'], calls[4]['args'])
        self.assertEqual(calls[5]['args'], calls[6]['args'])
        rules = sorted((self.project / 'rules').glob('*.yaml'))
        self.assertEqual(len(rules), 2)
        self.assertEqual(yaml.safe_load(rules[1].read_text())['filter']['subject'], "Monday's report")
        labels = yaml.safe_load((self.project / 'labels.yaml').read_text())
        self.assertEqual(labels['Projects'], {'_label': False, 'Updates': {}})
        self.assertEqual(labels['Reference']['_color']['text'], '#ffffff')
        second = self.just('adopt')
        self.assertNotEqual(second.returncode, 0)
        self.assertEqual(self.commands(), calls)

    def test_adoption_stops_on_warnings_or_drift(self):
        for key, message in (('FAKE_WARNING', 'Unsupported native filter'), ('FAKE_DIFF', 'Filter removal')):
            with self.subTest(key=key):
                self.env[key] = message
                result = self.just('adopt')
                del self.env[key]
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.project / 'labels.yaml').exists())
                self.assertFalse(any((self.project / 'rules').glob('*.yaml')))
        self.assertEqual([call['command'] for call in self.commands()], ['download', 'download', 'diff'])

    def test_adoption_preserves_ignored_native_filters(self):
        warning = ('Warning: Error getting one or more filters from Gmail: importing filter '
                   '"example": importing action: empty actionThey will be ignored in the diff.\n')
        self.env['FAKE_WARNING'] = warning
        self.env['FAKE_VERIFY_ADOPTION'] = '1'
        result = self.just('adopt')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.project / 'labels.yaml').exists())

        self.env['FAKE_DIFF_WARNING'] = warning
        result = self.just('adopt')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(warning.strip(), result.stderr)
        self.assertEqual([call['command'] for call in self.commands()], ['download', 'diff', 'download', 'diff'])

    def test_adopt_empty_mailbox_and_stop_on_failed_fixture(self):
        self.env['FAKE_DOWNLOAD'] = "{ version: 'v1alpha3', rules: [], labels: [] }"
        result = self.just('adopt')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(yaml.safe_load((self.project / 'labels.yaml').read_text()), {})
        result = self.just('plan')
        self.assertEqual(result.returncode, 0, result.stderr)

        sample = self.project / 'examples' / 'rules' / 'weekly-digest.yaml'
        doc = yaml.safe_load(sample.read_text())
        doc['tests'][0]['actions'] = {}
        (self.project / 'rules' / sample.name).write_text(yaml.safe_dump(doc), encoding='utf-8')
        calls = len(self.commands())
        result = self.just('apply', input='n\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([call['command'] for call in self.commands()[calls:]], ['test'])

    def test_upgrade_keeps_user_configuration(self):
        consumer = self.case / 'previous'
        self.render(self.previous, consumer)
        init_fixture(consumer)
        contents = {
            'rules/own.yaml': 'filter: {from: fixtures@example.org}\nactions: {star: true}\n',
            'labels.yaml': 'Personal:\n  Follow up:\n',
            'account.yaml': 'author: {name: Fixture, email: fixture@example.org}\n',
        }
        for name, data in contents.items():
            (consumer / name).write_text(data, encoding='utf-8')
        local_auth = consumer / '.gmailctl' / 'credentials.json'
        local_auth.parent.mkdir()
        local_auth.write_text('{"fixture": true}\n', encoding='utf-8')
        git(consumer, 'check-ignore', '.gmailctl/credentials.json')
        git(consumer, 'add', '.')
        git(consumer, 'commit', '-qm', 'User mailbox configuration')

        run(consumer, 'just', 'update')
        answers = yaml.safe_load((consumer / '.copier-answers.yml').read_text())
        self.assertEqual(answers['_commit'], self.version)
        self.assertEqual((consumer / 'README.md').read_bytes(), (self.fresh / 'README.md').read_bytes())
        for name, data in contents.items():
            self.assertEqual((consumer / name).read_bytes(), data.encode('utf-8'))
        self.assertEqual(local_auth.read_text(encoding='utf-8'), '{"fixture": true}\n')
        self.assertEqual([p.name for p in (consumer / 'rules').glob('*.yaml')], ['own.yaml'])


if __name__ == '__main__':
    unittest.main()
