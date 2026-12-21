import os
import shlex
import shutil
import sys
import subprocess
import time
from pathlib import Path
from app.core.cancel import PipelineCancelled, check_cancelled, register_process, unregister_process

# Ensure standard Windows CLI installations are discoverable even if terminal PATH hasn't reloaded
if os.name == "nt":
    _extra_paths = [
        str(Path(sys.executable).parent),
        r"C:\Program Files\Amazon\AWSCLIV2",
        r"C:\Terraform",
        r"C:\Program Files\Docker\Docker\resources\bin",
    ]
    for _p in _extra_paths:
        if os.path.exists(_p) and _p.lower() not in os.environ.get("PATH", "").lower():
            os.environ["PATH"] = f"{_p};{os.environ.get('PATH', '')}"


def tool_exists(name: str) -> bool:
    return shutil.which(name) is not None


def run_command(cmd: list[str], cwd: Path | None = None, timeout: int = 180, env: dict | None = None, stdin_path: Path | None = None) -> dict:
    started = time.perf_counter()
    display_command = " ".join(shlex.quote(x) for x in cmd)
    check_cancelled()
    try:
        launch_cmd = cmd
        executable = shutil.which(cmd[0]) if cmd else None
        if executable:
            resolved = [executable, *cmd[1:]]
            # Windows CreateProcess cannot launch .cmd/.bat wrappers directly
            # when shell=False. Invoke only the resolved wrapper through cmd.exe;
            # subprocess.list2cmdline preserves argument boundaries safely.
            if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat"}:
                launch_cmd = ["cmd.exe", "/d", "/s", "/c", subprocess.list2cmdline(resolved)]
            else:
                launch_cmd = resolved
        stdin_handle = Path(stdin_path).open("rb") if stdin_path else None
        proc = None
        try:
            proc = subprocess.Popen(
                launch_cmd,
                cwd=str(cwd) if cwd else None,
                stdin=stdin_handle,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, **(env or {})},
            )
            register_process(proc)
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                stdout, stderr = proc.communicate()
                check_cancelled()
                return {
                    "command": display_command,
                    "ok": False,
                    "returncode": -1,
                    "stdout": (stdout or "")[-12000:],
                    "stderr": f"Timed out after {timeout}s",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                }
        finally:
            if proc is not None:
                unregister_process(proc)
            if stdin_handle:
                stdin_handle.close()
        check_cancelled()
        return {
            "command": display_command,
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": (stdout or "")[-12000:],
            "stderr": (stderr or "")[-12000:],
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        }
    except PipelineCancelled:
        raise
    except Exception as e:
        check_cancelled()
        return {
            "command": display_command,
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": str(e),
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        }
