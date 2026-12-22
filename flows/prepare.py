# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Stage BMAD script dependencies once, outside the agent's network sandbox."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("_bmad/scripts/render_skill.py", "_bmad/method/scripts/tickets.py",
           "_bmad/method/scripts/spec_lint.py", "_bmad/scripts/resolve_config.py",
           "_bmad/scripts/resolve_customization.py", "_bmad/scripts/list_templates.py",
           ".agents/skills/bmad-agent-po/scripts/read_store.py",
           ".agents/skills/bmad-agent-po/scripts/memlog.py",
           ".agents/skills/bmad-facilitate/scripts/progress.py")


def dependencies(script):
    header = script.read_text().split("# /// script\n", 1)[1].split("# ///\n", 1)[0]
    return tomllib.loads("\n".join(line.removeprefix("# ") for line in header.splitlines())).get("dependencies", [])


def prepare():
    directory = Path(".hgsdlc/bmad-uv").resolve()
    wheels = directory / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    (directory / "python").write_text(f"{sys.version_info.major}.{sys.version_info.minor}\n")
    requirements = sorted({req for path in SCRIPTS for req in dependencies(ROOT / path)})
    source = os.environ.get("BMAD_WHEELHOUSE")
    if source:
        # Keep the agent independent of any paths outside the RUN.
        import shutil
        for wheel in Path(source).glob("*.whl"):
            shutil.copyfile(wheel, wheels / wheel.name)
    else:
        pip = [sys.executable, "-m", "pip"]
        if not importlib.util.find_spec("pip"):
            pip = ["uv", "run", "--no-project", "--python", sys.executable,
                   "--with", "pip", "python", "-m", "pip"]
        subprocess.run([*pip, "download", "--disable-pip-version-check", "--only-binary=:all:",
                        "--dest", str(wheels), *requirements], check=True, timeout=120)
    # Test offline dependency resolution. Role activation happens inside each AI attempt.
    for script in SCRIPTS:
        subprocess.run(["bash", "-ec", '. "$1" && uv run --no-cache "$2" --help',
                        "preflight", ROOT / "flows/bmad-offline.sh", ROOT / script],
                       stdout=subprocess.DEVNULL, check=True, timeout=60)


if __name__ == "__main__":
    prepare()
