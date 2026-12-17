"""Blog: super admins write, publish and feature posts; the public sees only published ones."""
from datetime import timedelta

import pytest

from app.cli import main as cli
from app.utils.time import utcnow
from tests.conftest import Api

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def root(api_factory):
    a = api_factory().register("root@example.com", "Platform Root")
    assert cli(["grant-admin", "root@example.com"]) == 0
    return a


def test_only_super_admins_write(root, owner):
    assert owner.get("/admin/blog/posts").status_code == 403
    assert owner.post("/admin/blog/posts", json={"title": "Hi"}).status_code == 403
    assert root.get("/admin/blog/posts").json() == []


def test_write_publish_feature_and_read(root):
    r = root.post("/admin/blog/posts", json={"title": "Follow up leads in 5 minutes!", "category": "Sales",
                                             "tags": ["leads", "Leads", " speed "],
                                             "content": "## Why speed wins\n\n" + "word " * 500})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["slug"] == "follow-up-leads-in-5-minutes" and p["status"] == "draft"
    assert p["tags"] == ["leads", "speed"] and p["reading_minutes"] == 3 and p["author_name"] == "Platform Root"
    pub = Api()
    assert pub.get("/public/blog/posts").json()["total"] == 0  # drafts are hidden
    assert pub.get(f"/public/blog/posts/{p['slug']}").status_code == 404

    img = root.post("/admin/blog/images", files={"file": ("x.png", PNG, "image/png")})
    assert img.status_code == 201 and img.json()["url"].startswith("/api/v1/public/blog/images/")
    assert root.post("/admin/blog/images", files={"file": ("x.png", b"<svg/>", "image/png")}).status_code == 422
    name = img.json()["url"].rsplit("/", 1)[1]
    got = pub.get(f"/public/blog/images/{name}")
    assert got.status_code == 200 and got.headers["content-type"] == "image/png" and got.content == PNG
    assert pub.get("/public/blog/images/..%2F..%2Fsecret.png").status_code == 404
    assert root.patch(f"/admin/blog/posts/{p['id']}", json={"cover_url": "https://evil.example/x.png"}).status_code == 422

    r = root.patch(f"/admin/blog/posts/{p['id']}", json={"status": "published", "featured": True,
                                                         "cover_url": img.json()["url"]})
    assert r.status_code == 200 and r.json()["published_at"]
    lst = pub.get("/public/blog/posts").json()
    assert lst["total"] == 1 and lst["categories"] == ["Sales"] and lst["items"][0]["cover_url"] == img.json()["url"]
    assert "content" not in lst["items"][0] and lst["items"][0]["excerpt"].startswith("Why speed wins")
    assert [x["slug"] for x in pub.get("/public/blog/featured").json()] == [p["slug"]]
    post = pub.get(f"/public/blog/posts/{p['slug']}").json()
    assert post["content"].startswith("## Why speed wins") and post["related"] == []
    assert pub.get("/public/blog/posts", params={"q": "speed"}).json()["total"] == 1
    assert pub.get("/public/blog/posts", params={"category": "Other"}).json()["total"] == 0
    assert root.get(f"/admin/blog/posts/{p['id']}").json()["views"] == 1

    # Same title again: a unique link. A scheduled post stays hidden until its time.
    later = root.post("/admin/blog/posts", json={"title": "Follow up leads in 5 minutes!", "content": "x",
                                                 "status": "published"}).json()
    assert later["slug"] == "follow-up-leads-in-5-minutes-2"
    root.patch(f"/admin/blog/posts/{later['id']}", json={"published_at": (utcnow() + timedelta(days=2)).isoformat()})
    assert pub.get("/public/blog/posts").json()["total"] == 1
    assert root.patch(f"/admin/blog/posts/{later['id']}", json={"slug": p["slug"]}).status_code == 409

    assert root.post("/admin/blog/posts", json={"title": "Empty", "status": "published"}).status_code == 422
    assert root.delete(f"/admin/blog/posts/{p['id']}").status_code == 204
    assert pub.get(f"/public/blog/posts/{p['slug']}").status_code == 404
