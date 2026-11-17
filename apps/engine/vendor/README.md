# Reviewed wheels

This directory holds small, reviewed wheels that keep engine installs
binary-only and reproducible. `pyproject.toml` points uv at them through
`[tool.uv.sources]`, and `uv.lock` records their hashes.

## `jstyleson-0.0.2-py3-none-any.whl`

- Upstream project: <https://github.com/linjackson78/jstyleson>
- Upstream release commit: `a6d3cc14329d69f4e2c74cd057c0d4a61f1c9bec`
- License: MIT; `jstyleson-LICENSE.txt` is copied from the upstream repository
- PyPI source: `jstyleson-0.0.2.tar.gz`
- PyPI upload time: `2016-06-21T14:38:54.305660Z`
- Source SHA-256:
  `680003f3b15a2959e4e6a351f3b858e3c07dd3e073a0d54954e34d8ea5e1308e`
- Wheel SHA-256:
  `6f8d2cc2741f419b78366352b086417dab124b296dae4fe45f91d52726f0b6d8`

`extruct` needs `jstyleson`, and the upstream release has no wheel, so without
this file an install would build the sdist with an unpinned build backend. The
checked-in universal wheel was built twice from the verified sdist, and both
builds were byte-identical, using:

```bash
shasum -a 256 jstyleson-0.0.2.tar.gz
# Must equal 680003f3b15a2959e4e6a351f3b858e3c07dd3e073a0d54954e34d8ea5e1308e.
uv venv --seed --python 3.14.6 <temporary-venv>
<temporary-venv>/bin/python --version
# Must report Python 3.14.6 exactly.
<temporary-venv>/bin/python -m pip install --force-reinstall \
  --only-binary=:all: --require-hashes \
  -r vendor/jstyleson-build-requirements.txt
SOURCE_DATE_EPOCH=1466519934 \
  <temporary-venv>/bin/python -m pip wheel \
  --no-cache-dir --no-index --no-deps --no-build-isolation \
  --wheel-dir <temporary-output> \
  jstyleson-0.0.2.tar.gz
```

The Python patch version and both build-tool wheels are fixed. The final wheel
must still be built in two independent temporary environments, compare equal
with `cmp`, and reproduce the SHA-256 above in both output directories. The
hash is the release gate, not the recipe alone.

Do not replace this artifact without re-verifying the upstream source hash,
pinning the build toolchain, reproducing the wheel twice, updating this record,
running `uv lock` and running the engine tests.
