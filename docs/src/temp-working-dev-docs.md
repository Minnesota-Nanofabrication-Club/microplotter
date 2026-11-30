# Temp working dev docs

Working notes, architecture comparisons, and gap analyses written while bringing up and integrating subsystems. Pages here capture the current state of the code as-read and are intended to be folded into the permanent reference docs or cleared out once the gaps they document are resolved.

- [Piezo firmware vs. web app API](./piezo-api-comparison.md) — how `firmware/pico-piezo/main.py` works, how the web app wraps it (`src/clientSide/piezo.py`, `src/clientSide/web/api.py`, `piezo-panel.js`), and the missing patchwork between them.
