"""Isolated SQLite key-membership comparison; not an engine throughput test."""
from __future__ import annotations
import argparse
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

MODES = ('row', 'cursor', 'recent', 'block')


def measure(mode, keys):
    """Compare exact membership queries; validate first-occurrence ordering."""
    with tempfile.TemporaryDirectory(prefix='agentic-sqlite-probe-') as folder:
        db = sqlite3.connect(Path(folder) / 'seen')
        try:
            db.execute('CREATE TABLE seen(key TEXT PRIMARY KEY) WITHOUT ROWID')
            cursor = db.cursor()
            out = []
            start = time.perf_counter()
            if mode in ('row', 'cursor', 'recent'):
                execute = db.execute if mode == 'row' else cursor.execute
                last = None
                for key in keys:
                    if mode == 'recent':
                        if key == last:
                            continue
                        last = key if len(key) <= 65536 else None
                    if execute('INSERT OR IGNORE INTO seen VALUES(?)', (key,)).rowcount:
                        out.append(key)
            elif mode == 'block':
                # Experimental only: RETURNING order is unspecified. Reconstruct
                # first-occurrence order independently of SQLite's returned rows.
                size = min(128, db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
                for offset in range(0, len(keys), size):
                    batch = list(dict.fromkeys(keys[offset:offset + size]))
                    sql = 'INSERT OR IGNORE INTO seen VALUES ' + ','.join(['(?)'] * len(batch)) + ' RETURNING key'
                    inserted = {row[0] for row in cursor.execute(sql, batch)}
                    out.extend(key for key in batch if key in inserted)
            else:
                raise ValueError('Unknown mode')
            elapsed = time.perf_counter() - start
            if out != list(dict.fromkeys(keys)):
                raise RuntimeError('Membership or ordering mismatch')
            return elapsed
        finally:
            db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=int, default=300000)
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    if not 2 <= args.records <= 1_000_000 or not 1 <= args.repeats <= 10:
        parser.error('Out of range')
    n = args.records
    results = {}
    for name, make_key in [('adjacent', lambda i: str(i // 2)),
                           ('scattered', lambda i: str(i % (n // 2))),
                           ('unique', str),
                           ('wide', lambda i: str(i // 2) + 'x' * 256)]:
        keys = [make_key(i) for i in range(n)]
        samples = {mode: [] for mode in MODES}
        for repeat in range(args.repeats):
            offset = repeat % len(MODES)
            for mode in MODES[offset:] + MODES[:offset]:
                samples[mode].append(measure(mode, keys))
        results[name] = {mode: {'samples_seconds': values, 'median_seconds': statistics.median(values)}
                         for mode, values in samples.items()}
    print(json.dumps({'records': n, 'repeats': args.repeats,
                      'environment': {'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version,
                                      'platform': platform.platform()}, 'results': results}, indent=2))


if __name__ == '__main__':
    main()
