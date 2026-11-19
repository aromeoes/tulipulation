"""Keep DimOS from changing the host at start.

At start DimOS checks host settings (zenoh's locked-memory limit) and, when there is no
terminal to ask in, applies the fixes with `sudo` (`prlimit` on its own process and a file
under /etc). A Tulipulation run must not change the machine it runs on: the checks still run
and are reported in the log, nothing is applied.
"""

from __future__ import annotations


def report_only() -> None:
    from dimos.protocol.service.system_configurator import base

    if getattr(base.configure_system, "_tulipulation", False):
        return
    original = base.configure_system

    def configure_system(checks, check_only: bool = False) -> None:
        original(checks, check_only=True)

    configure_system._tulipulation = True  # type: ignore[attr-defined]
    base.configure_system = configure_system
