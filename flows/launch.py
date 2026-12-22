"""Materialize only platform packages named by the current node. No project installers."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def fail(message):
    raise SystemExit("HALT: " + message)


def hashes(root):
    if not root.is_dir() or root.resolve() != root:
        fail(f"Missing package or symlink: {root}")
    result = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            fail(f"Unexpected package entry: {p}")
        if p.is_file():
            result[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def checkout(run):
    projects = [p for p in run.iterdir() if p.is_dir() and not p.name.startswith(".")
                and (p / ".git").exists()]
    if len(projects) != 1 or projects[0].is_symlink():
        fail("Expected one HGSDLC checkout")
    repo = projects[0]
    output = repo / "_bmad-output"
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        fail("Invalid _bmad-output")
    return repo


def select(repo, requested):
    output = repo / "_bmad-output"
    choices = sorted(x.name for x in output.glob("initiative-*") if x.is_dir())
    if not requested and len(choices) == 1:
        requested = choices[0]
    if not requested or not re.fullmatch(r"initiative-[\w-]+", requested):
        fail("Select initiative-<slug> explicitly")
    folder = output / requested
    if folder.resolve() != folder:
        fail("Unexpected initiative link")
    if folder.exists():
        if not (folder / "tickets/tickets.toml").is_file():
            fail("Incomplete existing initiative. Choose a new slug or migrate the tree separately.")
        if any(f.is_symlink() for f in folder.rglob("*")):
            fail("Symlinks in ticket tree are not supported")
    return requested


def install(target, catalog, lock, node):
    refs = {}
    for skill in lock["nodes"][node]:
        package = lock["packages"][skill]
        src = catalog / package["ref"]
        if hashes(src) != package["files"]:
            fail(f"Skill files mismatch: {package['ref']}")
        dest = target / ".agents/skills" / skill
        shutil.copytree(src, dest)
        if hashes(dest) != package["files"]:
            fail(f"Skill changed: {skill}")
        refs[skill] = package["ref"]
    for origin, dest in (("bmad", "_bmad/scripts"), ("bmod-method", "_bmad/method/scripts")):
        shutil.copytree(target / ".agents/skills" / origin / "scripts", target / dest)
    return refs


def environment(root, run, repo, slug):
    # Prevent discovery of user skills, project plugins or Python configuration.
    home = root / ".home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1",
               BMAD_RUN=str(run), BMAD_CHECKOUT=str(repo), BMAD_INITIATIVE=slug,
               UV_NO_CONFIG="true", UV_PYTHON_DOWNLOADS="never")
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT", "UV_PROJECT_ENVIRONMENT"):
        env.pop(key, None)
    return env


def configure(root, repo, slug):
    for path in repo.iterdir():
        if path.name.startswith(".") or path.name in ("flows", "_bmad", "_bmad-output") or path.is_symlink():
            continue
        (root / path.name).symlink_to(path, target_is_directory=path.is_dir())
    (root / "_bmad-output").symlink_to(repo / "_bmad-output", target_is_directory=True)
    (root / "_bmad/config.toml").write_text(
        "[core]\nproject_name = " + json.dumps(slug[len("initiative-"):], ensure_ascii=False)
        + "\nactive_initiative = " + json.dumps(slug, ensure_ascii=False) + """
output_folder = "{project-root}/_bmad-output"
[modules.method]
repo_topology = "monorepo"
[modules.core-tools]
design_system = ""
[modules.tea]
test_artifacts = "{project-root}/_bmad-output/test-artifacts"
test_stack_type = "auto"
test_framework = "auto"
tea_execution_mode = "auto"
tea_browser_automation = "auto"
""")


def briefing(out, root, repo, spec):
    def previous(node, name):
        paths = sorted((out.parents[1] / node).glob("attempt-*/step-summary.json"),
                       key=lambda p: int(p.parent.name[8:]), reverse=True)
        for path in paths:
            record = json.loads(path.read_text())
            if record.get("status") == "done" and record.get("step_id") == node:
                f = path.with_name(name)
                return str(f) if f.is_file() else None
        return None

    history = {"ai-validate-epics": "map-review.md", "ai-validate-prd": "validation-report.md",
               "ai-review-architecture": "review.json", "command-check-architecture-artifacts": "architecture.json",
               "ai-apply-change-proposal": "apply-summary.md", "ai-validate-split": "split-review.md"}
    feedback = {k: path for k, v in history.items() if (path := previous(k, v))}
    inputs = {}
    for producer, name in spec["inputs"]:
        path = previous(producer, name)
        if path is None:
            fail(f"Missing input: {producer}/{name}")
        inputs[producer + "/" + name] = path
    skill = spec["role"]
    return dict(project=str(repo), inputs=inputs, feedback=feedback, outputs={n: str(out / n) for n in spec["outputs"]},
                entrypoint=str(root / ".agents/skills" / skill / "SKILL.md") if skill else None,
                routes=spec["routes"], output_dir=str(out), summary=str(out / "step-summary.json"))


def finish(out, spec, args):
    route, action, *options = args
    data = dict(step_id=out.parent.name, attempt=int(out.name[8:]), actions=[action])
    if route == "ask":
        fields = [dict(id="answer", type="textarea", required=not options,
                       label="Свой ответ" if options else action, value=None)]
        if options:
            fields.insert(0, dict(id="choice", type="radio", required=False,
                                  label=action, options=options, value=None))
        data.update(status="needs_input", clarification={"form": dict(kind="human-form", version="1",
                                                                        title=action, fields=fields)})
    else:
        if route not in spec["routes"] or not action.strip():
            fail("Invalid route or missing action")
        for file in spec["outputs"]:
            p = out / file
            if not p.is_file() or p.is_symlink() or not p.stat().st_size:
                fail(f"Missing output {file}")
        data.update(status="done", route=route)
    (out / "step-summary.json").write_text(json.dumps(data, ensure_ascii=False))


def check_toolkit(root, lock, node, home):
    if root.parent != home or root.resolve() != root or (root.name != "bmad-planning" and not root.name.startswith("bm-")):
        fail("Unexpected toolkit path")
    for skill in lock["nodes"][node]:
        if hashes(root / ".agents/skills" / skill) != lock["packages"][skill]["files"]:
            fail(f"Changed skill: {skill}")
    for origin, dest in (("bmad", "_bmad/scripts"), ("bmod-method", "_bmad/method/scripts")):
        if hashes(root / dest) != hashes(root / ".agents/skills" / origin / "scripts"):
            fail("Changed BMAD scripts")


def main():
    run = Path.cwd().resolve()
    repo = checkout(run)
    package = Path(__file__).absolute().parent
    pin, runner, mode, node, *args = sys.argv[1:]
    actual = hashlib.sha256(json.dumps(hashes(package), sort_keys=True).encode()).hexdigest()
    if actual != pin:
        fail("Unexpected planning runtime version")
    os.environ["BMAD_RUNNER"] = runner
    home = run / ".hgsdlc"
    base = home / "bmad-planning"
    if home.resolve() != home or base.resolve() != base:
        fail("Invalid RUN directory")
    lock = json.loads((package / "bindings.json").read_text())
    catalog = run / ("." + lock["provider"]) / "skills"
    if mode == "verify":
        # The provider replaces its skills directory at each AI node.
        # Commands use the verified bootstrap copy, never the latest provider folder.
        if package != base / "flows":
            fail("Unexpected command source")
        binding = json.loads((base / "selection.json").read_text())
        slug = binding["slug"]
        if select(repo, slug) != slug or binding["repo"] != repo.name:
            fail("Invalid selection")
        check_toolkit(base, lock, "ai-bind-toolkit", home)
        env = environment(base, run, repo, slug)
        if args[0] == "baseline":
            # Use the caller's Python installation only for staging public dependencies.
            subprocess.run(["uv", "run", "--script", package / "prepare.py"], check=True,
                           cwd=run, env=dict(env, HOME=os.environ["HOME"]))
        subprocess.run(["bash", "-ec", '. "$1"; shift; exec uv run --script "$@"',
                        "verify", package / "bmad-offline.sh", package / "verify.py", args[0], node, args[1]],
                       env=env, cwd=run, check=True)
        return
    if mode not in ("activate", "finish", "list") or node not in lock["nodes"] or package != catalog / runner:
        fail("Unknown node or package source")
    attempts = home / "nodes" / node
    out = max(attempts.glob("attempt-[0-9]*"), key=lambda p: int(p.name[8:]))
    if out.resolve() != out:
        fail("Invalid attempt")
    spec = lock["tasks"][node]
    if mode == "list":
        print(json.dumps(dict(project=str(repo), choices=[x.name for x in
                         (repo / "_bmad-output").glob("initiative-*") if x.is_dir()])))
        return
    if mode == "finish":
        if args[0] != "ask":
            saved = json.loads((out / "activation.json").read_text())
            if saved["runner"] != runner or saved["node"] != node or saved["attempt"] != int(out.name[8:]):
                fail("Wrong activation")
            check_toolkit(Path(saved["toolkit"]), lock, node, home)
        finish(out, spec, args)
        return
    marker = out / "activation.json"
    bind = node == "ai-bind-toolkit"
    if bind:
        slug = select(repo, args[0] if args else "")
    else:
        slug = json.loads((base / "selection.json").read_text())["slug"]
    if marker.is_file():
        saved = json.loads(marker.read_text())
        if saved.get("initiative") != "_bmad-output/" + slug or saved.get("node") != node:
            fail("Stale activation")
        check_toolkit(Path(saved["toolkit"]), lock, node, home)
        print(marker.read_text())
        return
    root = Path(tempfile.mkdtemp(prefix="bm-", dir=home))
    refs = install(root, catalog, lock, node)
    shutil.copytree(package, root / "flows")
    configure(root, repo, slug)
    if bind:
        if base.exists():
            fail("Toolkit already bound for this RUN")
        (root / "selection.json").write_text(json.dumps(dict(repo=repo.name, slug=slug)))
        root.rename(base)
        root = base
        info = dict(node=node, attempt=int(out.name[8:]), initiative="_bmad-output/" + slug, files={})
    else:
        env = environment(root, run, repo, slug)
        subprocess.run(["bash", "-ec", '. flows/bmad-offline.sh; exec uv run --no-project --python "$UV_PYTHON" python -B flows/activate.py "$1"',
                        "activate", out], env=env, cwd=root, check=True, stdout=subprocess.DEVNULL)
        info = json.loads((out / "role.json").read_text())
    info.update(toolkit=str(root), checkout=repo.name, skills=refs, runner=package.name)
    info.update(briefing(out, root, repo, spec))
    marker.write_text(json.dumps(info, ensure_ascii=False))
    print(marker.read_text())


if __name__ == "__main__":
    main()
