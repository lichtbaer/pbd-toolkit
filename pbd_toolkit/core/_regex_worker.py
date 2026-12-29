"""Private stdlib-only helper, launched with Python -I -S by regex_runtime."""

import json
import re
import sys


def _evaluate(line: bytes) -> None:
    search, expression, flags, text = json.loads(line)
    # Keep compiler debug output off the response pipe.
    pattern = re.compile(expression, flags & ~int(re.DEBUG))
    if search:
        if pattern.search(text) is not None:
            print("1", flush=True)
    else:
        for match in pattern.finditer(text):
            # Return only positions. Send each hit before looking for the next
            # one, which can itself time out. Labels and validation stay local.
            groups = (i for i, (start, _) in enumerate(match.regs[1:]) if start >= 0)
            print(match.start(), match.end(), *groups, flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    while request := sys.stdin.buffer.readline():
        _evaluate(request)
        del request
