from conftest import gw_headers
from langchain_core.messages import AIMessage


def post(client, msg="hi", conv="c1", user="u1"):
    return client.post("/v1/chat", json={"message": msg, "conversation_id": conv},
                       headers=gw_headers(user=user))


def test_list_needs_auth_and_starts_empty(make_client):
    c, _ = make_client([AIMessage(content="x")])
    assert c.get("/v1/chats").status_code == 401
    assert c.get("/v1/chats", headers=gw_headers()).json() == {"chats": []}


def test_chats_are_listed_newest_first_with_a_title(make_client):
    c, _ = make_client([AIMessage(content="x")])
    post(c, "How is my P&L?", conv="a")
    post(c, "Second   question\nhere", conv="b")
    post(c, "follow up", conv="a")  # bumps a to the top, keeps its first title
    chats = c.get("/v1/chats", headers=gw_headers()).json()["chats"]
    assert [x["id"] for x in chats] == ["a", "b"]
    assert chats[0]["title"] == "How is my P&L?"
    assert chats[1]["title"] == "Second question here"


def test_list_is_per_user(make_client):
    c, _ = make_client([AIMessage(content="x")])
    post(c, "mine", conv="a", user="u1")
    post(c, "theirs", conv="z", user="u2")
    assert [x["id"] for x in c.get("/v1/chats", headers=gw_headers("u1")).json()["chats"]] == ["a"]
    assert [x["id"] for x in c.get("/v1/chats", headers=gw_headers("u2")).json()["chats"]] == ["z"]


def test_title_hides_secrets(make_client):
    c, _ = make_client([AIMessage(content="x")])
    post(c, "my api_key=sk-supersecretvalue1234 please")
    title = c.get("/v1/chats", headers=gw_headers()).json()["chats"][0]["title"]
    assert "supersecret" not in title


def test_delete_removes_list_entry_and_history_only_for_the_owner(make_client):
    c, _ = make_client([AIMessage(content="answer")])
    post(c, "hello", conv="a")
    other = c.delete("/v1/chat/a", headers=gw_headers("u2"))
    assert other.status_code == 200 and other.json() == {"deleted": False}
    assert c.get("/v1/chat/a/history", headers=gw_headers()).json()["messages"]  # still there
    mine = c.delete("/v1/chat/a", headers=gw_headers())
    assert mine.json() == {"deleted": True}
    assert c.get("/v1/chats", headers=gw_headers()).json() == {"chats": []}
    assert c.get("/v1/chat/a/history", headers=gw_headers()).json()["messages"] == []
    assert c.delete("/v1/chat/bad.id", headers=gw_headers()).status_code == 422
    assert c.delete("/v1/chat/a").status_code == 401


def test_backfill_lists_chats_that_predate_the_chats_table(make_client):
    c, _ = make_client([AIMessage(content="x")])
    post(c, "old question", conv="old1")
    svc, store = c.app.state.service, c.app.state.store

    async def wipe_list_and_backfill():
        await store.conn.execute("DELETE FROM chats")
        await store.conn.commit()
        return await svc.backfill_chats(svc.checkpointer.conn)

    assert c.portal.call(wipe_list_and_backfill) == 1
    chats = c.get("/v1/chats", headers=gw_headers()).json()["chats"]
    assert [(x["id"], x["title"]) for x in chats] == [("old1", "old question")]
    assert c.portal.call(svc.backfill_chats, svc.checkpointer.conn) == 0  # second run is a no-op
