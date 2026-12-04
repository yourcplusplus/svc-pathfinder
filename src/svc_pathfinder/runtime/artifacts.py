"""Large tool-output spill: serialize, threshold, write, hash, read on demand."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_THRESHOLD_BYTES = 50 * 1024
_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def serialize_tool_data(data: Any) -> bytes:
    """Canonical serialization used for the size threshold and the file payload."""
    return json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")


@dataclass(frozen=True)
class ArtifactRef:
    path: Path
    sha256: str
    size_bytes: int


class ArtifactStore:
    def __init__(
        self, root: str | Path, threshold_bytes: int = DEFAULT_THRESHOLD_BYTES
    ) -> None:
        self.root = Path(root)
        self.threshold_bytes = threshold_bytes

    def maybe_store(self, run_id: str, name: str, data: Any) -> ArtifactRef | None:
        if data is None:
            return None
        payload = serialize_tool_data(data)
        if len(payload) <= self.threshold_bytes:
            return None
        safe_run = _SAFE_RE.sub("_", run_id) or "run"
        safe_name = _SAFE_RE.sub("_", name) or "artifact"
        digest = hashlib.sha256(payload).hexdigest()
        path = self.root / safe_run / f"{safe_name}-{digest[:12]}.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return ArtifactRef(path=path, sha256=digest, size_bytes=len(payload))

    @staticmethod
    def read(ref: str | Path) -> bytes:
        return Path(ref).read_bytes()
