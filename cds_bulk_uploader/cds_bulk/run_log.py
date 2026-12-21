"""
upload.log: the log of one upload, kept in its run folder beside preview.md and results.csv.

Every line has the time (UTC). It holds what the run printed after its checks: the plan, whether
it was confirmed, each dataset's result and why the run stopped. It also holds every log line
the uploader writes while the run lasts: each DataSpace call (operation, status, attempt,
seconds), each sign-in, each pause for the hourly limit, each adoption and skipped dataset. The
terminal shows those log lines too, as before.

It holds no secrets and no account: the uploader's log lines carry only operation names,
statuses and timings (docs/uploader.md), and the account named in the confirmation question
is not written here.
"""

from collections.abc import Callable, Iterator, MutableMapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

import click
import structlog

UNLOGGED_FIELDS = ("event", "level", "timestamp")


class RunLog:
    def __init__(self, file: TextIO, clock: Callable[[], datetime]) -> None:
        self._file = file
        self._clock = clock

    def write(self, text: str) -> None:
        """Lines for the log alone."""
        stamp = self._clock().isoformat(timespec="seconds")
        for line in text.strip("\n").splitlines():
            self._file.write(f"{stamp} {line}\n")
        self._file.flush()

    def say(self, text: str = "") -> None:
        """Lines for the terminal and the log."""
        click.echo(text)
        if text.strip():
            self.write(text)

    def __call__(
        self, logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        """A structlog processor: a copy of each log line, then on to the terminal."""
        fields = " ".join(
            f"{name}={value}" for name, value in event_dict.items() if name not in UNLOGGED_FIELDS
        )
        level = event_dict.get("level", method_name)
        self.write(f"{level} {event_dict.get('event', '')} {fields}".rstrip())
        return event_dict


@contextmanager
def run_log(path: Path, clock: Callable[[], datetime]) -> Iterator[RunLog]:
    """Write the run's log to path (appending) until the block ends, then say how it ended."""
    processors = list(structlog.get_config()["processors"])
    with path.open("a", encoding="utf-8") as file:
        log = RunLog(file, clock)
        # Before the last processor, which renders the line for the terminal.
        structlog.configure(processors=[*processors[:-1], log, *processors[-1:]])
        try:
            yield log
        except click.exceptions.Abort:
            log.write("stopped at the prompt: nothing more was sent")
            raise
        except click.ClickException as exc:
            log.write(f"stopped: {exc.format_message()}")
            raise
        except SystemExit as exc:
            log.write(f"finished: exit status {exc.code}")
            raise
        except KeyboardInterrupt:
            log.write("interrupted: run the same upload again to resume")
            raise
        except Exception as exc:
            log.write(f"stopped by an error: {type(exc).__name__}: {exc}")
            raise
        else:
            log.write("finished: exit status 0")
        finally:
            structlog.configure(processors=processors)
