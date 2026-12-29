from datetime import date

import pytest

from tasks_agent.offline_model import match_title, parse_request, resolve_date

TODAY = date(2026, 12, 29)  # Tuesday


@pytest.mark.parametrize(
    "text, expected",
    [
        ("due today", date(2026, 12, 29)),
        ("by tomorrow", date(2026, 12, 30)),
        ("friday", date(2027, 1, 1)),
        ("next friday", date(2027, 1, 8)),  # skips the Friday still left this week
        ("monday", date(2027, 1, 4)),
        ("next monday", date(2027, 1, 4)),  # already next week
        ("tuesday", date(2027, 1, 5)),  # a weekday name never means today
        ("in 10 days", date(2027, 1, 8)),
        ("next week", date(2027, 1, 5)),
        ("end of week", date(2027, 1, 1)),
        ("on 2027-03-15", date(2027, 3, 15)),
        ("on 2027-02-30", None),
        ("someday", None),
    ],
)
def test_resolve_date(text, expected):
    assert resolve_date(text, TODAY) == expected


def test_create_strips_due_and_priority_from_the_title():
    intent = parse_request("Add a task to book the venue due friday, high priority", TODAY)
    assert intent.action == "create"
    assert intent.args == {"title": "Book the venue", "priority": "HIGH", "due_date": "2027-01-01"}


def test_create_strips_in_n_days_from_the_title():
    # Found by the eval: the title kept "in 10 days" while the due date was set from it.
    intent = parse_request("remind me to renew the TLS certificate in 10 days", TODAY)
    assert intent.args == {"title": "Renew the TLS certificate", "due_date": "2027-01-08"}


def test_create_prefers_a_quoted_title():
    intent = parse_request('create a task called "Delete old logs" for tomorrow', TODAY)
    assert intent.action == "create"  # 'delete' inside the title is not a delete request
    assert intent.args["title"] == "Delete old logs" and intent.args["due_date"] == "2026-12-30"


@pytest.mark.parametrize(
    "text, action, ids, args",
    [
        ("close task 3", "move", [3], {"status": "DONE"}),
        ("mark #2 as done", "move", [2], {"status": "DONE"}),
        ("start working on task 5", "move", [5], {"status": "IN_PROGRESS"}),
        ("move task 4 to in progress", "move", [4], {"status": "IN_PROGRESS"}),
        ("reopen task 4", "move", [4], {"status": "TODO"}),
        ("close tasks 1, 2 and 7", "move", [1, 2, 7], {"status": "DONE"}),
        ("delete task 9", "delete", [9], {}),
        ("remove the due date from task 2", "update", [2], {"clear_due_date": True}),
        ("make task 3 high priority", "update", [3], {"priority": "HIGH"}),
        ("set the priority of task 3 to low", "update", [3], {"priority": "LOW"}),
        ("rename task 2 to Release notes v1.0", "update", [2], {"title": "Release notes v1.0"}),
        ("what is task 2?", "get", [2], {}),
        ("what's overdue?", "list", [], {"overdue": True}),
        ("what am I working on?", "list", [], {"status": "IN_PROGRESS"}),
        ("which tasks are done?", "list", [], {"status": "DONE"}),
        ("sing me a song", "unknown", [], {}),
    ],
)
def test_parse_request(text, action, ids, args):
    intent = parse_request(text, TODAY)
    assert (intent.action, intent.ids, intent.args) == (action, ids, args)


def test_title_queries():
    assert parse_request("close the login bug", TODAY).title_query == "the login bug"
    assert parse_request("start 'Write release notes'", TODAY).title_query == "Write release notes"
    assert parse_request("push the release notes to next monday", TODAY).title_query == "the release notes"


BOARD = [
    {"id": 1, "title": "Fix login bug"},
    {"id": 2, "title": "Write release notes"},
    {"id": 3, "title": "Fix signup bug"},
]


def test_match_title_picks_the_best_overlap():
    assert [t["id"] for t in match_title("the login bug", BOARD)] == [1]
    assert [t["id"] for t in match_title("release notes", BOARD)] == [2]


def test_match_title_reports_ambiguity_and_misses():
    assert [t["id"] for t in match_title("the bug", BOARD)] == [1, 3]
    assert match_title("deploy pipeline", BOARD) == []
    assert match_title("the", BOARD) == []
