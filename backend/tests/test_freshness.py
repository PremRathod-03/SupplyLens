from app.domain.freshness import classify_freshness


def test_event_invalidates_previous_projection_until_worker_catches_up():
    assert classify_freshness(1, 1, [])['freshness'] == 'CURRENT'
    assert classify_freshness(2, 1, ['PENDING'])['freshness'] == 'PENDING'
    assert classify_freshness(2, 2, [])['freshness'] == 'CURRENT'


def test_failed_missing_and_unqueued_projections_are_never_current():
    assert classify_freshness(2, 1, ['FAILED'])['freshness'] == 'FAILED'
    assert classify_freshness(2, 1, [])['freshness'] == 'STALE'
    assert classify_freshness(0, None, [])['freshness'] == 'STALE'
