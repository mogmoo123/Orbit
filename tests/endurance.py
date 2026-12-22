"""Bounded WSL endurance pass. Independent temporary sandboxes, no ORCA CPU jobs."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--until', type=float, required=True)
    parser.add_argument('--interval', type=int, default=480)
    parser.add_argument('--log', type=Path, required=True)
    args = parser.parse_args()
    iteration = failures = 0
    while time.time() < args.until - 70:
        start = time.time()
        iteration += 1
        # Reload source modules on each pass so deployed changes are also checked.
        for suite, arguments in (
            ('unit', ['-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-q']),
            ('resume', ['tests/reconnect_cluster.py', '-q']),
        ):
            then = time.time()
            try:
                outcome = subprocess.run([sys.executable, '-B', *arguments], cwd=ROOT, capture_output=True,
                                         timeout=80, text=True, errors='replace')
                passed = outcome.returncode == 0
                output = outcome.stdout + outcome.stderr
            except subprocess.TimeoutExpired:
                output = 'test timeout'
                passed = False
            failures += int(not passed)
            data = dict(iteration=iteration, suite=suite, elapsed=round(time.time()-then,2),
                        timestamp=datetime.now().astimezone().isoformat(), passed=passed)
            if not passed:
                data['error'] = output[-3000:]
            else:
                data['result'] = [line for line in output.splitlines() if line.startswith('Ran ')]
            with args.log.open('a',encoding='utf-8') as log:
                print(json.dumps(data,ensure_ascii=False), file=log, flush=True)
        time.sleep(max(0,min(start+args.interval,args.until-65)-time.time()))
    print(f"Completed {iteration} rounds, {failures} failures")
    return int(failures>0)


if __name__=='__main__':
    sys.exit(main())
