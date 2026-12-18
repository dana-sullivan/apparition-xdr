import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

from simulator.simulate import main

ROOT = Path(__file__).resolve().parents[1]


def project_data_dir() -> Path:
    path = ROOT / "data" / f"pytest-{uuid.uuid4().hex}"
    path.mkdir(parents=True)
    return path


def test_simulator_refuses_remote_url():
    assert main(["--base-url", "http://example.com", "--actions", "1", "--interval", "0.2"]) == 2


def test_simulator_runs_against_loopback():
    data_dir = project_data_dir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "APPARITION_DATA_DIR": str(data_dir),
        "APPARITION_HOST": "127.0.0.1",
        "APPARITION_PORT": str(port),
        "APPARITION_SIM_DELAY_MS": "0",
        "APPARITION_ALLOW_REMOTE_BIND": "0",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "apparition"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            if proc.poll() is not None:
                raise AssertionError(proc.stdout.read())
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=0.5) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError("server did not start")
        code = main(
            [
                "--base-url",
                f"http://127.0.0.1:{port}",
                "--actions",
                "4",
                "--interval",
                "0.2",
                "--max-seconds",
                "30",
                "--seed",
                "3",
            ]
        )
        assert code == 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        shutil.rmtree(data_dir, ignore_errors=True)


def test_launcher_refuses_public_bind():
    data_dir = project_data_dir()
    env = os.environ.copy()
    env["APPARITION_HOST"] = "0.0.0.0"
    env["APPARITION_ALLOW_REMOTE_BIND"] = "0"
    env["APPARITION_DATA_DIR"] = str(data_dir)
    result = subprocess.run(
        [sys.executable, "-m", "apparition"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    shutil.rmtree(data_dir, ignore_errors=True)
    assert result.returncode == 2
    assert "Refusing to bind" in result.stderr
