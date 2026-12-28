"""Local data from the examples must stay outside Git."""
from pathlib import Path
import shutil
import subprocess


def test_untracked_storage(tmp_path):
    """Use a fresh repository so global user ignores cannot hide regressions."""
    shutil.copyfile(Path(__file__).resolve().parents[1] / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "-q"], check=True, cwd=tmp_path)
    expected = {"local/vectors.bin", "local/hnsw.index", "local/wal.json", "local/redo-0.log",
                "catalog/collections/a/docs/config.json", "collections/a/docs/data/records.db",
                "collections/a/docs/generation-ab/part-123.bin", "local/embedding.json",
                "local/deleted-9.json", "local/segments.json.tmp", "data/example/custom"}
    for name in expected | {"vec_db/records.py", "tests/fixtures/vectors.bin"}:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic", encoding="utf8")
    result = subprocess.run(
        ["git", "-c", "core.excludesFile=/dev/null", "ls-files", "--others",
         "--ignored", "--exclude-standard"], cwd=tmp_path, check=True,
        capture_output=True, text=True)
    assert set(result.stdout.splitlines()) == expected
