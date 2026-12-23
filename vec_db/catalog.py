"""Owner-scoped embedded collections on a trusted local filesystem."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .storage import VecDB
from .records import Collection
from .compaction import compact, current, generation_lock
from .storage.files import publish, write_json


def component(value):
    """Restrict names to one ordinary directory component."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value):
        raise ValueError("Invalid collection or owner name")
    return value


class Catalog:
    """Bind one trusted identity to its own named datasets."""

    def __init__(self, root, *, owner):
        self.directory = Path(root) / "collections" / component(owner)
        self.directory.mkdir(parents=True, exist_ok=True)

    def names(self):
        """List complete collections for this owner."""
        return sorted(path.name for path in self.directory.iterdir()
                      if not path.name.startswith(".") and (path / "config.json").is_file())

    def create(self, name, *, dim, capacity=10000, space="cosine", **options):
        """Validate the requested store before publishing the directory."""
        target = self.directory / component(name)
        if target.exists():
            raise FileExistsError(name)
        if space not in {"cosine", "ip", "l2"}:
            raise ValueError("Unsupported metric")
        config = {"dim": dim, "capacity": capacity, "space": space, **options}
        with TemporaryDirectory(dir=self.directory, prefix=".create-") as staging:
            path = Path(staging)
            with VecDB(path / "data", **config):
                write_json(path / "config.json", config)
            publish(path, target)
        return self.open(name)

    def open(self, name):
        """Use the stored schema without guessing parameters from the caller."""
        path = self.directory / component(name)
        config = json.loads((path / "config.json").read_text("utf8"))
        with generation_lock(path):
            return Collection(current(path), config)

    def compact(self, name):
        """Compact a closed collection under exclusive generation ownership."""
        path = self.directory / component(name)
        config = json.loads((path / "config.json").read_text("utf8"))
        return compact(path, config)
