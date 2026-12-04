# Code reference

These pages are generated from the code by `make api-docs`, so they always
describe it as it is. The Python pages are built by
[Sphinx autodoc](https://www.sphinx-doc.org/en/master/usage/extensions/autodoc.html)
with [sphinx-markdown-builder](https://github.com/liran-funaro/sphinx-markdown-builder)
(configuration in `docs/sphinx/conf.py`); the HTTP routes and JavaScript pages
come from the Flask route table and the JSDoc comments
(`scripts/gen_api_docs.py`). The test suite fails when code is undocumented or a page is
out of date. How to write the comments: [Contributing](../contributing.md).

- [HTTP routes](./http-api.md): every route the web service answers
- [Python: hardware backend](./python-backend.md): `src/backend/`
- [Python: SVG and G-code](./python-gcode.md): `src/clientSide/gcode/`
- [Python: web application](./python-web.md): `src/clientSide/web/`, camera, Python client
- [Python: desktop application](./python-desktop.md): the Qt application
- [JavaScript modules](./javascript.md): the page's scripts
