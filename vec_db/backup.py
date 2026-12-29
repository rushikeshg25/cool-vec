"""Offline copy and verification of v2 collections and SQL-paired services."""
import argparse
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet
from sqlalchemy import inspect, select, text

from .compaction import check_contents, current, generation_lock
from .records import Collection
from .storage import VecDB
from .storage.wal import position


def _bound(path):
    base, sequence, end, rows, _, binding = position(path / "wal.json")
    return {"id": binding["id"], "base": base, "sequence": sequence,
            "end": end, "rows": rows}


def _hashes(path):
    hashes = {}
    for entry in path.rglob("*"):
        if entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
            raise ValueError("Unexpected backup entry")
        if entry.is_file():
            with entry.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256")
                hashes[str(entry.relative_to(path))] = digest.hexdigest()
    return hashes


def _tables():
    from .models import Base  # pylint: disable=import-outside-toplevel
    return {t.name: t for t in Base.metadata.sorted_tables}


def _dump(sql, target, dataset):
    cipher = Fernet(os.environ["COOL_VEC_BACKUP_KEY"])
    tables = _tables()
    with sql.connect() as conn, target.open("wb") as stream:
        if conn.scalar(select(tables["vector_dataset"].c.dataset_id)) != dataset:
            raise ValueError("SQL and vector dataset mismatch")
        # An offline export can precede the first startup of the binary-capable service.
        if not inspect(conn).has_table("binary_vectors"):
            tables.pop("binary_vectors")
        for name, table in tables.items():
            result = conn.execution_options(stream_results=True).execute(select(table))
            for group in result.mappings().partitions(256):
                rows = [dict(row) for row in group]
                if name == "binary_vectors":
                    for row in rows:
                        row["data"] = row["data"].hex()
                if name == "users":
                    for row in rows:
                        if row["distance_algo"] is not None:
                            row["distance_algo"] = row["distance_algo"].name
                data = json.dumps([dataset, name, rows], default=str)
                stream.write(cipher.encrypt(data.encode()) + b"\n")


def _load(sql, source, dataset):
    cipher = Fernet(os.environ["COOL_VEC_BACKUP_KEY"])
    tables = _tables()
    with sql.begin() as conn, source.open("rb") as stream:
        if inspect(conn).get_table_names():
            raise ValueError("Restore requires an empty SQL database")
        tables["users"].metadata.create_all(conn)
        for line in stream:
            identity, name, rows = json.loads(cipher.decrypt(line.strip()))
            if identity != dataset:
                raise ValueError("Mixed SQL backup")
            if name == "binary_vectors":
                for row in rows:
                    row["data"] = bytes.fromhex(row["data"])
            if name == "metadata":
                for row in rows:
                    if row["created_at"]:
                        row["created_at"] = datetime.fromisoformat(row["created_at"])
            conn.execute(tables[name].insert(), rows)
        if conn.scalar(select(tables["vector_dataset"].c.dataset_id)) != dataset:
            raise ValueError("Missing SQL dataset")
        if conn.dialect.name == "postgresql":
            for name in ("users", "metadata", "vector_dataset"):
                conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), "
                                  f"COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {name}"))


def _copy(source, data, sql):
    active = current(source) if sql is None else source
    check_contents(active)
    with (active / "vectors.bin").open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_contents(active)
        recovery = _bound(active)
        if sql is None:
            data.mkdir()
            for name in ("config.json", "current.json"):
                file = source / name
                if file.is_symlink():
                    raise ValueError("Unexpected collection link")
                if file.exists():
                    shutil.copyfile(file, data / name)
            shutil.copytree(active, data / active.name)
            return {**recovery, "generation": active.name}
        if (active / "records.db").exists():
            raise ValueError("Use collection mode for a local registry")
        shutil.copytree(active, data)
        _dump(sql, data / "metadata.enc", recovery["id"])
        return {**recovery, "generation": None}


def _validate(data, manifest):
    generation = manifest["generation"]
    active = current(data) if generation else data
    if generation and generation != active.name:
        raise ValueError("Mixed collection generations")
    if any(manifest[k] != v for k, v in _bound(active).items()):
        raise ValueError("Recovery position mismatch")
    if generation:
        if not (active / "records.db").exists() or not (active / "registry.json").exists():
            raise ValueError("Missing collection registry")
        with Collection(active, json.loads((data / "config.json").read_text("utf8"))):
            pass
    else:
        identity = json.loads((active / "embedding.json").read_text("utf8"))
        with VecDB(active, dim=identity["dimension"], identity=identity, defer_index=True):
            pass


def export(source, destination, sql=None):
    """Lock the active generation and publish only a complete backup."""
    source, destination = Path(source), Path(destination)
    if destination.exists() or destination.is_symlink() or source.resolve() in (
            destination.resolve().parents):
        raise ValueError("Use a new destination outside the store")
    with TemporaryDirectory(dir=destination.parent) as directory, generation_lock(source):
        root = Path(directory)
        data = root / "data"
        manifest = _copy(source, data, sql)
        _validate(data, manifest)
        manifest.update(version=1, files=_hashes(data))
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
        root.rename(destination)


def restore(source, destination, sql=None):
    """Verify before touching a new installation. Never overwrite a store."""
    source, destination = Path(source), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    manifest = json.loads((source / "manifest.json").read_text("utf8"))
    if manifest["version"] != 1 or bool(manifest["generation"]) != (sql is None):
        raise ValueError("Incorrect backup version or restore mode")
    if _hashes(source / "data") != manifest["files"]:
        raise ValueError("Missing, mixed or damaged backup files")
    with TemporaryDirectory(dir=destination.parent) as directory:
        data = Path(directory) / "data"
        shutil.copytree(source / "data", data)
        if _hashes(data) != manifest["files"]:
            raise ValueError("Copy verification failed")
        _validate(data, manifest)
        if sql is not None:
            _load(sql, data / "metadata.enc", manifest["id"])
            (data / "metadata.enc").unlink()
        data.chmod(0o700)
        data.rename(destination)


def main():
    """Load SQL credentials only when the service option is selected."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("export", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--service", action="store_true")
    args = parser.parse_args()
    sql = None
    if args.service:
        from .database import db  # pylint: disable=import-outside-toplevel
        sql = db.engine
    action = export if args.operation == "export" else restore
    action(args.source, args.destination, sql)


if __name__ == "__main__":
    main()
