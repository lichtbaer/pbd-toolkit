"""Run one adapter with a fresh interpreter, cwd and import path."""

import contextlib
import json
import sys
from pathlib import Path
from time import perf_counter


def main():
    request = json.load(sys.stdin)
    # -I drops the working directory. Import the benchmark adapters from here
    # and toolkit code exclusively from the requested Git snapshot.
    sys.path[:0] = [str(Path.cwd()), str(Path(__file__).parent)]
    start = perf_counter()
    if request["adapter"] == "fork":
        from fork import run

        import pbd_toolkit

        if Path(pbd_toolkit.__file__).resolve().parent != Path.cwd() / "pbd_toolkit":
            raise RuntimeError("Unexpected fork module location")
    else:
        from hbdi import run

    with contextlib.redirect_stdout(sys.stderr):
        result = run(
            Path(request["directory"]), request["names"], tuple(request["whitelist"])
        )
    result["seconds"] = round(perf_counter() - start, 6)
    # Linux getrusage can include the parent's pre-exec high-water mark.
    # Record the high-water mark of this interpreter only, never sum peaks.
    if sys.platform == "linux":
        status = Path("/proc/self/status").read_text().splitlines()
        peak = next(line for line in status if line.startswith("VmHWM:"))
        result["peak_rss_bytes"] = int(peak.split()[1]) * 1024
    elif sys.platform == "darwin":
        import resource

        result["peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    else:
        raise RuntimeError("Benchmark RSS measurement requires Linux or macOS")
    from importlib.metadata import distributions

    result["installed"] = {dist.name: dist.version for dist in distributions()}
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
