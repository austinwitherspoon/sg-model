# Changelog

- Added optional SQLAlchemy-style filter expressions while retaining normal Shotgun filters.

All notable changes to sg-model are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/),
and the project uses [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- `SGModel` base class for defining Shotgun entity models.
- `SGModel.find` and `SGModel.find_one`, which load linked entities as models (including circular links) and validate
  everything once all data is loaded.
- `SGModel.create`, `update`, `delete`, and `revive`. Created models pick up every value Shotgun returns, including
  their new `id`.
- `update` sends only the fields that changed, unless a model sets `update_changed_fields_only=False`.
- `sg_model.batch` for creating, updating, deleting, and reviving many entities at once.
- `SGModelError` base exception.
- Model equality (`==`) compares a model's own field values and compares linked entities by Shotgun entity type and
  `id`, without following circular links.
- Model dumps (`model_dump()` and `model_dump_json()`) replace linked entities with short link dictionaries (`type`,
  `id`, and an optional `name`), including circular links.
