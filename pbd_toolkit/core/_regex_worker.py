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
            # The named outer group closes last, even with nested captures.
            # Return its index as a compact wire ID, never inner capture data.
            if match.start() != match.end():
                print(match.start(), match.end(), match.lastindex or 0, flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    while request := sys.stdin.buffer.readline():
        _evaluate(request)
        del request
