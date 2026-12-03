"""Regression test for the v5 browser-history import bug (build 9460fb7).

_import_entries built a SearchQuery with window_title= and session_date=,
but the model only has raw_title (no session_date). The TypeError aborted
the whole import tick before commit, so zero history rows were ever imported
once a search URL was in range. The fix uses raw_title and guards the
search step so one bad row cannot discard the whole tick.
"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.models import Base, BrowserHistory, SearchQuery
from tracker.browser_history import BrowserHistoryTracker


@pytest.fixture
def session():
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _entries(now):
    return [
        {'url': 'https://github.com/search?q=fastapi+sqlite',
         'title': 'Search results for "fastapi sqlite" - GitHub',
         'timestamp': now, 'visit_count': 1},
        {'url': 'https://mangomrs.me/company-dairy/',
         'title': 'WorkSense AI - Company Dairy',
         'timestamp': now - timedelta(minutes=2), 'visit_count': 1},
    ]


def test_search_url_does_not_abort_import(session):
    now = datetime.now()
    imported = BrowserHistoryTracker()._import_entries(session, _entries(now), 'Chrome')
    session.commit()

    assert imported == 2
    assert session.query(BrowserHistory).count() == 2
    queries = session.query(SearchQuery).all()
    assert len(queries) == 1
    assert queries[0].query == 'fastapi sqlite'
    assert queries[0].raw_title == 'Search results for "fastapi sqlite" - GitHub'
    assert queries[0].workspace == 'development'


def test_reimport_is_idempotent(session):
    now = datetime.now()
    tracker = BrowserHistoryTracker()
    tracker._import_entries(session, _entries(now), 'Chrome')
    session.commit()
    assert tracker._import_entries(session, _entries(now), 'Chrome') == 0


def test_old_searchquery_kwargs_raise():
    with pytest.raises(TypeError):
        SearchQuery(timestamp=datetime.now(), query='x', source='github',
                    window_title='t', session_date='2026-11-30',
                    workspace='development')
