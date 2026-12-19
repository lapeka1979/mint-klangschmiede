"""Ordner überwachen: findet neue Songs (z. B. frische Suno-Downloads)."""

from __future__ import annotations

import os
import time
from pathlib import Path

from .engine import AUDIO_EXT

OUT_SUBDIR = "klangschmiede"


class FolderWatcher:
    """Meldet neue Audiodateien erst, wenn sie fertig geschrieben sind.

    Dateien, die beim Start schon da sind, werden ignoriert. Ausgabedateien der
    Klangschmiede (Unterordner „klangschmiede“, Endung _klangschmiede) auch.
    """

    def __init__(self, folder: str, settle_seconds: float = 2.0):
        self.folder = folder
        self.settle = settle_seconds
        self.seen: set[str] = set(self._candidates())
        self.sizes: dict[str, int] = {}

    def _candidates(self) -> list[str]:
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        out = []
        for n in names:
            p = os.path.join(self.folder, n)
            stem = Path(n).stem
            if (Path(n).suffix.lower() in AUDIO_EXT and os.path.isfile(p)
                    and not stem.endswith(("_klangschmiede", "_klangschmiede_16bit"))
                    and not n.startswith(".")):
                out.append(p)
        return out

    def poll(self) -> list[str]:
        ready = []
        now = time.time()
        for p in self._candidates():
            if p in self.seen:
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            if self.sizes.get(p) == st.st_size and now - st.st_mtime >= self.settle:
                self.seen.add(p)
                self.sizes.pop(p, None)
                ready.append(p)
            else:
                self.sizes[p] = st.st_size
        return sorted(ready)

    @property
    def out_dir(self) -> str:
        return os.path.join(self.folder, OUT_SUBDIR)
