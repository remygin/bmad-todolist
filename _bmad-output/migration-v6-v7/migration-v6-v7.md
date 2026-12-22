---
type: migration
title: Переход BMAD Todo List на BMAD Method 7.2.1 и TEA 4.10.3
status: done
created: 2026-12-22
---

# Что изменилось в проекте

За основу взят `remygin/bmad-todolist` на коммите `eb59d1a`. В нём стояли BMAD 6.10.0 и TEA 1.19.1. Исходное состояние доступно в Git. Изменения из других рабочих копий в миграцию не входили.

В [инициативу](../initiative-bmad-todolist/initiative-bmad-todolist.md) вошли 15 требований, три эпика и 14 историй. В [дереве задач](../initiative-bmad-todolist/tickets/tickets.toml) сохранены исходные номера и порядок. Внутри эпика R обозначает местный номер требования. Связь с исходным FR проходит через `parent R` и требования инициативы.

| Номер | Эпик | Требования инициативы | Истории |
| --- | --- | --- | --- |
| 1 | [Вход и сессия администратора](../initiative-bmad-todolist/tickets/epic-admin-session/epic-admin-session.md) | R1–R4, R15 | 5 |
| 2 | [Доски и колонки](../initiative-bmad-todolist/tickets/epic-boards-and-columns/epic-boards-and-columns.md) | R5–R10 | 5 |
| 3 | [Карточки](../initiative-bmad-todolist/tickets/epic-board-cards/epic-board-cards.md) | R11–R14 | 4 |

## Истории и статусы

Все 14 статусов `done` взяты из [sprint-status.yaml](../initiative-bmad-todolist/archive-v6/sprint-status.yaml). В исходной ветке нет записей реализации и достоверного `baseline_revision` для этих историй. Поэтому в каждом минимальном плане отражён источник статуса. Повторную приёмку реализации при переносе не проводили. Полные исходные критерии из [epics.md](../initiative-bmad-todolist/archive-v6/epics.md) сохранены в `description` каждой записи.

| Ключ v6 | ID v7 | План в tickets/ эпика | Требования эпика |
| --- | --- | --- | --- |
| 1-1-bootstrap-роли-admin-и-учётной-записи | 1.1 | story-bootstrap-plan.md | R4 |
| 1-2-вход-по-логину-и-паролю | 1.2 | story-login-plan.md | R1 |
| 1-3-получение-профиля-текущего-администратора | 1.3 | story-profile-plan.md | R2 |
| 1-4-выход-и-сброс-локальной-сессии | 1.4 | story-logout-plan.md | R3 |
| 1-5-публичный-health-check | 1.5 | story-health-plan.md | R5 |
| 2-1-список-и-просмотр-своих-досок | 2.1 | story-list-boards-plan.md | R1 |
| 2-2-создание-доски-с-тремя-колонками | 2.2 | story-create-board-plan.md | R2, R5 |
| 2-3-переименование-доски | 2.3 | story-rename-board-plan.md | R3 |
| 2-4-удаление-доски | 2.4 | story-delete-board-plan.md | R4 |
| 2-5-настройка-имён-и-порядка-колонок | 2.5 | story-configure-columns-plan.md | R5, R6 |
| 3-1-создание-карточки | 3.1 | story-create-card-plan.md | R1 |
| 3-2-редактирование-карточки | 3.2 | story-edit-card-plan.md | R2 |
| 3-3-удаление-карточки | 3.3 | story-delete-card-plan.md | R3 |
| 3-4-перемещение-карточки-drag-and-drop | 3.4 | story-move-card-plan.md | R4 |

## Документы и настройки

- [PRD](../initiative-bmad-todolist/prd-bmad-todolist-2026-07-18/prd-bmad-todolist-2026-07-18.md), [архитектура](../initiative-bmad-todolist/architecture-bmad-todolist-2026-07-18/architecture-bmad-todolist-2026-07-18.md) и [исторический отчёт о готовности](../initiative-bmad-todolist/implementation-readiness-report-2026-07-18/implementation-readiness-report-2026-07-18.md) лежат в одноимённых каталогах внутри инициативы. Сопутствующие проверки и журналы перенесены вместе с ними. Содержимое `archive-v6` совпадает с исходниками побайтно. Общие `project-context.md` и `party-mode/` остались на месте.
- Проект использует локальное хранилище Git и одну инициативу. `_bmad/config.toml` содержит общие настройки. Персональный выбор инициативы в `_bmad/custom/config.user.toml` игнорирует Git. Язык общения и документов задан в AGENTS.md.
- [BMAD Method](https://github.com/bmad-code-org/BMAD-METHOD/tree/v7.2.1/skills) установлен из тега `v7.2.1` (5b9138e), [TEA](https://github.com/bmad-code-org/bmad-method-test-architecture-enterprise/tree/v4.10.3/skills) из `v4.10.3` (c54253c). Каталог `.claude/skills` ссылается на `.agents/skills`. Лицензии сохранены в `docs/licenses/`.
- В TEA сохранены тестовый каталог, выбор фреймворка и настройки Pact, включая `tea_use_pactjs_utils = "false"` и `tea_pact_mcp = "none"`. Для автопроверки и исправления действуют значения модуля, включая три попытки. В исходной ветке не было отдельных настроек CI, ATDD и тестовых отчётов со старыми ключами историй.

## Результат проверки

Проверки установки и конфигурации не выявили пропущенных модулей или устаревших ключей. В исходной очереди после переноса нет задач для старта. Проверены все вложенные результаты `trace`, включая ссылки на требования в исторических планах. Команда TEA Trace с `--agent none` сформировала задание для эпика карточек. Она не оценивает покрытие тестами.
