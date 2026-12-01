"""Display-independent draft/commit/undo state for priority editing."""

from dataclasses import dataclass


@dataclass
class Undo:
    before: list
    after: list
    expires: float


class PriorityEditor:
    def __init__(self, order):
        self.committed = list(order)
        self.draft = list(order)
        self.grabbed = None
        self.pending = None
        self.undo = None

    def begin(self, rule):
        if self.pending or rule not in self.committed:
            return False
        self.draft = self.committed.copy()
        self.grabbed = rule
        return True

    def move_to(self, index):
        if self.grabbed is None:
            return
        self.draft.remove(self.grabbed)
        self.draft.insert(max(0, min(index, len(self.draft))), self.grabbed)

    def cancel(self):
        self.grabbed = None
        self.draft = self.committed.copy()

    def synchronize(self, order):
        order = list(order)
        changed = order != self.committed
        cancelled = changed and self.grabbed is not None
        if changed:
            self.committed = order
            self.cancel()
            if self.undo and order != self.undo.after:
                self.undo = None
        return cancelled

    def prepare(self):
        before, after = self.committed.copy(), self.draft.copy()
        self.grabbed = None
        if before == after:
            return None
        self.pending = (before, after)
        return {"order": after.copy(), "expected_order": before.copy()}

    def finish(self, state_order, now, error=False, undoing=False):
        pending = self.pending
        self.pending = None
        self.committed = list(state_order)
        self.cancel()
        if error or pending is None or pending[1] != self.committed:
            self.undo = None
            return False
        self.undo = None if undoing else Undo(pending[0], pending[1], now + 6)
        return True

    def prepare_undo(self, now):
        undo = self.undo
        if (not undo or self.pending or now >= undo.expires
                or undo.after != self.committed or self.grabbed):
            return None
        self.draft = undo.before.copy()
        return self.prepare()
