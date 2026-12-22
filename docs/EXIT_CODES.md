# Exit Codes

The pbD Toolkit uses standardized exit codes to indicate the result of execution. This allows scripts and automation tools to programmatically determine the outcome.

## Exit Code Definitions

| Code | Constant | Description |
|------|----------|-------------|
| 0 | `EXIT_SUCCESS` | Success - Analysis completed without errors |
| 1 | `EXIT_GENERAL_ERROR` | General error - Unspecified error occurred |
| 2 | `EXIT_INVALID_ARGUMENTS` | Invalid arguments - Command-line arguments are invalid or missing |
| 3 | `EXIT_FILE_ACCESS_ERROR` | File access error - Cannot access files or directories |
| 4 | `EXIT_CONFIGURATION_ERROR` | Configuration error - Configuration is invalid or a requested detection engine is not available |
| 5 | `EXIT_FINDINGS_ABOVE_THRESHOLD` | Findings gate - at least one finding at or above the `--fail-on-severity` level was found (the scan itself succeeded) |

## Usage Examples

### Bash Script
```bash
#!/bin/bash
pbd-toolkit scan /data --regex --ner

case $? in
    0) echo "Analysis completed successfully" ;;
    1) echo "General error occurred" ;;
    2) echo "Invalid arguments" ;;
    3) echo "File access error" ;;
    4) echo "Configuration error" ;;
    5) echo "Findings at or above the severity threshold" ;;
esac
```

### Python Script
```python
import subprocess

from core import constants

result = subprocess.run(
    ["pbd-toolkit", "scan", "/data", "--regex", "--ner"],
    capture_output=True
)

if result.returncode == 0:
    print("Success")
elif result.returncode == constants.EXIT_CONFIGURATION_ERROR:
    print("Configuration error")
elif result.returncode == constants.EXIT_FINDINGS_ABOVE_THRESHOLD:
    print("PII above the configured severity threshold was found")
else:
    print(f"Error: {result.returncode}")
```

## When Each Code is Used

### EXIT_SUCCESS (0)
- Analysis completed successfully
- All files processed (or stopped at stop-count)
- Files that failed, or that an engine could only partly analyse, do **not** change the exit
  code. They are listed as errors in the summary, the log and the output metadata
- Output files written successfully

### EXIT_GENERAL_ERROR (1)
- Unexpected errors during processing
- Output file writing failed
- Other unhandled exceptions

### EXIT_INVALID_ARGUMENTS (2)
- Missing required `scan <path>` argument
- Invalid path (does not exist, not a directory, not readable)
- Neither `--regex` nor `--ner` specified
- Invalid output format specified

### EXIT_FILE_ACCESS_ERROR (3)
- Currently not used (reserved for future use)
- Could be used for permission errors, file corruption, etc.

### EXIT_CONFIGURATION_ERROR (4)
- A requested detection engine is not available, e.g. its package or model is missing. The
  scan is not started, because it would report the data types of that engine as absent
- Configuration file parsing failed
- Invalid configuration settings
- Missing required dependencies

### EXIT_FINDINGS_ABOVE_THRESHOLD (5)
- Only when `--fail-on-severity <LEVEL>` is given (directly or via a profile such as `ci` or `credentials`)
- The scan completed and output was written, but at least one finding has severity `LEVEL` or higher
- Intended as a CI/CD gate: treat it as "PII found", not as a tool failure

## Implementation

Exit codes are defined in `core/constants.py`:

```python
EXIT_SUCCESS = 0
EXIT_GENERAL_ERROR = 1
EXIT_INVALID_ARGUMENTS = 2
EXIT_FILE_ACCESS_ERROR = 3
EXIT_CONFIGURATION_ERROR = 4
EXIT_FINDINGS_ABOVE_THRESHOLD = 5
```

And used in `core/cli.py` via Typer:

```python
import typer

from core import constants

# On error:
raise typer.Exit(code=constants.EXIT_CONFIGURATION_ERROR)

# On success:
raise typer.Exit(code=constants.EXIT_SUCCESS)
```

## Best Practices

1. **Always check exit codes** in automation scripts
2. **Use constants** instead of magic numbers
3. **Document exit codes** in your scripts
4. **Handle each code appropriately** based on your use case
