"""Inspect MSG storage indices and sizes independently of extract-msg.

The OLE directory is read without extracting stream contents. This prevents a
parser's sequential attachment/recipient iterator from silently hiding gaps.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from pbd_toolkit.core import skip_counters

_Path = tuple[str, ...]
_STORAGE = re.compile(r"__(attach|recip)_version1\.0_#([0-9a-f]{8})", re.I)
_EMBEDDED = "__substg1.0_3701000d"
_MAX_INDEX = 2047


@dataclass
class MsgLayout:
    storages: dict[_Path, list[str]] = field(default_factory=dict)
    sizes: dict[_Path, int] = field(default_factory=dict)

    @classmethod
    def from_file(cls, file_path: str) -> MsgLayout:
        import olefile

        with olefile.OleFileIO(
            file_path, raise_defects=olefile.DEFECT_INCORRECT
        ) as ole:
            return cls.from_directory(
                ole.listdir(streams=False, storages=True),
                (
                    (path, ole.get_size(path))
                    for path in ole.listdir(streams=True, storages=False)
                ),
            )

    @classmethod
    def from_directory(
        cls,
        storages: Iterable[Sequence[str]],
        streams: Iterable[tuple[Sequence[str], int]],
    ) -> MsgLayout:
        by_parent: dict[_Path, list[str]] = defaultdict(list)
        sizes: dict[_Path, int] = defaultdict(int)
        for path in storages:
            lowered = tuple(part.lower() for part in path)
            if lowered:
                by_parent[lowered[:-1]].append(path[-1])
        for path, size in streams:
            lowered = tuple(part.lower() for part in path)
            for i in range(1, len(lowered)):
                sizes[lowered[:i]] += size
        return cls(dict(by_parent), dict(sizes))

    def indices(self, prefix: _Path, kind: str) -> list[str]:
        entries: dict[int, str] = {}
        malformed = False
        for name in self.storages.get(prefix, []):
            if not name.lower().startswith(f"__{kind}_version1.0_"):
                continue
            match = _STORAGE.fullmatch(name)
            if match is None:
                malformed = True
                continue
            index = int(match[2], 16)
            if index > _MAX_INDEX or index in entries:
                malformed = True
                continue
            entries[index] = name
        ordered = sorted(entries)
        if ordered != list(range(len(ordered))):
            malformed = True
        if malformed:
            label = "attachment" if kind == "attach" else "recipient"
            skip_counters.record_skip(f"msg_{label}_index_invalid")
        return [entries[index] for index in ordered]

    def attachment_size(self, prefix: _Path, name: str) -> int:
        return self.sizes.get((*prefix, name.lower()), 0)

    @staticmethod
    def child_prefix(prefix: _Path, name: str) -> _Path:
        return (*prefix, name.lower(), _EMBEDDED)
