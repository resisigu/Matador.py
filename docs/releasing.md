# Publishing Matador.py

The distribution is named `Matador.py` (PyPI normalizes this to `matador-py`), while the Python import is `matador`. As of 2026-12-29 the PyPI JSON endpoint returned 404 for matador-py; this does not reserve the name or guarantee acceptance.

## Pre-release checklist

- [ ] Verify the existing MIT license and package metadata.
- [ ] Test against an actual invited bot in a private test server using the [manual test bot](https://github.com/resisigu/Matador.py/tree/main/tests) (message, command sync, interactions, reconnect, model shapes).
- [ ] Verify the experimental file upload encoding and other incomplete response schemas.
- [ ] Set the version in pyproject.toml and matador/__init__.py consistently.
- [ ] Run the test suite and build/check the distributions.
- [ ] Decide whether to make this currently private GitHub repository public. PyPI distribution visibility is independent.

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
python -m build
python tests/check_distribution.py dist
python -m twine check dist/*
```

The tests directory is kept in GitHub for CI and is excluded from both the wheel and source distribution. CI and the publish workflow inspect the built archives before publication.

## Trusted Publishing (recommended)

1. Sign in to your PyPI account and configure a pending Trusted Publisher for a new project, or add one to the existing project.
2. Set the project to Matador.py, owner to resisigu, repository to Matador.py, workflow to publish.yml, and environment to pypi.
3. Create the GitHub Actions environment named `pypi` and optionally require a reviewer.
4. Manually dispatch **Publish to PyPI** on the main branch only after the checklist is complete. It builds, validates and publishes the package using a short-lived OIDC credential. Do not put a persistent PyPI API token in GitHub.

Alternatively, if you have a PyPI project/API token, use `python -m twine upload dist/*` and enter credentials securely. Never commit or paste the token into source or command history.

After publication check the project page and install in a fresh virtual environment:

```bash
python -m pip install --pre Matador.py
python -c "import matador; print(matador.__version__)"
```

The existing repository MIT license is preserved. No PyPI upload has been performed.
