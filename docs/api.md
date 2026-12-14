# API reference

Everything listed here is public, and can be imported from the top-level `sg_model` package.

```{eval-rst}
.. autoclass:: sg_model.SGModel
   :members: find, find_one, create, update, delete, revive
   :exclude-members: model_config

.. autofunction:: sg_model.batch

.. autoclass:: sg_model.Filter
   :members:

.. autoclass:: sg_model.FilterField
   :members:

.. autoclass:: sg_model.Mapped

.. autofunction:: sg_model.mapped_field

.. autoexception:: sg_model.SGModelError
```
