from api.session import SessionStore


def test_renew_keeps_the_user():
    store = SessionStore()
    token = store.open("ada")
    fresh = store.renew(token)
    assert store._sessions[fresh]["user"] == "ada"
