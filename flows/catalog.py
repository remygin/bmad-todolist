"""Build the HGSDLC Planning release from the vendored, locked BMAD skill files."""
from pathlib import Path
import hashlib
import json
import subprocess
import yaml

from activate import profile, PO, TEA

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
RUNNER = "bmad-planning-runtime"
COMMON = ["bmad", "bmod-method", "bmod-core-tools"]
DOCS = ["bmad-facilitate", "bmad-review"]
BIND = "ai-bind-toolkit"
PROVIDER = "codex"
VERSIONS = {RUNNER: "0.6", TEA: "4.10.3", "bmod-tea": "4.10.3"}


def dependencies(node):
    if node == BIND:
        return [*COMMON, "bmod-tea", PO, "bmad-facilitate"]
    skill, _, *templates = profile(node)
    return [skill, *COMMON, *(DOCS if templates else []), *(["bmod-tea"] if skill == TEA else [])]


def manifest(files):
    return {path: hashlib.sha256(text.encode()).hexdigest() for path, text in sorted(files.items())}


def upstream(skill):
    folder = PROJECT / ".agents/skills" / skill
    names = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=folder).decode().split("\0")
    files = {f: (folder / f).read_text() for f in names if f}
    if "SKILL.md" not in files:
        raise ValueError(f"Missing tracked skill: {skill}")
    tea = skill in (TEA, "bmod-tea")
    files["LICENSE"] = (HERE / ("LICENSE-tea" if tea else "LICENSE-bmad")).read_text()
    if not tea:
        files["CONTRIBUTORS.md"] = (HERE / "CONTRIBUTORS.md").read_text()
    return files


def ref(skill, provider, files):
    version = VERSIONS.get(skill, "7.2.1").replace(".", "-")
    ident = hashlib.sha256(json.dumps(manifest(files), sort_keys=True).encode()).hexdigest()[:10]
    return f"{skill}-{version}-{provider}-{ident}@0.1"


def packages(nodes, provider):
    roles = {n["id"]: dependencies(n["id"]) for n in nodes if n["type"] == "ai"}
    originals = {s: upstream(s) for s in sorted({s for seq in roles.values() for s in seq})}
    result = {ref(s, provider, files): files for s, files in originals.items()}
    closure = {s: {"ref": ref(s, provider, files), "files": manifest(files)} for s, files in originals.items()}
    tasks = {n["id"]: dict(role=profile(n["id"])[0] if n["id"] != BIND else None,
                           inputs=[[a["node_id"], a["path"]] for a in n["execution_context"] if a["required"]],
                           outputs=[a["path"] for a in n["produced_artifacts"] if a["scope"] == "run"],
                           routes=[k for k in n if k.startswith("on_")])
             for n in nodes if n["type"] == "ai"}
    lock = dict(provider=provider, nodes=roles, packages=closure, tasks=tasks)
    tools = {name: (HERE / name).read_text() for name in
             ("launch.py", "activate.py", "prepare.py", "verify.py", "bmad-offline.sh")}
    tools["bindings.json"] = json.dumps(lock, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    tools["SKILL.md"] = """---
name: bmad-planning-runtime
description: HGSDLC Planning 0.6. Изолированная активация BMAD 7.2.1 и TEA 4.10.3.
---
Выполни команду шага из исходного рабочего каталога. Используй только точные пакеты из bindings.json.
Следуй SKILL.md выбранной роли в подготовленном каталоге. При несовпадении версии,
хеша или состава файлов остановись. Не используй навыки проекта или профиля.
"""
    runner = ref(RUNNER, provider, tools)
    result[runner] = tools
    return result, runner, {n: [closure[s]["ref"] for s in seq] + [runner] for n, seq in roles.items()}


def publish_skills(api, provider, packages):
    existing = {s["skill_id"]: s for s in api("skills?include_drafts=true")}
    for canonical, files in packages.items():
        ident, version = canonical.split("@")
        if ident not in existing:
            data = dict(name=ident, skill_id=ident, coding_agent=provider, scope="team", team_code="HGDLC", platform_code="BACK",
                        tags=["bmad", "planning"], skill_kind="plan", lifecycle_status="active",
                        description=f"Planning 0.6 · {provider} · {ident}", publish=True, release=False,
                        resource_version=0, files=[dict(path=k, text_content=v, is_executable=False)
                                                   for k, v in files.items()])
            saved = api(f"skills/{ident}/save", data)
            if saved["canonical_name"] != canonical:
                raise ValueError(f"Unexpected catalog version for {canonical}")
        current = api(f"skills/{ident}/versions/{version}")
        if (current["status"], current["coding_agent"], current["lifecycle_status"]) != ("published", provider, "active"):
            raise ValueError(f"Inactive skill or mismatched provider: {canonical}")
        meta = api(f"skills/{ident}/versions/{version}/files")
        if {m["path"]: m["size_bytes"] for m in meta} != {k: len(v.encode()) for k,v in files.items()}:
            raise ValueError(f"Skill files mismatch: {canonical}")
        for path, content in files.items():
            stored = api(f"skills/{ident}/versions/{version}/files/content", {"path": path})
            if stored["text_content"] != content:
                raise ValueError(f"Changed content: {canonical}/{path}")
        print(canonical, len(files), flush=True)


class Dump(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)

    def ignore_aliases(self, data):
        return True


Dump.add_representer(str, lambda dumper, s: dumper.represent_scalar(
    "tag:yaml.org,2002:str", s, style="|" if "\n" in s else None))


def build():
    """Rebuild the single Codex flow with its exact bindings."""
    provider = PROVIDER
    flow = yaml.safe_load((HERE / "planning-v7.yaml").read_text())
    if not flow["id"].endswith("-codex"):
        raise ValueError("Expected the Codex flow")
    bundle, runner, bindings = packages(flow["nodes"], provider)
    files = bundle[runner]
    pin = hashlib.sha256(json.dumps(manifest(files), sort_keys=True).encode()).hexdigest()
    launch = f"python3 -I -B .{provider}/skills/{runner}/launch.py {pin} {runner}"
    for node in flow["nodes"]:
        name = node["id"]
        if node["type"] == "ai":
            node["skill_refs"] = bindings[name]
            work = node["instruction"].split("Задание шага\n", 1)[-1]
            start = f"{launch} activate {name}"
            if name == BIND:
                start = f"{launch} list {name}\nПосле выбора выполни следующую команду, заменив последний аргумент именем инициативы.\n{start} initiative-<slug>"
            routes = [k for k in node if k.startswith("on_")]
            end = f"{launch} finish {name}"
            contract = f"""Начни из исходного рабочего каталога, где находятся скрытая папка .{provider} и репозиторий. Выполни команду целиком.
{start}
Скрипт сам определяет проект и попытку, проверяет версии и создаёт activation.json. При HALT, несовпадении или ошибке остановись, сообщи причину. Не подменяй файлы и не устанавливай пакеты.
Ответ команды — карта этого шага. project — корень исходников, initiative — путь внутри него. inputs — точные пути к входам по имени автора и файла. Прочитай эти входы и применимые замечания feedback. outputs — точные пути для записи результатов. activation.json уже заполнен. Все пути в документах проекта указывай от project.
Только планирование. Сохрани код, историю, настройки и закрытые задачи. Без публикации. Не используй BMAD из репозитория, домашнего каталога или сети. Учитывай правила проекта по предметной области и коду. Установку инструментов проекта пропусти.
"""
            if name != BIND:
                role = profile(name)[0]
                contract += f"""Работай как {role}. Открой SKILL.md по пути entrypoint. Следуй ему с учётом уже выполненной активации. Используй готовые результаты из files в output_dir, повторно не запускай их генерацию. toolkit — изолированный корень для всех скриптов и относительных ссылок BMAD, включая .agents/skills и _bmad. В нём _bmad-output ведёт к результатам проекта. Перед каждой командой BMAD из каталога toolkit выполни в той же оболочке . flows/bmad-offline.sh. Для tickets.py передавай --project-root "$PWD" перед действием. Другие навыки вызывай только по точному пути toolkit/.agents/skills/<имя>/SKILL.md и только если имя есть в skills. Если нужного навыка нет, остановись и сообщи его имя.
"""
            contract += f"""Если нужен ответ, задай один вопрос командой ниже из исходного рабочего каталога. Подставь вопрос и варианты как отдельные аргументы. Для свободного ответа убери варианты. Заверши ход, после ответа продолжи. Не спрашивай о решённом.
{end} ask 'Вопрос' 'Вариант 1' 'Вариант 2'
После записи файлов из outputs заверши шаг командой из исходного каталога. Замени текст в кавычках описанием результата. На месте on_success укажи подходящий маршрут из списка {", ".join(routes)}. Скрипт проверит файлы и сам запишет итог шага. Не оформляй его вручную.
{end} on_success 'Что сделано и проверено'
Задание шага
"""
            node["instruction"] = contract + work
        elif node["type"] == "command" and name != "command-init-git-submodules":
            args = node["instruction"].strip().split("verify " + name + " ")[-1]
            check = manifest(files)["launch.py"]
            node["instruction"] = f"""set -eu
if [ ! -d .hgsdlc/nodes ] && [ -d ../.hgsdlc/nodes ]; then cd ..; fi
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
tool=.hgsdlc/bmad-planning/flows/launch.py
python3 -I -B -c 'import hashlib,sys;sys.exit(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest()!=sys.argv[2])' "$tool" {check}
python3 -I -B "$tool" {pin} {runner} verify {name} {args}
"""
    text = yaml.dump(flow, Dumper=Dump, allow_unicode=True, sort_keys=False, width=10000)
    if yaml.safe_load(text) != flow:
        raise ValueError("YAML round trip failed")
    return text, bundle


def deploy(api, *, save=False):
    provider = PROVIDER
    text, bundle = build()
    flow = yaml.safe_load(text)
    ident = flow["id"]
    if text != (HERE / "planning-v7.yaml").read_text():
        raise ValueError("Skill files differ from YAML. Rebuild and review the release first.")
    publish_skills(api, provider, bundle)
    response = api("flows/validate", dict(flow_yaml=text))
    if not response["valid"]:
        raise ValueError(response["errors"])
    if not save:
        return text
    current = api("flows/" + ident)
    if current["coding_agent"] != provider or current["status"] != "published":
        raise ValueError("Unexpected provider or unpublished flow")
    if current["flow_yaml"] != text:
        keys = ("coding_agent", "scope", "lifecycle_status", "platform_code", "tags", "team_code")
        data = {k: current.get(k) for k in keys}
        api(f"flows/{ident}/save", dict(**data, flow_id=ident, flow_yaml=text, publish=True,
                                       release=False, base_version=current["version"], resource_version=0))
    check = api("flows/" + ident)
    if check["flow_yaml"] != text or check["status"] != "published":
        raise ValueError("Saved flow differs from release")
    print(check["canonical_name"], check["coding_agent"], check["status"])
    return text


if __name__ == "__main__":
    text, entries = build()
    (HERE / "planning-v7.yaml").write_text(text)
    print(PROVIDER, len(entries), "skills")
