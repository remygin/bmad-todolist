"""Start the installed BMAD role once per HGSDLC attempt, keeping evidence outside Git."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents/skills"
SCRIPTS = ROOT / "_bmad/scripts"
PO = "bmad-agent-po"
TEA = "bmad-tea-test-design"
ROLES = {
    "ai-analyze-feature": ("bmad-agent-analyst", "analysis"),
    "ai-initiative-prd": ("bmad-agent-pm", "update", "prd"),
    "ai-update-prd": ("bmad-agent-pm", "draft", "prd-epic"),
    "ai-validate-prd": ("bmad-agent-pm", "validate", "prd-epic"),
    "ai-finalize-prd": ("bmad-agent-pm", "close", "prd-epic"),
    "ai-ux-design": ("bmad-agent-ux-designer", "design", "ux-system", "ux-epic"),
    "ai-architecture-delta": ("bmad-agent-architect", "design", "arch-spine", "arch-epic"),
    "ai-review-architecture": ("bmad-agent-architect", "validate", "arch-spine", "arch-epic"),
    "ai-tea-test-design": (TEA, "epic"),
}


def profile(node):
    return ROLES.get(node, (PO, node.removeprefix("ai-")))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute(script, *args, fresh=False):
    cmd = ["uv", "run"] + (["--no-cache"] if fresh else []) + [script, *args]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if result.returncode or re.search(r"^HALT:", result.stdout, re.M):
        raise SystemExit(f"HALT: {script.name} failed. Check BMAD setup and version.")
    return result.stdout


def config():
    values = json.loads(execute(SCRIPTS / "resolve_config.py", "--project-root", ROOT,
                                "--key", "core.output_folder", "--key", "core.active_initiative",
                                "--key", "modules.tea.test_artifacts"))
    output = ROOT / "_bmad-output"
    for key, path in (("core.output_folder", output), ("modules.tea.test_artifacts", output / "test-artifacts")):
        if (ROOT / values[key].replace("{project-root}", str(ROOT))).resolve() != path:
            raise ValueError(f"{key} conflicts with project artifact paths")
    roots = list(output.glob("initiative-*/tickets/tickets.toml"))
    if len(roots) != 1:
        raise ValueError("Expected one local initiative")
    folder = roots[0].parent.parent
    active = values.get("core.active_initiative")
    if folder.resolve() != folder or (active and active != folder.name):
        raise ValueError("Conflicting active initiative")
    return str(folder.relative_to(ROOT))


def activate(out):
    if Path.cwd() != ROOT or out.parent.parent != ROOT.parent / ".hgsdlc/nodes":
        raise ValueError("Use the checkout root and the current attempt folder")
    node = out.parent.name
    if not re.fullmatch("attempt-[1-9][0-9]*", out.name) or not node.startswith("ai-"):
        raise ValueError("Invalid attempt")
    marker = out / "activation.json"
    if marker.exists():
        print(marker.read_text())
        return
    skill, mode, *templates = profile(node)
    path = SKILLS / skill
    init = config()
    files = {}

    def record(name, content):
        target = out / name
        target.write_text(content)
        files[name] = sha(target)

    def settings(role, *keys):
        options = [opt for key in keys for opt in ("--key", key)]
        text = execute(SCRIPTS / "resolve_customization.py", "--project-root", ROOT,
                       "--skill", SKILLS / role, *options)
        record(role + ".json", text)

    if skill == PO:
        workflow = execute(SCRIPTS / "render_skill.py", "--project-root", ROOT, "--skill", path,
                           "--require-version", "2", fresh=True)
        record("workflow.md", workflow)
        store = execute(path / "scripts/read_store.py", "--project-root", ROOT, "-k", "tickets")
        if json.loads(store)["store"] != "repo":
            raise ValueError("Expected local tickets")
        record("store.json", store)
    elif skill == TEA:
        if list((ROOT / "_bmad/custom").glob("bmad-testarch-test-design*.toml")):
            raise ValueError("Migrate legacy TEA overrides first")
        if not (SKILLS / "bmod-tea/knowledge/tea-index.csv").is_file():
            raise ValueError("Missing TEA knowledge")
        settings(skill, "workflow")
        record("tea-config.json", execute(SCRIPTS / "resolve_config.py", "--project-root", ROOT,
                                          "--key", "core", "--key", "modules.tea"))
    else:
        settings(skill, "agent", "workflow")
        if templates:
            settings("bmad-facilitate", "workflow")
            record("design-config.json", execute(SCRIPTS / "resolve_config.py", "--project-root", ROOT,
                                                 "--key", "core.output_folder", "--key", "core.active_initiative",
                                                 "--key", "modules.core-tools.design_system"))
            for template in templates:
                dest = out / (template + ".md")
                execute(SCRIPTS / "list_templates.py", "--libraries-of", SKILLS / "bmad-facilitate",
                        "--libraries-of", path, "--project-root", ROOT, "--root", SKILLS,
                        "--template", template, "--merge", dest)
                if f"template: {template}\n" not in dest.read_text():
                    raise ValueError(f"Unresolved template {template}")
                files[dest.name] = sha(dest)
    marker.write_text(json.dumps(dict(node=node, attempt=int(out.name[8:]), skill=skill,
                                      mode=mode, initiative=init, files=files)))
    print(marker.read_text())


if __name__ == "__main__":
    activate(Path(sys.argv[1]).resolve(strict=True))
