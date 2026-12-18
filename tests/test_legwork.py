from legwork import core


def test_parse_prices_slots_decline():
    p = core.parse_reply("Price would be 120-150 EUR including parts and labour. Earliest is Thursday 16:00.")
    assert (p["price_low"], p["price_high"]) == (120, 150) and "Thursday" in p["slots"] and "parts" in p["includes"]
    assert core.parse_reply("Sorry, we are fully booked this week.")["declined"]
    assert core.parse_reply("€85 call-out included")["price_low"] == 85


def test_classify():
    assert core.classify("Fix a leaking pipe") == "plumber" and core.classify("New sockets in kitchen") == "electrician"


def test_compare_ranks_cheapest_answer_first():
    b = [dict(id="a", name="A"), dict(id="b", name="B"), dict(id="c", name="C")]
    r = [dict(biz="a", text="€120 Friday", parsed=core.parse_reply("€120 Friday")), dict(biz="b", text="sorry, fully booked", parsed=core.parse_reply("sorry, fully booked")),
         dict(biz="c", text="80 EUR tomorrow 9am", parsed=core.parse_reply("80 EUR tomorrow 9am"))]
    c = core.compare(b, r)
    assert [x["biz"] for x in c] == ["c", "a", "b"] and c[0].get("best")


def test_drafts_contain_job():
    job = dict(title="Fix pipe", description="Leak under sink", area="Kalamaria", when="this week", budget="€150", category="plumber")
    d = core.draft(job, dict(name="Demo Co"), "email", dict(name="Maria"))
    assert "Leak under sink" in d["body"] and "Kalamaria" in d["subject"]
    assert len(core.draft(job, dict(name="Demo Co"), "sms", {})["body"]) < 400


def test_sending_off_without_config(monkeypatch):
    for k in list(__import__("os").environ):
        if k.startswith("LEGWORK_"): monkeypatch.delenv(k)
    assert core.config() == dict(email=None, sms=None)
