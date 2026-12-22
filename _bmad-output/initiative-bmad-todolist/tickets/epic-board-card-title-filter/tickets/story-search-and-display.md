---
id: 1
type: story
title: Поиск и отображение
parent: epic-board-card-title-filter
covers: [E04-REQ-01, E04-REQ-02, E04-REQ-03, E04-REQ-04, E04-REQ-05, E04-REQ-06, E04-REQ-07, E04-REQ-14, E04-REQ-15]
invariants: [E04-INV-1, E04-INV-3]
context:
- _bmad-output/initiative-bmad-todolist/prd-epic-board-card-title-filter/prd-epic-board-card-title-filter.md
- _bmad-output/initiative-bmad-todolist/arch-epic-board-card-title-filter/arch-epic-board-card-title-filter.md
- _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/DESIGN.md
- _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/EXPERIENCE.md
- frontend/src/pages/BoardsPage.tsx
- frontend/src/components/kanban/KanbanBoard.tsx
- frontend/src/components/kanban/KanbanColumn.tsx
after: []
refined: false
hitl: false
risk: medium
okrs: []
---

# Поиск и отображение

## Description

Администратор сразу видит совпадения заголовков на открытой Доске, сохраняя три Колонки и полный порядок Карточек.

## Requirements

- **E04-REQ-01 — Поле:** WHEN Администратор открывает Доску, THEN UI должен показывать подписанное поле «Фильтр по заголовку» над Колонками.
- **E04-REQ-02 — Совпадение:** WHEN Администратор вводит запрос, THEN UI должен немедленно показывать Карточки текущей Доски с буквальным совпадением заголовка без учёта регистра.
- **E04-REQ-02 — Отказ по описанию:** IF запрос найден только в описании, THEN UI должен скрывать такую Карточку из результатов.
- **E04-REQ-03 — Краевые пробелы:** WHEN UI сравнивает заголовок с запросом, THEN UI должен обрезать пробелы по краям запроса.
- **E04-REQ-03 — Внутренние пробелы:** WHEN UI сравнивает заголовок с запросом, THEN UI должен сохранять внутренние пробелы запроса.
- **E04-REQ-03 — Различие букв:** IF запрос содержит `е`, THEN UI должен исключать заголовки с `ё` на соответствующей позиции, и наоборот.
- **E04-REQ-04 — Пустой запрос:** IF запрос пуст после обрезки краевых пробелов, THEN UI должен показывать все актуальные Карточки.
- **E04-REQ-05 — Колонки:** WHEN действует фильтр, THEN UI должен сохранять все три Колонки видимыми.
- **E04-REQ-05 — Счётчики:** WHEN действует фильтр, THEN UI должен показывать в каждой Колонке число видимых Карточек.
- **E04-REQ-05 — Пустая Колонка:** IF фильтр оставил Колонку без совпадений, THEN UI должен скрывать в ней подсказку «Перетащите карточку сюда».
- **E04-REQ-06 — Нет совпадений:** IF непустая Доска не содержит совпадений, THEN UI должен показывать «Карточки не найдены».
- **E04-REQ-07 — Изначально пустая Доска:** IF полная Доска не содержит Карточек, THEN UI должен скрывать сообщение «Карточки не найдены».
- **E04-REQ-14 — Хранение:** WHEN Администратор вводит запрос, THEN UI должен держать его только в состоянии текущей страницы.
- **E04-REQ-14 — Отказ от записи:** WHEN Администратор вводит запрос, THEN UI должен оставлять URL и постоянное хранилище без запроса.
- **E04-REQ-15 — Без сервера:** WHEN Администратор вводит или очищает запрос, THEN UI должен менять видимость без серверного обращения.

## Invariants & Boundaries

- E04-INV-1 — полный порядок; E04-INV-3 — локальность.
- Сохранить CAP-4, полный порядок Доски, действующие операции и AD-6.

## Verification

| ID | Входное условие | Наблюдаемый результат | Проверка |
| --- | --- | --- | --- |
| E04-REQ-01 | Открыта Доска | Поле «Фильтр по заголовку» над Колонками | UI-сценарий |
| E04-REQ-02 | Запрос в заголовке и только в описании | Видна Карточка с совпадением заголовка; совпадение только в описании скрыто | UI-сценарий |
| E04-REQ-03 | Разный регистр, краевые и внутренние пробелы, е/ё | Регистр и краевые пробелы не влияют; внутренние значимы; е и ё различаются | UI-сценарий |
| E04-REQ-04 | Пустой запрос или одни пробелы | Видны все актуальные Карточки | UI-сценарий |
| E04-REQ-05 | Совпадения в разных Колонках | Три Колонки и счётчики видимых Карточек; нет подсказки перетаскивания в пустой Колонке | UI-сценарий |
| E04-REQ-06 | Непустая Доска без совпадений | «Карточки не найдены»; три Колонки видны | UI-сценарий |
| E04-REQ-07 | Изначально пустая Доска | Нет сообщения «Карточки не найдены» | UI-сценарий |
| E04-REQ-14 | Ввод запроса, смена URL, обновление страницы | Запрос остаётся только в состоянии страницы; нет записи в URL и хранилище | UI-сценарий |
| E04-REQ-15 | Ввод и очистка | Нет сетевого запроса или мутации; Карточки, Статусы, Позиции и полный порядок сохранены | UI-сценарий и журнал сети |

Verify: Выполнить E04-UJ-1 и проверить E04-INV-1, E04-INV-3.

## References

- parent — _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/epic-board-card-title-filter.md, Requirements
- design — _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/DESIGN.md, Components
- experience — _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/EXPERIENCE.md#поиск-и-отображение
- prd — _bmad-output/initiative-bmad-todolist/prd-epic-board-card-title-filter/prd-epic-board-card-title-filter.md, Карта историй
- architecture — _bmad-output/initiative-bmad-todolist/arch-epic-board-card-title-filter/arch-epic-board-card-title-filter.md, AD-13
