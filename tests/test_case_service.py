"""Stale-while-revalidate: once data exists, a filter click never waits for GHL."""

from services.case_service import CaseService, CategoryCanonicalizer


class CountingSource:
    def __init__(self, inner):
        self.inner, self.loads, self.fail = inner, 0, False

    def load_firm(self, firm):
        if self.fail:
            raise RuntimeError("GHL down")
        self.loads += 1
        return self.inner.load_firm(firm)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _service(source, firms, catalog, clock, queued):
    return CaseService(source, firms, CategoryCanonicalizer(catalog), ttl_seconds=900, clock=clock,
                       run_in_background=queued.append)


def test_stale_snapshot_is_served_immediately_and_refreshed_in_background(source, firms, catalog):
    counting, clock, queued = CountingSource(source), Clock(), []
    service = _service(counting, firms, catalog, clock, queued)

    first = service.snapshot()                     # first load waits (nothing to show yet)
    loads_after_first = counting.loads
    assert loads_after_first > 0 and not queued

    clock.now += 901                               # TTL passed
    second = service.snapshot()
    assert second is first                         # answered right away with the old data
    assert counting.loads == loads_after_first     # GHL not read inside the request
    assert len(queued) == 1 and service.is_refreshing

    service.snapshot()                             # more clicks while refreshing...
    assert len(queued) == 1                        # ...don't start a second refresh

    queued.pop()()                                 # background refresh finishes
    assert not service.is_refreshing
    assert service.snapshot() is not first         # new data now served
    assert counting.loads > loads_after_first


def test_failed_background_refresh_keeps_previous_data(source, firms, catalog):
    counting, clock, queued = CountingSource(source), Clock(), []
    service = _service(counting, firms, catalog, clock, queued)
    first = service.snapshot()
    clock.now += 901
    service.snapshot()
    counting.fail = True
    # load_firm raising inside the pool propagates out of _load; the worker must swallow it
    queued.pop()()
    assert not service.is_refreshing               # failure released the lock
    assert service.snapshot() is first             # old data still served...
    assert len(queued) == 1                        # ...and the next request retries in the background


def test_refresh_button_waits_for_fresh_data(source, firms, catalog):
    counting, clock, queued = CountingSource(source), Clock(), []
    service = _service(counting, firms, catalog, clock, queued)
    first = service.snapshot()
    fresh = service.snapshot(force_refresh=True)
    assert fresh is not first and not queued
