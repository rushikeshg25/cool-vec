"""Exercise the promotion script with a local registry double."""
import os
from pathlib import Path
import subprocess


def test_docker_gate(tmp_path):
    """No promotion on failure or stale completion. Retry reuses the revision."""
    for name, body in {
        "git": "echo $GITHUB_SHA",
        "gh": "echo $CURRENT",
        "docker": """
        if [ "$2" = build ]; then
            echo built >> builds
            echo "Digest: sha256:$GITHUB_SHA$GITHUB_SHA" > "$7"
        elif [ "$3" = inspect ]; then
            if [ -e "$4" ]; then cat "$4"; else echo 'not found'; exit 1; fi
        else
            echo "$6" > "$5"
        fi""",
    }.items():
        script = tmp_path / name
        script.write_text("#!/bin/sh\n" + body, encoding="utf8")
        script.chmod(0o700)
    new, old = "a"*32, "b"*32

    def run(sha, result="success", ref="refs/heads/main"):
        env = {"PATH": str(tmp_path) + ":" + os.environ["PATH"], "CHECKS": result,
               "GITHUB_REF": ref, "GITHUB_SHA": sha, "CURRENT": new,
               "GITHUB_REPOSITORY": "demo", "IMAGE": "demo"}
        return subprocess.run(["bash", Path(".github/publish.sh").resolve()],
                              env=env, cwd=tmp_path, check=False).returncode

    assert run(old, "failure") != 0
    assert not (tmp_path / "builds").exists()
    assert run(new) == run(old) == run(new) == 0
    assert run(old, ref="refs/tags/v1.2.3") == 0
    assert (tmp_path / "demo:latest").read_text("utf8").strip() == "demo@sha256:" + new*2
    assert (tmp_path / "demo:1.2.3").read_text("utf8").strip() == "demo@sha256:" + old*2
    assert (tmp_path / "builds").read_text("utf8").count("built") == 2
