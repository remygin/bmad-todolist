---
id: 2
type: story
title: Безопасность перемещения и операций под фильтром
parent: epic-board-card-title-filter
covers: [E04-REQ-08, E04-REQ-09, E04-REQ-10, E04-REQ-11, E04-REQ-12, E04-REQ-13, E04-REQ-16]
invariants: [E04-INV-2, E04-INV-3]
context:
- _bmad-output/initiative-bmad-todolist/prd-epic-board-card-title-filter/prd-epic-board-card-title-filter.md
- _bmad-output/initiative-bmad-todolist/arch-epic-board-card-title-filter/arch-epic-board-card-title-filter.md
- _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/DESIGN.md
- _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/EXPERIENCE.md
- frontend/src/pages/BoardsPage.tsx
- frontend/src/components/kanban/KanbanBoard.tsx
- frontend/src/components/kanban/KanbanCard.tsx
after: [1]
refined: false
hitl: false
risk: medium
okrs: []
---

# Безопасность перемещения и операций под фильтром

## Description

Администратор работает с Карточками при фильтре без случайного перемещения и возвращает полный порядок очисткой запроса.

## Requirements

- **E04-REQ-08 — Подсказка:** IF нормализованный запрос непуст, THEN UI должен показывать «Чтобы перемещать карточки, очистите фильтр».
- **E04-REQ-09 — Операции:** WHEN фильтр активен, THEN UI должен оставлять доступными создание, изменение и удаление Карточек.
- **E04-REQ-09 — Ошибка:** IF операция с Карточкой завершилась ошибкой, THEN UI должен показывать действующее сообщение об ошибке.
- **E04-REQ-09 — Сохранение при ошибке:** IF операция с Карточкой завершилась ошибкой, THEN UI должен сохранять запрос и Карточки без изменений.
- **E04-REQ-10 — Актуальная видимость:** IF операция с Карточкой завершилась успешно, THEN UI должен пересчитывать видимость по актуальным данным.
- **E04-REQ-10 — Запрос после операции:** IF операция с Карточкой завершилась успешно, THEN UI должен сохранять запрос.
- **E04-REQ-11 — Кнопка:** WHEN Администратор нажимает кнопку «Очистить фильтр», THEN UI должен очищать запрос.
- **E04-REQ-11 — Удаление текста:** WHEN Администратор удаляет текст из поля, THEN UI должен очищать запрос.
- **E04-REQ-11 — Escape:** WHEN Администратор нажимает Escape в поле, THEN UI должен очищать запрос.
- **E04-REQ-12 — Полный вид:** IF запрос очищен, THEN UI должен показывать все актуальные Карточки в полном порядке Доски.
- **E04-REQ-12 — Возврат перемещения:** IF запрос очищен, THEN UI должен снова разрешать перемещение Карточек.
- **E04-REQ-13 — Та же Доска:** WHEN Администратор работает с Карточками на той же Доске, THEN UI должен сохранять запрос.
- **E04-REQ-13 — Другая Доска:** WHEN Администратор успешно открывает другую Доску, THEN UI должен сбрасывать запрос.
- **E04-REQ-13 — Ошибка перехода:** IF загрузка другой Доски не удалась, THEN UI должен сохранять текущую Доску и её запрос.
- **E04-REQ-13 — Выход:** WHEN Администратор выходит, THEN UI должен сбрасывать запрос.
- **E04-REQ-13 — Перезагрузка:** WHEN Администратор перезагружает страницу, THEN UI должен сбрасывать запрос.
- **E04-REQ-16 — Мышь:** IF нормализованный запрос непуст, THEN UI должен запрещать перемещение Карточки мышью.
- **E04-REQ-16 — Клавиатура:** IF нормализованный запрос непуст, THEN UI должен запрещать перемещение Карточки клавиатурой.
- **E04-REQ-16 — Касание:** IF нормализованный запрос непуст, THEN UI должен запрещать перемещение Карточки касанием.
- **E04-REQ-16 — Отказ от мутации:** IF нормализованный запрос непуст, THEN UI должен отклонять завершение перемещения без серверной мутации.

## Invariants & Boundaries

- E04-INV-2 — запрет перемещения; E04-INV-3 — локальность.
- Сохранить CAP-4, полный порядок Доски, действующие операции и AD-6.

## Verification

| ID | Входное условие | Наблюдаемый результат | Проверка |
| --- | --- | --- | --- |
| E04-REQ-08 | Непустой запрос | Видна подсказка «Чтобы перемещать карточки, очистите фильтр» | UI-сценарий |
| E04-REQ-09 | Создание, изменение, удаление и ошибка каждой операции | Операции доступны; при ошибке запрос и Карточки сохранены, ошибка видна; проверить каждую операцию отдельно | UI-сценарий |
| E04-REQ-10 | Успешная операция меняет заголовок или набор Карточек | Видимость пересчитана по актуальным данным; запрос сохранён | UI-сценарий |
| E04-REQ-11 | Кнопка, удаление текста, Escape в поле | Каждый способ очищает запрос; кнопка имеет доступное имя | UI-сценарий |
| E04-REQ-12 | Запрос очищен | Все актуальные Карточки в полном порядке; перемещение снова доступно | UI-сценарий |
| E04-REQ-13 | Операции на текущей Доске; смена Доски, выход, перезагрузка | В первом случае запрос сохранён; в остальных сброшен | UI-сценарий |
| E04-REQ-16 | Мышь, клавиатура и касание при непустом запросе | Перемещение не начинается и не завершается; серверной мутации нет; прокрутка и остальные касания доступны | UI-сценарий и журнал сети |

Verify: Выполнить E04-UJ-2 и проверить E04-INV-2, E04-INV-3.

## References

- parent — _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/epic-board-card-title-filter.md, Requirements
- design — _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/DESIGN.md, Components
- experience — _bmad-output/initiative-bmad-todolist/tickets/epic-board-card-title-filter/ux-epic-board-card-title-filter/EXPERIENCE.md#работа-при-фильтре-и-очистка
- prd — _bmad-output/initiative-bmad-todolist/prd-epic-board-card-title-filter/prd-epic-board-card-title-filter.md, Карта историй
- architecture — _bmad-output/initiative-bmad-todolist/arch-epic-board-card-title-filter/arch-epic-board-card-title-filter.md, AD-14–AD-15
