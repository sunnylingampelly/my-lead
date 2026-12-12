"""Saved views on the Leads and Deals lists: save the current filters (never the page number), share them with the
team, apply, rename, update and delete; others' private views stay private and others can't change a shared view."""
from tests.conftest import invite_and_join


def test_save_share_and_delete_views(owner):
    a = owner
    b = f"/apps/{a.app['id']}/views"
    assert a.get(f"{b}?page=deals").json() == []
    r = a.post(b, json={"page": "deals", "name": "  My   open deals ", "query": "?owner=me&view=list&page=3&new=1"})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["name"] == "My open deals" and v["query"] == "owner=me&view=list" and v["mine"] and not v["shared"]
    dup = a.post(b, json={"page": "deals", "name": "my open DEALS", "query": "owner=me"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "NAME_TAKEN"
    assert a.post(b, json={"page": "deals", "name": "  ", "query": "x=1"}).json()["error"]["code"] == "NAME_REQUIRED"
    assert a.get(f"{b}?page=contacts").json()["error"]["code"] == "INVALID_PAGE"
    # Leads views are separate from deals views.
    assert a.get(f"{b}?page=leads").json() == []
    u = a.patch(f"{b}/{v['id']}", json={"query": "owner=me&pipeline=p1", "shared": True}).json()
    assert u["query"] == "owner=me&pipeline=p1" and u["shared"] is True
    assert a.delete(f"{b}/{v['id']}").status_code == 204
    assert a.get(f"{b}?page=deals").json() == []


def test_teammates_see_shared_views_only_and_cannot_change_them(owner):
    a = owner
    b = f"/apps/{a.app['id']}/views"
    private = a.post(b, json={"page": "leads", "name": "Mine only", "query": "mine=1"}).json()
    shared = a.post(b, json={"page": "leads", "name": "Hot leads", "query": "min=70", "shared": True}).json()
    rep = invite_and_join(a, "rep@example.com", "sales_rep", [a.app["id"]])
    seen = rep.get(f"{b}?page=leads").json()
    assert [v["name"] for v in seen] == ["Hot leads"] and seen[0]["mine"] is False
    assert seen[0]["owner"] == "Olivia Owner" and seen[0]["can_delete"] is False
    assert rep.patch(f"{b}/{shared['id']}", json={"name": "Mine now"}).status_code == 404
    assert rep.delete(f"{b}/{shared['id']}").status_code == 404
    assert rep.delete(f"{b}/{private['id']}").status_code == 404
    # Their own view, alongside the shared one.
    assert rep.post(b, json={"page": "leads", "name": "Hot leads", "query": "min=80"}).status_code == 201
    assert sorted(v["mine"] for v in rep.get(f"{b}?page=leads").json()) == [False, True]
