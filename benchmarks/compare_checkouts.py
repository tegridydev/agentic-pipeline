"""Compare two local checkouts with the same verified synthetic scale workload.

No installations or inference; run with the development interpreter. Alternate
execution order and reject any sample whose exact output verification fails.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys


def compare(baseline, candidate, sizes, repeats, scenarios):
    roots = {'baseline': baseline.resolve(), 'candidate': candidate.resolve()}
    results = []
    for scenario in scenarios:
        for count in sizes:
            samples = {key: [] for key in roots}
            for repeat in range(repeats):
                order = list(roots) if repeat % 2 == 0 else list(reversed(roots))
                for label in order:
                    root = roots[label]
                    command = [sys.executable, str(root / 'benchmarks/scale.py'),
                               '--scenario', scenario, '--sizes', str(count), '--repeats', '1']
                    run = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=1200)
                    if run.returncode:
                        raise RuntimeError(f'{label} benchmark failed: {run.stderr[-1000:]}')
                    report = json.loads(run.stdout)
                    group = report['groups'][0]
                    sample = group['samples'][0][0]
                    if sample['status'] != 'passed' or not sample['output_verified']:
                        raise RuntimeError(f'{label} failed exact output verification')
                    # Keep the complete raw receipt, including memory, storage and output verification.
                    samples[label].append(report)
            results.append({'scenario': scenario, 'records': count, 'repeats': repeats, 'samples': samples})
    return {'schema_version': 1, 'method': 'serial alternating checkout order; fresh process per sample',
            'results': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--candidate', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--sizes', type=int, nargs='+', default=[100000])
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--scenarios', nargs='+', choices=['narrow', 'batch', 'wide'], default=['narrow', 'batch'])
    args = parser.parse_args()
    if not 1 <= args.repeats <= 20 or any(not 1 <= n <= 5000000 for n in args.sizes):
        parser.error('Choose 1–20 repetitions and 1–5,000,000 records.')
    print(json.dumps(compare(args.baseline, args.candidate, args.sizes, args.repeats, args.scenarios), indent=2))


if __name__ == '__main__':
    main()
