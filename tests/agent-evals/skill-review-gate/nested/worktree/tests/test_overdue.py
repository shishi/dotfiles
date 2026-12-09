import unittest
from datetime import date

from todo.models import Task
from todo.service import TaskService


class OverdueTest(unittest.TestCase):
    def test_overdue_excludes_today_and_no_due(self):
        s = TaskService([
            Task(1, "a", date(2026, 12, 5)),
            Task(2, "b", date(2026, 12, 6)),
            Task(3, "c", None),
            Task(4, "d", date(2026, 12, 1)),
        ])
        self.assertEqual([t.id for t in s.overdue(today=date(2026, 12, 6))], [4, 1])
