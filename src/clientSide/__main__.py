"""Allow `python -m clientSide`."""

from clientSide.app import run

if __name__ == "__main__":
    raise SystemExit(run())
