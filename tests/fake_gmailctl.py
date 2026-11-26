"""A synthetic mailbox for the Just recipes. Only offline tests use gmailctl."""

import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import json5


DOWNLOAD = """// Synthetic Gmail settings in gmailctl v0.13.0 download format.
{
  version: "v1alpha3",
  labels: [
    { name: "Projects/Updates" },
    { name: "Reference", color: { background: "#fb4c2f", text: "#ffffff" } }
  ],
  rules: [
    { filter: { from: "alerts@example.org" }, actions: { labels: ["Projects/Updates"] } },
    { filter: { subject: "Monday's report", isEscaped: true }, actions: { star: true } }
  ]
}
"""


def exported_filters(config, path):
    result = subprocess.check_output([
        os.environ['REAL_GMAILCTL'], '--config', config, 'export', '-f', str(path),
    ])
    entries = ET.fromstring(result).findall('{http://www.w3.org/2005/Atom}entry')
    return sorted(
        tuple(sorted((prop.attrib['name'], prop.attrib['value'])
                     for prop in entry.findall('{http://schemas.google.com/apps/2006}property')))
        for entry in entries
    )


def main():
    config_flag, config, color, command, *args = sys.argv[1:]
    assert (config_flag, color) == ('--config', '--color=never')
    with Path(os.environ['FAKE_LOG']).open('a', encoding='utf-8') as log:
        log.write(json.dumps({'command': command, 'config': config, 'args': args}) + '\n')

    download = os.environ.get('FAKE_DOWNLOAD', DOWNLOAD)
    if command == 'init':
        assert not args
        return
    if command == 'download':
        print(download)
        print(os.environ.get('FAKE_WARNING', ''), end='', file=sys.stderr)
        return

    assert len(args) == 2 and args[0] == '-f'
    candidate = json.loads(Path(args[1]).read_text(encoding='utf-8'))
    assert candidate['version'] == 'v1alpha3'
    if command == 'test':
        subprocess.run([os.environ['REAL_GMAILCTL'], '--config', config, 'test', *args], check=True)
    elif command == 'diff':
        if os.environ.get('FAKE_VERIFY_ADOPTION'):
            expected = json5.loads(download)
            assert candidate['rules'] == expected.get('rules', [])
            assert candidate['labels'] == expected.get('labels', [])
            candidate_path = Path(args[1])
            download_path = candidate_path.with_name('download.jsonnet')
            download_path.write_text(download, encoding='utf-8')
            assert exported_filters(config, candidate_path) == exported_filters(config, download_path)
        print(os.environ.get('FAKE_DIFF_WARNING', ''), end='', file=sys.stderr)
        print(os.environ.get('FAKE_DIFF', ''), end='')
    elif command == 'apply':
        print('Review these Gmail changes. Apply? [y/N]', flush=True)
        assert sys.stdin.readline().strip() == 'n'
    else:
        raise AssertionError(f'Unexpected gmailctl command {command}')


if __name__ == '__main__':
    main()
