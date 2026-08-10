from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from config import Settings
from utils.save_excel import append_record_output, load_checkpoint, save_output


LOGGER = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    defaults = Settings()
    parser = argparse.ArgumentParser(
        description="Keep category/country/city Excel folders synced from checkpoint.csv."
    )
    parser.add_argument("--checkpoint", type=Path, default=defaults.checkpoint_file)
    parser.add_argument("--output", type=Path, default=defaults.output_file)
    parser.add_argument(
        "--state",
        type=Path,
        default=defaults.output_file.parent / "live_export_state.json",
    )
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument(
        "--skip-initial-full",
        action="store_true",
        help="Process new checkpoint rows only. Use after a recent full export.",
    )
    return parser.parse_args()


def configure_logging() -> None:
    Settings().log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(
                Settings().log_file.parent / "live_export.log", encoding="utf-8"
            ),
            logging.StreamHandler(),
        ],
    )


def main() -> None:
    args = parse_args()
    configure_logging()
    while True:
        try:
            sync_once(
                checkpoint_file=args.checkpoint.resolve(),
                output_file=args.output.resolve(),
                state_file=args.state.resolve(),
                initial_full=not args.skip_initial_full,
            )
        except Exception:
            LOGGER.exception("Live export sync failed")

        if args.once:
            return
        time.sleep(max(args.interval, 5.0))


def sync_once(
    checkpoint_file: Path,
    output_file: Path,
    state_file: Path,
    initial_full: bool,
) -> None:
    records = load_checkpoint(checkpoint_file)
    state = _load_state(state_file)
    checkpoint_key = str(checkpoint_file)
    exported_rows = int(state.get("exported_rows", 0) or 0)

    if state.get("checkpoint_file") != checkpoint_key or exported_rows > len(records):
        exported_rows = 0

    if exported_rows == 0 and initial_full:
        save_output(records, output_file)
        _save_state(state_file, checkpoint_key, len(records))
        LOGGER.info("Full live export synced %s checkpoint rows", len(records))
        return

    if len(records) <= exported_rows:
        LOGGER.info("Live export already current at %s checkpoint rows", exported_rows)
        return

    current_row = exported_rows
    for record in records[exported_rows:]:
        append_record_output(record, output_file)
        current_row += 1
        if current_row % 25 == 0:
            _save_state(state_file, checkpoint_key, current_row)

    _save_state(state_file, checkpoint_key, current_row)
    LOGGER.info(
        "Live export added %s checkpoint rows (%s total)",
        current_row - exported_rows,
        current_row,
    )


def _load_state(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _save_state(path: Path, checkpoint_file: str, exported_rows: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "checkpoint_file": checkpoint_file,
        "exported_rows": exported_rows,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


if __name__ == "__main__":
    main()
