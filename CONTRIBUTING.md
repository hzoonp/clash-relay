# Contributing

Contributions should preserve deterministic generation, fail-closed pool semantics, source/capability separation, and publication gates.

1. Create a focused branch.
2. Add or update tests with every behavior change.
3. Use only fictional `.invalid.example` hosts and fixture credentials.
4. Run `make check`; run the integration suite when generator/core behavior changes.
5. Update schemas and documentation when declarations change.
6. Never attach a real generated config or subscription URL to a PR or issue.

New services should normally require a declared qualification probe, routing policy, and tests. New Python service branches require an architecture justification.

## Repairing a dependency-update PR

A dependency update is not complete until its exact declaration and hash lock agree.
On the update branch, use the **new version already declared in** `pyproject.toml`.
For example, for a PyYAML update:

```sh
python scripts/refresh_dependency_lock.py PyYAML
python scripts/refresh_dependency_lock.py PyYAML --write
python scripts/audit_supply_chain.py
```

This previews, then replaces **only that package's existing lock block**. It uses pip
to download (not install) exact-version wheels for Linux x64 CPython 3.11/3.12/3.13
and Windows x64 CPython 3.12, unions their SHA-256 hashes, and preserves other pins
and platform markers. Requires Python 3.11+ and pip. Use a clean interpreter, the same
pip version, and a reviewed, fixed wheelhouse for reproducible offline output:
add `--wheelhouse /path/to/wheels` to both commands. Otherwise it uses the PyPI
index; review wheel provenance before approving new hashes. No supported wheel means
the command fails without updating the lock. Missing or changed transitive requirements
need a separate, reviewed pin and wheel hashes; the helper does not resolve or upgrade
the rest of the dependency tree.

Commit the lock on the same update branch. Require the existing clean Linux and
Windows hash-verified installs, `pip check`, and the supply-chain audit before merging.
A local hash refresh is not evidence that all target interpreters installed successfully.
