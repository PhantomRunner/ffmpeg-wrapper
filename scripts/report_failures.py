"""Show failed tests, hangs and crashes from pytest logs in the GitHub run summary, readable without the full log."""
import re
import sys
from pathlib import Path

RESULT = re.compile(r'(FAILED|ERROR) ')
CAUSE = re.compile(r'(E\s+)?[\w.]*(Error|Exception)\b')
STACK = re.compile(r'(Timeout \(|Fatal Python error|Current thread |Thread 0x)')


def summary(text: str) -> str:
    """Results first, then their causes, then what every thread was doing in a hang or a crash."""
    results, causes, stacks, depth = [], [], [], 0
    for line in text.splitlines():
        if STACK.match(line):
            stacks.append(line)
            depth = 14 if line.startswith(('Current', 'Thread')) else 0
        elif depth and line.startswith('  File '):
            stacks.append(line)
            depth -= 1
        elif RESULT.match(line):
            results.append(line)
        elif CAUSE.match(line):
            causes.append(line)
    groups = list(dict.fromkeys(results))[:25], list(dict.fromkeys(causes))[:15], stacks[:90]
    return '\n'.join(line[:220] for lines in groups for line in lines)


def main(paths: list[str]) -> None:
    for path in map(Path, paths):
        logs = sorted(path.rglob('*.log')) if path.is_dir() else [path] if path.is_file() else []
        for log in logs:
            if message := summary(log.read_text(encoding='utf-8', errors='replace')):
                escaped = message.replace('%', '%25').replace('\r', '').replace('\n', '%0A')
                print(f'::error title={log.name}::{escaped}')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1:])
