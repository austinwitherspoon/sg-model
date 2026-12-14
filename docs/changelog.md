# Changelog

All notable changes to sg-model are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/),
and the project uses [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- `SGModel` base class for defining Shotgun entity models.
- `SGModel.find` and `SGModel.find_one`, which load linked entities as models (including cyclic links) and validate
  everything once all data is loaded.
- `SGModel.create`, `update`, `delete`, and `revive`. Created models take every value Shotgun returns, including
  their `id`.
- `update` sends only the fields that changed, unless a model sets `update_changed_fields_only=False`.
- `sg_model.batch` for creating, updating, deleting, and reviving many entities at once.
- `SGModelError` base exception.
- Model equality compares own field values and linked entities by Shotgun type and id, without following cycles.
- Model dumps serialize linked entities as `type`, `id`, and an optional `name`, including cyclic links.
