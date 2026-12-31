"""Local JSON read/write. Writes are atomic: temporary file, then os.replace."""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)


class CorruptFile(ValueError):
    pass


def load(path, default):
    """Missing -> default. Corrupt -> raise for portfolio files, warn and default for caches."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    try:
        return json.loads(text)
    except ValueError as exc:
        if path.name.startswith("portfolio"):
            raise CorruptFile(f"{path} is not valid JSON; refusing to reset it") from exc
        log.warning("%s is not valid JSON; using the default", path)
        return default


def _write(path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def dumps(obj, indent=None) -> str:
    separators = (",", ":") if indent is None else None
    return json.dumps(obj, allow_nan=False, ensure_ascii=False, sort_keys=True,
                      indent=indent, separators=separators)


def save(path, obj, indent=None) -> None:
    _write(path, dumps(obj, indent) + "\n")


def save_lines(path, mapping: dict) -> None:
    """Valid JSON with one top-level key per line, so daily diffs stay small."""
    lines = [f"{json.dumps(key, ensure_ascii=False)}:{dumps(mapping[key])}"
             for key in sorted(mapping)]
    _write(path, "{\n" + ",\n".join(lines) + "\n}\n")
