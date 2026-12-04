from auth.token import issue_token, refresh_token


def test_refresh_returns_a_token():
    old = issue_token("ada", now=0)
    assert refresh_token("ada", old, now=0) == old


def test_tokens_differ_by_user():
    assert issue_token("ada", now=0) != issue_token("bob", now=0)
