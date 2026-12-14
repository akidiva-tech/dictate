"""The one place adapters run external programs.

Rules from the spec: argument lists only (never ``shell=True``), always a timeout, and
the exit code is always checked by the caller through ``CommandResult.ok``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from dictate.core.errors import ProviderTimeout, ProviderUnavailable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: bytes
    stderr: bytes

    @property
    def ok(self) -> bool:
        return self.returncode == 0


async def run_command(
    args: Sequence[str],
    *,
    timeout_s: float,
    stdin: bytes | None = None,
    capture: bool = True,
) -> CommandResult:
    """Run ``args`` and return its result.

    ``capture=False`` discards stdout/stderr. WHY: ``xclip -i`` forks a background
    process to keep owning the clipboard; if that child inherits our pipes,
    ``communicate()`` would wait for it forever.
    """
    pipe = asyncio.subprocess.PIPE if capture else asyncio.subprocess.DEVNULL
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=pipe,
            stderr=pipe,
        )
    except FileNotFoundError as exc:
        raise ProviderUnavailable(args[0], "program not found on PATH") from exc
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(stdin), timeout_s)
    except TimeoutError as exc:
        await _kill(process)
        raise ProviderTimeout(args[0], timeout_s) from exc
    except asyncio.CancelledError:
        await _kill(process)
        raise
    return CommandResult(process.returncode or 0, stdout or b"", stderr or b"")


async def _kill(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            return
        await process.wait()
