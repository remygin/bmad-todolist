# Проверка reality

Исполнитель: Codex, архитектор, шаг ai-architecture-delta. Вердикт: pass; факты сверены с рабочим деревом.

- `frontend/src/pages/BoardsPage.tsx`: полный `Board` хранится в state; CRUD применяет успешные результаты; move оптимистичен и откатывается при ошибке.
- `frontend/src/components/kanban/KanbanBoard.tsx`: `DndContext` с `PointerSensor` и `KeyboardSensor`; `targetIndex` берётся из `board.columns[].cards`.
- `frontend/src/components/kanban/KanbanColumn.tsx`: счётчик и подсказка зависят от `column.cards.length`.
- `frontend/src/components/kanban/KanbanCard.tsx`: `useSortable` отключается при редактировании; drag handle содержит обработчики сенсоров.
- `frontend/src/api/kanban.ts`: вложенная модель `Board → columns → cards`; существующие операции проходят через API; поиска нет.
- Архитектура инициативы AD-6, AD-9, AD-12 согласуется с новой проекцией.

После проверки документ уточнён: ошибка смены доски сохраняет запрос текущей доски. Блокеров нет.
