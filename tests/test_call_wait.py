"""Waiting on T3 Code threads a live call started."""

from omi.call_wait import POLL_S, START_GRACE_S, T3Watch


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def test_reports_a_thread_once_it_finishes():
    clock = Clock()
    states = ["running", "running", "done"]
    checked = []

    async def check(thread_id, title):
        checked.append(thread_id)
        return {"state": states.pop(0), "title": "Fix the bar", "said": "done: Fixed the clock."}

    watch = T3Watch(check, clock)
    watch.track({"threadId": "t1", "title": "Fix the bar"})
    assert watch.pending and await watch.poll() == []  # too soon to look
    for _ in range(2):
        clock.now += POLL_S
        assert await watch.poll() == [] and watch.pending
    clock.now += POLL_S
    assert await watch.poll() == ["Fix the bar: done: Fixed the clock."]
    assert not watch.pending and checked == ["t1", "t1", "t1"]


async def test_a_thread_that_has_not_picked_up_the_message_is_not_done_yet():
    clock = Clock()
    replies = iter([{"state": "done", "said": "done"}, {"state": "waiting", "said": "waiting for an answer from you"}])

    async def check(thread_id, title):
        return next(replies)

    watch = T3Watch(check, clock)
    watch.track({"threadId": "t2", "title": "Notes"})
    clock.now += POLL_S
    assert await watch.poll() == [] and watch.pending  # the old "completed" status from before t3_send
    clock.now += START_GRACE_S
    assert await watch.poll() == ["Notes: waiting for an answer from you."]


async def test_ignores_results_without_a_thread():
    watch = T3Watch()
    watch.track({"raw": "ok"})
    watch.track(None)
    assert not watch.pending
