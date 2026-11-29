"""Allow `python -m clientSide.gcode`."""

from clientSide.gcode.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
