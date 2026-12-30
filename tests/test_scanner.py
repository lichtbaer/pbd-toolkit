"""Discovery, validation and logging with scoped scanner settings."""

import concurrent.futures
import logging
from pathlib import Path
from unittest.mock import patch

import pytest

from pbd_toolkit.core.config import ScanConfig
from pbd_toolkit.core.scanner import FileInfo, FileScanner, ScanResult


@pytest.fixture
def scanner(temp_dir):
    return FileScanner(ScanConfig(path=temp_dir))


class TestFileScanner:
    """Tests for FileScanner class."""

    def test_file_scanner_initialization(self, real_config):
        """Test FileScanner can be initialized."""
        settings = real_config.scan
        scanner = FileScanner(settings, runtime=real_config.runtime)
        assert scanner.scan_config is settings
        assert scanner._logger is real_config.logger
        assert scanner._extension_counts == {}
        assert scanner._errors == {}

    def test_legacy_config_is_unwrapped_on_entry(self, real_config):
        scanner = FileScanner(real_config)
        assert scanner.scan_config == real_config.scan
        assert scanner._logger is real_config.logger
        assert all(value is not real_config for value in vars(scanner).values())

    def test_scan_only_settings_enable_local_images(self, temp_dir):
        (Path(temp_dir) / "photo.raw").write_bytes(b"image")
        (Path(temp_dir) / "excluded.raw").write_bytes(b"image")
        settings = ScanConfig(
            path=temp_dir, image_privacy=True, exclude_patterns=("excluded.raw",)
        )
        result = FileScanner(settings).scan(temp_dir)
        assert result.files_processed == 1
        assert result.excluded_files == 1
        assert not result.unsupported_extensions

    def test_scan_empty_directory(self, scanner, temp_dir):
        """Test scanning an empty directory."""
        result = scanner.scan(temp_dir)

        assert isinstance(result, ScanResult)
        assert result.total_files_found == 0
        assert result.files_processed == 0
        assert result.extension_counts == {}
        assert result.errors == {}

    def test_scan_with_files(self, scanner, temp_dir):
        """Test scanning directory with files."""
        # Create test files
        (Path(temp_dir) / "test1.txt").write_text("test content")
        (Path(temp_dir) / "test2.pdf").write_text("pdf content")
        (Path(temp_dir) / "test3.docx").write_text("docx content")

        result = scanner.scan(temp_dir)

        assert result.total_files_found == 3
        assert ".txt" in result.extension_counts
        assert ".pdf" in result.extension_counts
        assert ".docx" in result.extension_counts
        assert result.extension_counts[".txt"] == 1
        assert result.extension_counts[".pdf"] == 1
        assert result.extension_counts[".docx"] == 1

    def test_scan_with_callback(self, scanner, temp_dir):
        """Test scanning with file callback."""
        # Create test file
        test_file = Path(temp_dir) / "test.txt"
        test_file.write_text("test content")

        processed_files = []

        def callback(file_info: FileInfo):
            processed_files.append(file_info.path)

        result = scanner.scan(temp_dir, file_callback=callback)

        assert len(processed_files) == 1
        assert str(test_file) in processed_files
        assert result.files_processed == 1

    def test_scan_with_stop_count(self, scanner, temp_dir):
        """Test scanning with stop_count limit."""
        # Create multiple test files
        for i in range(10):
            (Path(temp_dir) / f"test{i}.txt").write_text("content")

        result = scanner.scan(temp_dir, stop_count=5)

        assert result.total_files_found == 5
        assert result.files_processed == 5

    def test_progress_and_errors_use_runtime_translator_only_for_display(
        self, real_config, temp_dir
    ):
        (Path(temp_dir) / "readme.txt").write_text("test")
        real_config.verbose = True
        real_config._ = lambda msg: f"[de] {msg}"

        def fail(_file):
            raise OSError("Permission denied")

        scanner = FileScanner(real_config.scan, runtime=real_config.runtime)
        with patch("pbd_toolkit.core.scanner.tqdm") as progress:
            result = scanner.scan(temp_dir, file_callback=fail)

        assert progress.call_args.kwargs["desc"] == "[de] Processing files"
        assert progress.call_args.kwargs["unit"] == "[de] file"
        progress.return_value.set_postfix.assert_called_once_with(
            {"[de] processed": 0, "[de] errors": 1}
        )
        message = "Callback error: OSError: Permission denied"
        assert list(result.errors) == [message]
        logged = real_config.logger.handlers[0].messages(logging.ERROR)
        assert logged[0].startswith(f"[de] {message}: ")

    def test_scan_error_tracking(self, temp_dir):
        """A missing root must be reported even without a runtime logger."""
        missing = str(Path(temp_dir) / "missing")
        result = FileScanner(ScanConfig(path=missing)).scan(missing)
        assert result.unreadable_directories == [missing]
        assert result.errors == {"Directory not readable": [missing]}

    def test_scan_callback_raises_exception(self, scanner, temp_dir):
        """Test that callback exceptions are caught and tracked as errors."""
        test_file = Path(temp_dir) / "test.txt"
        test_file.write_text("content")

        def failing_callback(file_info: FileInfo):
            raise RuntimeError("Callback failed intentionally")

        result = scanner.scan(temp_dir, file_callback=failing_callback)

        assert len(result.errors) > 0
        assert result.files_processed == 0
        assert "Callback error" in str(list(result.errors.keys())[0])

    def test_scan_validation_failure_tracked(self, temp_dir):
        (Path(temp_dir) / "valid.txt").write_text("content")
        rejected = Path(temp_dir) / "rejected.txt"
        rejected.write_text("x" * 2048)
        settings = ScanConfig(path=temp_dir, max_file_size_mb=0.001)
        result = FileScanner(settings).scan(temp_dir)

        assert result.total_files_found == 2
        assert result.files_processed == 1
        assert list(result.errors.values()) == [[str(rejected)]]
        assert "File too large" in next(iter(result.errors))

    def test_scan_with_subdirectory(self, scanner, temp_dir):
        """Test scanning directory with subdirectories."""
        subdir = Path(temp_dir) / "subdir"
        subdir.mkdir()
        (Path(temp_dir) / "root.txt").write_text("root")
        (subdir / "nested.txt").write_text("nested")

        result = scanner.scan(temp_dir)

        assert result.total_files_found == 2
        assert result.extension_counts[".txt"] == 2

    def test_symlink_pointing_outside_the_root_is_rejected(self, scanner, temp_dir):
        """Real ScanConfig.validate_file_path: a symlink escaping the root is an error."""
        outside = Path(temp_dir).parent / f"outside-{Path(temp_dir).name}"
        outside.mkdir()
        try:
            (outside / "secret.txt").write_text("secret")
            (Path(temp_dir) / "inside.txt").write_text("ok")
            (Path(temp_dir) / "link.txt").symlink_to(outside / "secret.txt")

            result = scanner.scan(temp_dir)

            assert result.total_files_found == 2
            assert result.files_processed == 1
            assert any("traversal" in key.lower() for key in result.errors)
        finally:
            import shutil

            shutil.rmtree(outside, ignore_errors=True)

    def test_file_info_creation(self):
        """Test FileInfo dataclass."""
        file_info = FileInfo(path="/test/file.txt", extension=".txt", size_mb=1.5)

        assert file_info.path == "/test/file.txt"
        assert file_info.extension == ".txt"
        assert file_info.size_mb == 1.5

    def test_scan_result_creation(self):
        """Test ScanResult dataclass."""
        result = ScanResult(
            total_files_found=10,
            files_processed=8,
            extension_counts={".txt": 5, ".pdf": 3},
            errors={"error1": ["file1.txt"]},
        )

        assert result.total_files_found == 10
        assert result.files_processed == 8
        assert result.extension_counts[".txt"] == 5
        assert result.extension_counts[".pdf"] == 3
        assert "error1" in result.errors
        assert "file1.txt" in result.errors["error1"]

    @pytest.mark.parametrize(
        ("max_pending", "warning"),
        [
            (1, "Failed to drain pending futures"),
            (2, "Failed to wait for pending futures at scan end"),
        ],
    )
    def test_scan_logs_future_wait_failures(
        self, real_config, temp_dir, max_pending, warning
    ):
        """The scan limit decides when to wait. Both branches use the run logger."""
        (Path(temp_dir) / "test.txt").write_text("content")
        settings = ScanConfig(path=temp_dir, max_pending_futures=max_pending)
        scanner = FileScanner(settings, runtime=real_config.runtime)
        future = concurrent.futures.Future()
        future.set_result(None)

        with patch("concurrent.futures.wait", side_effect=OSError("wait failed")):
            result = scanner.scan(temp_dir, file_callback=lambda _: future)

        assert result.files_processed == 1
        warnings = real_config.logger.handlers[0].messages(logging.WARNING)
        assert warnings[0] == f"{warning}: OSError: wait failed"
