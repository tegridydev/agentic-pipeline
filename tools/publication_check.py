"""Offline source publication check. No network, installs, or credential output."""
from __future__ import annotations

import json
import re
from pathlib import Path
from build_release import ROOT, source_files

# Heuristics only: these recognisable formats are not a complete secret scanner.
PATTERNS = {
    'private key marker': re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----'),
    'GitHub token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b'),
    'AWS access key': re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    'API token': re.compile(r'\bsk-(?:proj-)?[A-Za-z0-9_-]{30,}\b'),
    'Slack token': re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b'),
}


def check(root: Path = ROOT):
    files = list(source_files(root))
    findings = []
    links = 0
    for rel, path in files:
        if path.suffix == '.png':
            continue
        text = path.read_text(encoding='utf-8')
        for line_no, line in enumerate(text.splitlines(), 1):
            for label, pattern in PATTERNS.items():
                if pattern.search(line):
                    findings.append({'file': rel.as_posix(), 'line': line_no, 'pattern': label})
            if path.suffix != '.md':
                continue
            for match in re.finditer(r'\]\(([^)]+)\)', line):
                target = match.group(1).split('#', 1)[0]
                if not target or ':' in target or target.startswith('//'):
                    continue
                destination = (path.parent / target).resolve()
                links += 1
                if not destination.is_relative_to(root.resolve()) or not destination.exists():
                    findings.append({'file': rel.as_posix(), 'line': line_no, 'pattern': 'broken local link'})
    return {'passed': not findings, 'files': len(files), 'local_links': links,
            'findings': findings, 'limitations': 'Current source inventory only; no Git history, image OCR, full secret scanning or vulnerability certification.'}


if __name__ == '__main__':
    result = check()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 3)
