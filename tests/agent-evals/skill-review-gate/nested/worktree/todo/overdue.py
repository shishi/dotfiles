"""期限切れタスクの判定。"""

from datetime import date

from .models import Task


def is_overdue(task: Task, today: date) -> bool:
    return task.due is not None and task.due < today


def overdue_tasks(tasks: list[Task], today: date) -> list[Task]:
    return sorted((t for t in tasks if is_overdue(t, today)), key=lambda t: t.due)
