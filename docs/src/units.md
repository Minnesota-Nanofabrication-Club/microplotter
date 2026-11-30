# Units and coordinates

Every length in the software is in millimetres on the stage. This page
describes how an SVG drawing becomes stage millimetres, how stage millimetres
become motor motion, and how the coordinate systems relate.

## The stage

The microplotter's stage is 100 × 100 mm, and larger stages will follow. The
stage size is set in the preview's **Stage** menu (100, 150, 200 or 300 mm
square) or as any size in the Export tab (*Stage width*, *Stage height*; the
`bed_width` and `bed_height` settings). It is used to

- draw the stage and its grid in both previews,
- scale designs in *Fit to the active area* mode, and
- warn when a program leaves the stage.

The stage size does not limit the machine: travel limits are enforced by the
controller (GRBL soft limits, `$20=1` with `$130`/`$131`; RepRapFirmware
`M208`).

## Coordinate systems

| System | Origin | Used by |
| --- | --- | --- |
| Machine coordinates | The homing position (or wherever the controller started) | Limits, homing; `MPos` in GRBL status reports |
| Work coordinates | The point set with **Set XY zero here** / **Set zero** (`G10 L20 P1`) | Programs, jogs, **Move to**, the position readout; `WPos` |
| Stage coordinates in the previews | Bottom-left corner of the stage, X right, Y up | Drawing; identical to work coordinates |

A program's coordinates are work coordinates, so a job starts relative to the
work origin. Placing the work origin at the bottom-left corner of the
substrate makes the previews correspond to the substrate.

## From SVG to millimetres

SVG lengths can carry a unit (`mm`, `cm`, `in`, `pt`, `pc`) or none. A number
without a unit is a CSS pixel, 1/96 inch = 0.2646 mm. The drawing's internal
coordinates (*user units*) are related to the page size by the `viewBox`:

```xml
<svg width="20mm" height="20mm" viewBox="0 0 20 20">   <!-- 1 user unit = 1 mm -->
<svg width="100" height="50" viewBox="0 0 100 50">     <!-- 1 user unit = 1 px = 0.2646 mm -->
```

The *SVG units* setting (`svg_unit`) chooses how the converter reads them:

| Setting | Meaning | Use for |
| --- | --- | --- |
| As declared in the SVG (`auto`) | The SVG's own units; unitless numbers are pixels | Files from Inkscape and other tools that store real sizes |
| 1 SVG unit = 1 mm (`mm`) | One user unit is one millimetre, whatever `width`/`height` say | Drawings made in millimetres but saved without units, e.g. by scripts |

A design that comes out 3.78 times too small (96 / 25.4) was drawn in
millimetres but saved as pixels; *1 SVG unit = 1 mm* corrects it. A drawing
whose units are unknown is scaled to the stage with *Fit to the active area*.

## Placement on the stage

| Setting | Effect |
| --- | --- |
| Scaling: Physical size | The design keeps its size from the step above, multiplied by *Scale* |
| Scaling: Fit to the active area | The design is scaled, keeping its proportions, to fill the stage minus *Margin* on every side, and centred (**Fit SVG to stage** selects this) |
| Align | Physical size only: the SVG page's bottom-left corner (*Page corner*) or the drawing's own bottom-left corner (*Design bounding box*) is placed at the offset |
| Offset X, Y | Moves the design away from the work origin |
| Flip Y | SVG's Y axis points down and the machine's up; flipping keeps the design the right way round |

The SVG preview draws the original SVG with exactly this placement, so it
shows where the design lands before and after conversion.

## From millimetres to motion

The G-code contains millimetres (`G21`). The controller converts them to
motor steps with its steps-per-millimetre setting:

| Controller | Setting | Example |
| --- | --- | --- |
| GRBL | `$100`, `$101`, `$102` (X, Y, Z steps/mm) | `$100=80` |
| Duet 3 / RepRapFirmware | `M92 X… Y… Z…` in `config.g` | `M92 X80 Y80 Z400` |

steps/mm = (motor steps per revolution × microstepping) / travel per revolution.
A 200-step motor at 16 microsteps on a 2 mm-pitch lead screw gives
200 × 16 / 2 = 1600 steps/mm.

The setting is checked by drawing a square of known size (for example
`examples/calibration.svg`, whose outline is 10 mm) and measuring it; if it
measures *m* instead of *n* millimetres, the new value is old × *n* / *m*.
Speeds (`F`) are in mm/min, and the controller's maximum rates (`$110`–`$112`,
`M203`) and accelerations (`$120`–`$122`, `M201`) apply on top.
