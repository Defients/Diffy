"""Compatibility imports for pre-Dïffy integrations; uses canonical modules.

Aliases are lazy so importing the old name does not initialize platform/UI code
or create a second set of enum classes, physics systems, or application state.
"""
import importlib
import importlib.abc
import importlib.util
import sys
import diffy

from diffy import APP_ID, APP_NAME, SCHEMA_VERSION, __version__

__path__ = diffy.__path__


class _LegacyAlias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self):
        self._canonical_specs = {}

    def find_spec(self, fullname, path=None, target=None):
        # runpy needs a source loader for "python -m zwoop". Our search
        # path already points at the canonical entry point.
        if not fullname.startswith("zwoop.") or fullname == "zwoop.__main__":
            return None
        canonical = "diffy." + fullname[len("zwoop."):]
        spec = importlib.util.find_spec(canonical)
        if spec is None:
            return None
        return importlib.util.spec_from_loader(fullname, self,
            is_package=spec.submodule_search_locations is not None)

    def create_module(self, spec):
        canonical = "diffy." + spec.name[len("zwoop."):]
        module = importlib.import_module(canonical)
        self._canonical_specs[id(module)] = module.__spec__
        return module

    def exec_module(self, module):
        module.__spec__ = self._canonical_specs.pop(id(module))


if not any(type(f).__name__ == "_LegacyAlias" for f in sys.meta_path):
    sys.meta_path.insert(0, _LegacyAlias())
