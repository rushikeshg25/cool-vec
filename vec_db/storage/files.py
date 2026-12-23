"""Atomic file publication for the single database writer."""
import json
import os


def publish(temp, destination):
    """Replace a synced file and persist the directory entry."""
    os.replace(temp, destination)
    directory = os.open(destination.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def write_json(path, value):
    """Leave the previous document intact until its replacement is durable."""
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf8") as output:
        json.dump(value, output, sort_keys=True)
        output.flush()
        os.fsync(output.fileno())
    publish(temp, path)
