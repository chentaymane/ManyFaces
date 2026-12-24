# Contributing to ManyFaces

A useful first contribution is to follow the [quick start](README.md#quick-start) on a fresh machine. If a step is unclear, propose a wording change or [open an issue](https://github.com/chentaymane/ManyFaces/issues/new/choose).

## Make a change

1. Fork the repository and create a branch for one change.
2. For dashboard work, start in [web/](web/). For the API and browser integrations, see [antidetect/](antidetect/). The optional native helpers are the Go [storage scanner](cmd/manyfaces-storage/) and the Rust [snapshot archiver](crates/manyfaces-snapshot/).
3. Use disposable profiles for testing. Before starting the server, set `ANTIDETECT_DATA_DIR` to an empty directory outside your normal profile data.
4. Add a regression test when fixing a bug. Run the relevant checks below from the repository root.
5. Open a pull request describing the problem, what changed, and how you checked it. For UI changes, include a screenshot with sample data.

## Check your work

| Change | Check |
| --- | --- |
| Documentation | Preview the Markdown and follow the links and commands you changed. |
| Python | `python -m unittest discover -s tests -v` |
| Dashboard | `node --check web/app.js` and the [optional browser tests](docs/guide.md#development) |
| Storage scanner | `go test ./...` with Go 1.22 or newer |
| Snapshot archiver | `cargo test --manifest-path crates/manyfaces-snapshot/Cargo.toml` with Rust 1.88 or newer |

Both helpers have a Python fallback. A change to one must keep the other's results the same; `tests/test_storage.py` and `tests/test_snapshots.py` check both when the helper is built.

Keep credentials, cookies, exports, and local databases out of issues and commits.
