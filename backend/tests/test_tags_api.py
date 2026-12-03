from tests.test_manage_api import make_capture


def tags_by_name(client) -> dict:
    return {t["name"]: t for t in client.get("/api/tags").json()["tags"]}


def test_list_with_counts_and_seeds(client, device):
    make_capture(client, device, 1_760_000_000_000, tags=["todo"])
    trashed = make_capture(client, device, 1_760_000_001_000, tags=["todo"])
    client.delete(f"/api/captures/{trashed}")
    tags = tags_by_name(client)
    assert tags["todo"]["count"] == 1
    assert tags["tounsi"]["language"] == "ar"
    assert tags["private"]["cloud_allowed"] is False


def test_create_update_conflict(client):
    res = client.post("/api/tags", json={"name": " Quote ", "color": "#aabbcc"})
    assert res.status_code == 201 and res.json()["name"] == "quote"
    assert client.post("/api/tags", json={"name": "quote"}).status_code == 409
    tag_id = res.json()["id"]
    assert client.patch(f"/api/tags/{tag_id}", json={"color": "red"}).status_code == 422
    assert client.patch(f"/api/tags/{tag_id}", json={"language": "xx"}).status_code == 422
    res = client.patch(f"/api/tags/{tag_id}", json={"name": "quotes", "language": "de"})
    assert res.json()["name"] == "quotes" and res.json()["language"] == "de"
    assert client.patch(f"/api/tags/{tag_id}", json={"name": "tounsi"}).status_code == 409


def test_delete_keeps_notes(client, device):
    capture_id = make_capture(client, device, 1_760_000_000_000, tags=["todo", "x"])
    tag_id = tags_by_name(client)["todo"]["id"]
    assert client.delete(f"/api/tags/{tag_id}").status_code == 200
    assert client.get(f"/api/captures/{capture_id}").json()["tags"] == ["x"]


def test_merge(client, device):
    both = make_capture(client, device, 1_760_000_000_000, tags=["todo", "todos"])
    only_source = make_capture(client, device, 1_760_000_001_000, tags=["todos"])
    tags = tags_by_name(client)
    res = client.post(f"/api/tags/{tags['todos']['id']}/merge", json={"into": tags["todo"]["id"]})
    assert res.status_code == 200 and res.json()["count"] == 2
    assert client.get(f"/api/captures/{both}").json()["tags"] == ["todo"]
    assert client.get(f"/api/captures/{only_source}").json()["tags"] == ["todo"]
    assert "todos" not in tags_by_name(client)
    same = tags["todo"]["id"]
    assert client.post(f"/api/tags/{same}/merge", json={"into": same}).status_code == 422
