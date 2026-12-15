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

The two distributions share a repository and have independent versions.
Build both from the repository root with `python -m build` and
`python -m build judges`. Install them locally with `pip install . ./judges`.
For Judges alone, use `pip install ./judges`.

- Nimble uses the root project, the existing release pipeline and `vX.Y.Z` tags.
  Release the first split version of Nimble before publishing Judges so users
  can upgrade from the bundled Nimble 0.5.0.
- Judges uses `judges/pyproject.toml`. Set its version in
  `judges/src/bespokelabs/judges/_version.py` and publish a GitHub release
  tagged `judges-vX.Y.Z` at that commit. The workflow verifies the tag against
  the built wheel before uploading the wheel and source distribution.

The [Publish PyPI workflow](https://github.com/bespokelabsai/bespokelabs-python/actions/workflows/publish-pypi.yml)
also supports a manual retry on the release tag. The publishing credential
must have permission to publish the selected PyPI project. For Judges, set
`BESPOKE_LABS_JUDGES_PYPI_TOKEN` or use the shared publishing credential.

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

`judges/src/bespokelabs/judges/` is the handwritten client for `/v1/judges`.
Keep it independent of Nimble. Neither distribution should ship a shared
`bespokelabs/__init__.py` or a root `py.typed` file.

The client repeats a call only when that cannot do the work twice:

- Any call after a 429, 503 or 529 answer, which the API gives before a call does any work.
- Any call that could not connect, because it sent nothing.
- Reads and decisions after a timeout, a 502 or a 504. A decision is safe to repeat because it
  carries an Idempotency-Key, and the API returns the first decision for a key it has seen.

Keep that rule in both `Judges` and `AsyncJudges`. A batch, a calibrate call, a new judge or a
label that timed out may have run, so the client never repeats it.

The tests run offline, against a fake API, without Prism or credentials:

```sh
PYTHONPATH=judges/src python -m pytest judges/tests
```
