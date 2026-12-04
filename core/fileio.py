"""Small file helpers."""
from __future__ import annotations

import os
import time


def replace_with_retry(src, dst, attempts: int = 8, delay: float = 0.05) -> None:
    """os.replace, retried briefly: on Windows an antivirus/indexer scan or OneDrive
    sync can hold the target open for a moment (PermissionError / WinError 5)."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay * (attempt + 1))
