# Changelog

All notable downstream changes to sg-model are listed here.

## Unreleased

## 0.1.0 - 2026-12-14

### Added

- Async query, save, delete, revive, and batch operations using `sg-utils` 0.2.0 or later's `AsyncShotgun` client.
- Initial release of typed Shotgun entity models, queries, filtering, and create, update, delete, revive, and batch operations.

### Fixed

- Resolve function-local forward references when async queries are scheduled as tasks.
