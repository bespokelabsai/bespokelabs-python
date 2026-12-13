## Setting up the environment

### With Rye

We use [Rye](https://rye.astral.sh/) to manage dependencies because it will automatically provision a Python environment with the expected Python version. To set it up, run:

```sh
$ ./scripts/bootstrap
```

Or [install Rye manually](https://rye.astral.sh/guide/installation/) and run:

```sh
$ rye sync --all-features
```

You can then run scripts using `rye run python script.py` or by activating the virtual environment:

```sh
$ rye shell
# or manually activate - https://docs.python.org/3/library/venv.html#how-venvs-work
$ source .venv/bin/activate

# now you can omit the `rye run` prefix
$ python script.py
```

### Without Rye

Alternatively if you don't want to install `Rye`, you can stick with the standard `pip` setup by ensuring you have the Python version specified in `.python-version`, create a virtual environment however you desire and then install dependencies using this command:

```sh
$ pip install -r requirements-dev.lock
```

## Modifying/Adding code

Most of the SDK is generated code. Modifications to code will be persisted between generations, but may
result in merge conflicts between manual patches and changes from the generator. The generator will never
modify the contents of the `src/bespokelabs/nimble/lib/` and `examples/` directories.

## Adding and running examples

All files in the `examples/` directory are not modified by the generator and can be freely edited or added to.

```py
# add an example to examples/<your-example>.py

#!/usr/bin/env -S rye run python
…
```

```sh
$ chmod +x examples/<your-example>.py
# run the example against your api
$ ./examples/<your-example>.py
```

## Using the repository from source

If you’d like to use the repository from source, you can either install from git or link to a cloned repository:

To install via git:

```sh
$ pip install git+ssh://git@github.com/bespokelabsai/bespokelabs-python.git
```

Alternatively, you can build from source and install the wheel file:

Building this package will create two files in the `dist/` directory, a `.tar.gz` containing the source files and a `.whl` that can be used to install the package efficiently.

To create a distributable version of the library, all you have to do is run this command:

```sh
$ rye build
# or
$ python -m build
```

Then to install:

```sh
$ pip install ./path-to-wheel-file.whl
```

## Running tests

The generated tests in `tests/api_resources` need a [mock server](https://github.com/stoplightio/prism)
that serves the routes in `tests/fixtures/openapi.yml`. `./scripts/test` starts one if none is running.

```sh
# you will need npm installed
$ ./scripts/mock tests/fixtures/openapi.yml
```

```sh
$ ./scripts/test
```

## Linting and formatting

This repository uses [ruff](https://github.com/astral-sh/ruff) and
[black](https://github.com/psf/black) to format the code in the repository.

To lint:

```sh
$ ./scripts/lint
```

To format and fix all ruff issues automatically:

```sh
$ ./scripts/format
```

## Publishing and releases

The distribution name is `bespokelabs-nimble`; the repository remains
`bespokelabsai/bespokelabs-python`. Before publishing the first release from
this repository under that name, make sure the publishing credential has
access to the existing `bespokelabs-nimble` PyPI project and include the
breaking migration notes from the README in the release notes. The existing
`0.1.0` release provides a different standalone client API. Use the release
pipeline to select the next version; do not overwrite an existing release.

Changes made to this repository via the automated release PR pipeline should publish to PyPI automatically. If
the changes aren't made through the automated pipeline, you may want to make releases manually.

### Publish with a GitHub workflow

You can release to package managers by using [the `Publish PyPI` GitHub action](https://www.github.com/bespokelabsai/bespokelabs-python/actions/workflows/publish-pypi.yml). This requires a setup organization or repository secret to be set up.

### Publish manually

If you need to manually release a package, you can run the `bin/publish-pypi` script with a `PYPI_TOKEN` set on
the environment.

## Nimble resource maintenance

The Nimble resource is a handwritten extension of the existing generated SDK. It uses the
same base client. This repository now builds the `bespokelabs-nimble` distribution.
The gateway contract lives at `POST /v1/nimble/systemone` (operation ID `nimble_system_one`).
Before regenerating with Stainless, add this operation and its question/answer schemas to
the upstream OpenAPI input, or preserve the Nimble resource, types, and `_client.py` wiring.
This checkout does not contain the upstream Stainless configuration. Before regenerating,
update that configuration to use distribution name `bespokelabs-nimble` and module path
`bespokelabs.nimble`; generated files must remain under `src/bespokelabs/nimble/`.
Do not generate `src/bespokelabs/__init__.py` or a root `py.typed` file: the root
is shared with Curator and Sandbox. No regeneration is claimed by this change.

For testing alongside the current Curator and Sandbox releases, install built wheels
into the same virtual environment. Those releases still ship a regular root package,
which can hide this SDK's namespace portion when it is installed from a separate
editable source directory. A complete transition to editable namespace packages
also requires removing the root `__init__.py` from those projects.

Offline Nimble tests do not require Prism, API credentials, or a running model:

```bash
PYTHONPATH=src python -m pytest tests/test_nimble.py
```

The fixture in `tests/fixtures/nimble-systemone.json` is the first recorded response from
[Bespoke Nimble's smoke test](https://github.com/bespokelabsai/nimble/blob/f136b3f75721fda4ea961f73993cc50b08488835/docs/assets/modal-serving-smoke.json).

## Hosted judges client maintenance

`src/bespokelabs/judges/` is a handwritten client for `/v1/judges`. Stainless does
not generate it, so keep it when you regenerate the SDK. It ships in the
`bespokelabs-nimble` distribution as its own namespace portion. Do not add a
shared `bespokelabs/__init__.py` or a root `py.typed` file for it.

The client repeats a call only when that cannot do the work twice:

- Any call after a 429, 503 or 529 answer, which the API gives before a call does any work.
- Any call that could not connect, because it sent nothing.
- Reads and decisions after a timeout, a 502 or a 504. A decision is safe to repeat because it
  carries an Idempotency-Key, and the API returns the first decision for a key it has seen.

Keep that rule in both `Judges` and `AsyncJudges`. A batch, a calibrate call, a new judge or a
label that timed out may have run, so the client never repeats it.

The tests run offline, against a fake API, without Prism or credentials:

```sh
PYTHONPATH=src python -m pytest tests/test_judges.py tests/test_package_namespace.py
```
