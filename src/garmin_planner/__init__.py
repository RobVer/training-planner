"""Design structured training plans and schedule them on Garmin Connect."""


def main() -> None:
    import sys

    from .cli import main as cli_main

    sys.exit(cli_main())
