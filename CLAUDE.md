# Repository Guidelines

This file contains foundational instructions and conventions for developing in this repository. AI agents and developers must strictly adhere to these rules. The build, the health checks and the pages are described in [README.md](README.md).

## Table of Contents
- [1. Directory Structure](#1-directory-structure)
- [2. Dependencies](#2-dependencies)
- [3. Environment Execution](#3-environment-execution)
- [4. Code Quality & Formatting](#4-code-quality--formatting)
- [5. Language & Documentation Style](#5-language--documentation-style)
- [6. Linting & Validation](#6-linting--validation)
- [7. Security Best Practices](#7-security-best-practices)
- [8. Data Rules](#8-data-rules)
- [9. Error Handling](#9-error-handling)
- [10. Version Control & Committing](#10-version-control--committing)

## 1. Directory Structure
- The `src` directory is strictly reserved for the core logic of the build.
- The static pages (HTML, CSS, JavaScript) live in `web/`; the build copies them into the site.
- The monitored datasets are configured in `config/datasets.toml`.
- Maintain a separate `tests` directory for unit and integration tests to keep the core codebase clean.
- Build output (`build/`) is not committed. The site is deployed as a GitHub Pages artifact.

## 2. Dependencies
- Always maintain a `pyproject.toml` and a `uv.lock` file at the root of the project.
- Any time a new Python dependency is introduced, it must be added to the `dependencies` array in `pyproject.toml` with an exact version.
- After modifying dependencies, always run `uv lock` to update the `uv.lock` file and ensure reproducible builds.
- Browser libraries are loaded from a CDN with an exact version (e.g. `@duckdb/duckdb-wasm@1.32.0`); do not add a JavaScript build step.

## 3. Environment Execution
- Run local scripts and tests with `uv run` (e.g., `uv run python src/main.py`, `uv run pytest`), so that they use the locked dependencies.

## 4. Code Quality & Formatting
- Avoid hardcoding paths without environment checks; use relative paths or standard library path resolution (e.g., `pathlib`).
- Use the standard Python `logging` module instead of `print()` statements for proper log leveling, observability, and debugging.
- Implement Python type hinting (PEP 484) across all function signatures and class definitions to improve readability and catch type errors early.
- Follow PEP 8 style guidelines for Python code.
- In the pages, insert data from `status.json` as text (`textContent`), never as HTML.

## 5. Language & Documentation Style
- **Tone:** Maintain a sober, objective, and professional tone across all documentation (including `README.md`).
- **Vocabulary:** Use only as many adjectives as strictly required. Do not use superlatives (e.g., "fastest", "best", "most") or filler words.
- **Emojis:** Do not use emojis anywhere in the codebase, documentation, or user interfaces.
- **Language:** Everything in the project must be written in English (documentation, markdown files, code comments, variable names, etc.). German proper names keep their original spelling.
- **Table of Contents:** Every markdown file containing more than one paragraph must include a Table of Contents.
- **Docstrings:** All modules, classes, and public functions must include clear, structured docstrings (e.g., Google-style) detailing their purpose, arguments, and return types.
- **License:** The repository has no license file and grants no license for its code or the published data. Do not add a license file or a license statement.

## 6. Linting & Validation
- Code must pass `ruff check` and `uv run pytest` before being finalized.
- Always verify that configuration files (e.g., `.yml`, `.toml` or `.json` files) remain structurally compliant and correctly reflect any changes made to the codebase (such as script renames or moving files).
- A new or changed entry in `config/datasets.toml` is checked against the live repository before it is committed: the file pattern must match its data files and the workflow file must exist.
- Update the dataset and configuration tables of `README.md` together with `config/datasets.toml`.

## 7. Security Best Practices
- Never hardcode secrets, passwords, or API keys in the repository. Always rely on environment variables or the `.env` file, which is listed in `.gitignore`.
- The repository is public. New secret variables are documented by name in the configuration table of `README.md`, never with values.
- Never send personal data such as an email address to an external service, also not in a User-Agent header.

## 8. Data Rules
- The build only reads the dataset repositories; it never writes to them.
- Only public repositories are monitored; the build clones them without credentials.
- Publish only the records of the window and of the configured full tables, unchanged except for the added column `_file_date`. Keep the field `license` of the records.
- Dataset ids are permanent: they name the SQL schemas and the paths of the Parquet files, which may be linked from elsewhere.

## 9. Error Handling
- Use specific exception handling (`try...except` blocks) instead of catching generic `Exception`s where possible, and provide informative error messages.
- An error of one dataset is reported as a check on the dashboard and must not stop the build of the other datasets.

## 10. Version Control & Committing
- Never run `git commit` or `git push`, and never commit or push through GitHub tools or APIs, without the user's explicit approval of that specific commit. Prepare the changes locally, show the diff and the proposed commit message, and wait for approval. Approval of one commit does not extend to later commits.
- Commit messages follow the Conventional Commits format: `type(optional-scope)!: description`.
