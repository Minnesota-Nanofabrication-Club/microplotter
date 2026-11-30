# Temp working dev docs

Working notes, architecture comparisons, and gap analyses written while bringing up and integrating subsystems. Pages here capture the current state of the code as-read and are intended to be folded into the permanent reference docs or cleared out once the gaps they document are resolved.

- [Piezo firmware vs. web app API](./piezo-api-comparison.md) — how `firmware/pico-piezo/main.py` works, how the web app wraps it (`src/backend/piezo.py`, `src/backend/api.py`, `piezo-panel.js`), and the missing patchwork between them.
- [Plan: connecting the web UI and the piezo board](./piezo-integration-plan.md) — the phased plan for that patchwork: host-side protocol fixes, arming the piezo around a job, hardware validation, and the firmware changes deferred for later.
