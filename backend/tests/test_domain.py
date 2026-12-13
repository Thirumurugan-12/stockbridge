import pytest

from app import db, domain, enterprise


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db._local.__dict__.clear()
    db.init(reset=True)
    yield
    db._local.__dict__.clear()


def draft_with_dressing(unit="packs"):
    r = domain.new_draft()
    domain.set_line(r["id"], "DRS-1010", 12, unit)
    domain.set_slot(r["id"], "TUE-1000")
    return r["id"]


def test_pieces_for_pack_item_is_unclear_and_blocks_readback():
    rid = draft_with_dressing("pieces")
    req = domain.get_request(rid)
    assert "DRS-1010:unit" in req["unclear"]
    rb = domain.read_back(rid)
    assert rb["ok"] is False
    with pytest.raises(domain.RuleError):
        domain.confirm(rid)
    assert domain.get_request(rid)["status"] == "draft"


def test_correction_logs_change_and_requires_fresh_readback():
    rid = draft_with_dressing("pieces")
    domain.set_line(rid, "DRS-1010", 12, "packs")
    req = domain.get_request(rid)
    corr = [e for e in req["events"] if e["kind"] == "corrected"]
    assert corr and corr[-1]["detail"]["changes"]["unit"] == ["piece", "pack"]
    assert domain.read_back(rid)["ok"]
    domain.set_line(rid, "DRS-1010", 10, "packs")  # change after read-back
    with pytest.raises(domain.RuleError, match="Read it back again"):
        domain.confirm(rid)
    domain.read_back(rid)
    assert domain.confirm(rid)["status"] == "confirmed"


def test_confirm_is_idempotent():
    rid = draft_with_dressing()
    domain.read_back(rid)
    a = domain.confirm(rid)
    b = domain.confirm(rid)
    assert a["status"] == b["status"] == "confirmed"
    assert sum(1 for e in b["events"] if e["kind"] == "confirmed") == 1


def test_partial_ack_keeps_balance_on_same_request():
    rid = draft_with_dressing()
    domain.read_back(rid)
    domain.confirm(rid)
    req = domain.acknowledge(rid, {"DRS-1010": 8})
    assert req["status"] == "acknowledged"
    assert req["totals"] == {"requested": 12, "ready": 8, "outstanding": 4}
    assert req["lines"][0]["qty_outstanding"] == 4
    ev = [e for e in req["events"] if e["kind"] == "acknowledged"][-1]
    assert ev["actor"] == "R. Murugan" and ev["detail"]["partial"] is True


def test_ack_rejects_more_than_on_hand_or_requested():
    rid = draft_with_dressing()
    domain.read_back(rid)
    domain.confirm(rid)
    with pytest.raises(domain.RuleError):
        domain.acknowledge(rid, {"DRS-1010": 13})
    with pytest.raises(domain.RuleError, match="on hand"):
        domain.acknowledge(rid, {"DRS-1010": 10})  # only 8 on hand


def test_cannot_edit_after_confirm():
    rid = draft_with_dressing()
    domain.read_back(rid)
    domain.confirm(rid)
    with pytest.raises(domain.RuleError):
        domain.set_line(rid, "DRS-1010", 1, "packs")


def test_tamil_lookup_and_local_checklist_has_source():
    assert domain.lookup_item("டிரஸ்ஸிங் பேக்")[0]["code"] == "DRS-1010"
    assert domain.lookup_item("paracetamol")[0]["code"] == "PCM-500"
    c = enterprise.checklist_for(domain.item("DRS-1010"))
    assert c["sources"] and c["sources"][0]["link"].startswith("/sources/")


def test_above_ceiling_needs_medical_officer_approval_on_current_version():
    r = domain.new_draft()
    rid = r["id"]
    domain.set_line(rid, "DRS-1010", 30, "packs")  # ceiling 20
    domain.set_slot(rid, "TUE-1000")
    assert domain.read_back(rid)["ok"]
    req = domain.get_request(rid)
    assert req["needs_approval"] and not req["can_confirm"]
    with pytest.raises(domain.RuleError):
        domain.confirm(rid)
    domain.approve(rid)
    assert domain.get_request(rid)["can_confirm"]
    domain.set_line(rid, "DRS-1010", 31, "packs")  # change voids approval and read-back
    req = domain.get_request(rid)
    assert req["needs_approval"] and req["approval"]["current"] is False
    domain.approve(rid)
    domain.read_back(rid)
    assert domain.confirm(rid)["status"] == "confirmed"


def test_approve_refused_when_nothing_above_ceiling():
    rid = draft_with_dressing("packs")
    with pytest.raises(domain.RuleError):
        domain.approve(rid)


def test_brief_template_facts(monkeypatch):
    from app import brief
    monkeypatch.setattr(brief, "_gemini", lambda f: None)
    out = brief.brief()
    assert out["source"] == "template"
    assert {r["id"] for r in out["facts"]["to_prepare"]} >= {"REQ-0406", "REQ-0410", "REQ-0411"}
    assert out["text"]["en"]


def test_new_draft_retries_when_id_taken_by_a_concurrent_draft(monkeypatch):
    first = domain.new_draft()["id"]
    ids = iter([first, first])  # another device grabbed this id between check and insert
    real = domain._next_id
    monkeypatch.setattr(domain, "_next_id", lambda: next(ids, None) or real())
    second = domain.new_draft()["id"]
    assert second != first and domain.get_request(second)["status"] == "draft"
