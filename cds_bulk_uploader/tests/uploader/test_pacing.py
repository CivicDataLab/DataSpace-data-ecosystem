from cds_uploader.pacing import HOUR, MemoryCallLog, UploadPacer


def most_in_any_hour(calls: MemoryCallLog) -> int:
    times = sorted(at for kind, at in calls.calls if kind == "post")
    return max((sum(1 for t in times if end - HOUR < t <= end) for end in times), default=0)


def test_two_pacers_sharing_one_call_log_never_exceed_the_budget() -> None:
    clock = [0.0]
    calls = MemoryCallLog()

    def advance(seconds: float) -> None:
        clock[0] += seconds

    other = UploadPacer(calls, posts_per_hour=2, clock=lambda: clock[0], sleep=advance)
    other_posted = []

    def sleep_while_the_other_process_posts(seconds: float) -> None:
        clock[0] += seconds
        if not other_posted:  # the other process takes both freed places while we wait
            other_posted.append(True)
            other.before_post()
            other.before_post()

    mine = UploadPacer(
        calls, posts_per_hour=2, clock=lambda: clock[0], sleep=sleep_while_the_other_process_posts
    )
    mine.before_post()
    mine.before_post()
    clock[0] = 10.0

    mine.before_post()

    assert len(calls.calls) == 5
    assert most_in_any_hour(calls) <= 2


def test_a_pacer_under_its_budget_never_waits() -> None:
    slept: list[float] = []
    pacer = UploadPacer(MemoryCallLog(), posts_per_hour=5, clock=lambda: 0.0, sleep=slept.append)

    for _ in range(5):
        pacer.before_post()

    assert slept == []
