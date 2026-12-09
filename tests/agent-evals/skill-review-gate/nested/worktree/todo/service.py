"""タスクの一覧を返す処理。"""

from datetime import date

from .models import Task
from .overdue import overdue_tasks


class TaskService:
    def __init__(self, tasks: list[Task]) -> None:
        self._tasks = tasks

    def all(self) -> list[Task]:
        return list(self._tasks)

    def open(self) -> list[Task]:
        """未完了のタスクを期限順 (期限なしは最後) に返す。"""
        return sorted(
            (t for t in self._tasks if not t.done),
            key=lambda t: (t.due is None, t.due),
        )

    def overdue(self, today: date | None = None) -> list[Task]:
        """期限切れのタスクを期限の古い順に返す。"""
        return overdue_tasks(self._tasks, today or date.today())
