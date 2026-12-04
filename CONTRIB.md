# Contributing to the microplotter software

This file is the developer guide: where code goes, how to document it, and
how to check your work. It is also a page of the documentation site
([Contributing](https://minnesota-nanofabrication-club.github.io/microplotter/contributing.html)),
which includes this file as it is, so edit it here.

Setup, commands and deployment are in the
[README](https://github.com/Minnesota-Nanofabrication-Club/microplotter/blob/main/README.md) and
[Development and deployment](https://minnesota-nanofabrication-club.github.io/microplotter/development.html).

## Before you push

```sh
make test        # tests, including the documentation check below
make api-docs    # regenerate the code reference after changing docstrings or routes
make docs        # read the result at http://localhost:3000
```

`make test` fails if any module, class or function has no docstring, or if
the generated code reference in `docs/src/reference/` is out of date. Commit
the regenerated pages together with the code.

## Where code goes

| You are changing… | Put it in | Rule |
| --- | --- | --- |
| Talking to a board (GRBL, Duet, Pico) | `src/backend/machine/`, `src/backend/piezo.py` | Board specifics stay behind `Controller` / `PiezoBoard`; nothing outside `backend` parses GRBL replies or firmware output |
| Anything that uses both boards, or alignment | `src/backend/hardware.py` (`Hardware`) | The one place where motion and piezo meet (stop, zero from marker, arming for a job) |
| A hardware HTTP route | `src/backend/api.py` | Routes only validate the request, call one `Hardware` method and return JSON |
| SVG → G-code, reading G-code | `src/clientSide/gcode/` | No hardware, no Flask |
| Design, files, camera routes | `src/clientSide/web/api.py` | Same thin-route rule |
| The page | `src/clientSide/web/templates/`, `static/js/` | State lives on the server; the page shows it and sends requests |
| A plan, comparison or gap analysis | `docs/src/` under *Temp working dev docs* | Fold into the reference pages once settled |
| Something not done yet | `TODO.md` | Not as a code comment |

## Documenting code

The code reference on the documentation site is generated from the comments
in the code by `make api-docs`: Sphinx autodoc (with sphinx-markdown-builder,
configured in `docs/sphinx/conf.py`) writes the Python pages as Markdown for
mdBook, and `scripts/gen_api_docs.py` writes the HTTP routes and JavaScript
pages. What you write in a docstring is what readers of the site see.

### Python

Every module, class, function and method has a docstring, private ones
(`_name`) included. `__init__` does not: the class docstring says how to
construct the object.

```python
def move_to(self, x: float | None, y: float | None, z: float | None, feed: float) -> None:
    """Move to a position in work coordinates at ``feed`` mm/min; None leaves an axis where it is.

    Raises :class:`MachineError` when not connected. Moves are sent as GRBL
    jog commands, so soft limits apply and :meth:`jog_cancel` stops them.
    """
```

* **First line:** one sentence that fits on the line. For an action, say what
  it does ("Move to …", "Store a file …"); for a value or a getter, say what
  it is ("The connected controller …", "Names of the researcher folders …").
* **Units** every time a number has one: mm, mm/min, s, ms, Hz, %.
* **Errors:** "Raises :class:`FileError` when …" for every exception a caller
  should handle.
* **Then** a blank line and whatever a newcomer needs: what the arguments
  mean, what comes back, threading rules, why it works this way.
* **Markup** (reStructuredText, which Sphinx reads; it fails the build on
  broken markup such as a misaligned table):
  ````code```` for names and values, `:class:`Name``, `:func:`name``,
  `:meth:`name``, `:mod:`package.module`` (`~` shows only the last part), a
  paragraph ending in `::` followed by an indented block for examples, and
  `===` simple tables. Bullets with `*`.
* **Module docstrings** say what the module is for and how its parts fit,
  and are the first thing in the file.
* Type hints on every function signature; `from __future__ import annotations`
  at the top of each module.

### HTTP routes

A route's docstring becomes its row in the generated
[HTTP routes](https://minnesota-nanofabrication-club.github.io/microplotter/reference/http-api.html) page.
Give what it does and the request body:

```python
@hardware_api.put("/alignment")
def alignment_set():
    """Change the start offset: ``{"offset_x", "offset_y"}`` in mm (either may be omitted)."""
```

When you add or change a route, also update the hand-written
[Web API](https://minnesota-nanofabrication-club.github.io/microplotter/web-api.html) page
(`docs/src/web-api.md`), which has the response shapes and examples.

### JavaScript

Each module in `static/js/` starts with a `/** … */` comment saying what part
of the page it runs. Exported classes and functions and their public methods
have a JSDoc comment; private methods (`_name`) get one when they are not
obvious.

```js
/**
 * Show a design returned by the API.
 * @param {object} design
 * @param {boolean} refit  zoom to fit afterwards
 */
setDesign(design, refit = false) {
```

### Comments inside code

Explain **why**, not what: the reason for a delay, a hardware quirk, a
non-obvious order of operations, the bug a check prevents. Delete code rather
than commenting it out (git keeps it).

## Writing human-friendly code

* Spell names out (`feed`, `offset_x`, `researcher`), and keep the words the
  user interface uses, so a control, its API field and its setting have the
  same name.
* Error messages are for the person at the machine: say what is wrong and what
  to do ("Connect to the machine first", "Choose the piezo board's port first"),
  not exception names.
* Short functions that do one thing; return early instead of nesting.
* No magic numbers: a named constant with its unit (`POLL_INTERVAL = 0.25`,
  documented as seconds).
* Lines up to 120 characters.
* Everything that changes behaviour gets a test in `tests/`, using the GRBL and
  piezo simulators (port `sim`) so it runs without hardware, on laptops and on
  the Pi during every deployment.

## Documentation site

The site is an mdBook in `docs/`; `docs/src/SUMMARY.md` is the table of
contents. Pages are plain Markdown. The *Code reference* pages are generated —
never edit them by hand. This file and the README are the repository's front
pages; the book links to them rather than copying them.
