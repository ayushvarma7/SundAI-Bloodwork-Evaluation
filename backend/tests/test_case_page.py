"""The paged case list only returns the requested slice, with server-side search and dataset counts."""
from .test_contract import assert_schema


def test_case_page(client):
    full = client.get("/api/cases").json()
    r = client.get("/api/cases/page", params={"limit": 2})
    assert r.status_code == 200
    page = r.json()
    assert_schema(page, "CasePage")
    assert len(page["items"]) == min(2, len(full)) and page["total"] == len(full)
    assert page["counts"]["all"] == len(full)

    nxt = client.get("/api/cases/page", params={"limit": 2, "offset": 2}).json()
    assert not {c["case_id"] for c in nxt["items"]} & {c["case_id"] for c in page["items"]}

    one = full[0]
    hit = client.get("/api/cases/page", params={"q": one["case_id"]}).json()
    assert one["case_id"] in [c["case_id"] for c in hit["items"]]
    assert client.get("/api/cases/page", params={"q": "zz-no-such-case"}).json()["total"] == 0
    assert client.get("/api/cases/page", params={"limit": 500}).status_code == 422
