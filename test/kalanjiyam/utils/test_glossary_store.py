import json
from unittest.mock import patch

import pytest

from kalanjiyam.utils import glossary as g
from kalanjiyam.utils.translation_engine import TranslationResponse, translate_text


@pytest.fixture
def gdir(tmp_path, monkeypatch):
    (tmp_path / "en-hi").mkdir()
    (tmp_path / "en-hi" / "chemistry.csv").write_text(
        "source,target\n"
        "acid,अम्ल\n"
        "acid rain,अम्ल वर्षा\n"
        "molar volume (gas),मोलर आयतन\n"
        "catalyst,उत्प्रेरक; कैटेलिस्ट\n"
        "the,द\n",
        encoding="utf-8",
    )
    (tmp_path / "en-hi" / "physics.csv").write_text(
        "source,target\nacid,PHYSICS-ACID\nforce,बल\n", encoding="utf-8"
    )
    index = {
        "version": 1,
        "glossaries": [
            {"name": "chemistry", "display_name": "Chemistry", "source_language_code": "en",
             "target_language_code": "hi", "filename": "en-hi/chemistry.csv", "entries": 5},
            {"name": "physics", "display_name": "Physics", "source_language_code": "en",
             "target_language_code": "hi", "filename": "en-hi/physics.csv", "entries": 2},
        ],
    }
    (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setenv("GLOSSARY_DIR", str(tmp_path))
    g._index_cache.clear()
    g._terms_cache.clear()
    return tmp_path


def test_list_glossaries_both_directions(gdir):
    pairs = {(x["name"], x["source_language_code"], x["target_language_code"]) for x in g.list_glossaries()}
    assert ("chemistry", "en", "hi") in pairs
    assert ("chemistry", "hi", "en") in pairs
    assert [x["display_name"] for x in g.list_glossaries("en", "hi")] == ["Chemistry", "Physics"]
    assert g.list_glossaries("en", "ta") == []


def test_list_glossaries_without_dir(monkeypatch):
    monkeypatch.delenv("GLOSSARY_DIR", raising=False)
    assert g.list_glossaries() == []


def test_find_terms_longest_match_plurals_and_stopwords(gdir):
    text = "The catalysts sped up acid rain; the molar volume and acid stayed."
    terms = g.find_terms(text, "en", "hi", "chemistry")
    assert terms == [
        ("catalyst", "उत्प्रेरक; कैटेलिस्ट"),
        ("acid rain", "अम्ल वर्षा"),
        ("molar volume (gas)", "मोलर आयतन"),
        ("acid", "अम्ल"),
    ]


def test_find_terms_first_selected_glossary_wins(gdir):
    assert g.find_terms("acid", "en", "hi", "physics, chemistry") == [("acid", "PHYSICS-ACID")]
    assert g.find_terms("acid", "en", "hi", "chemistry, physics") == [("acid", "अम्ल")]


def test_find_terms_reverse_direction(gdir):
    terms = g.find_terms("यह उत्प्रेरक है", "hi", "en", "chemistry")
    assert terms == [("उत्प्रेरक", "catalyst")]


def test_find_terms_limit(gdir):
    assert len(g.find_terms("acid force catalyst", "en", "hi", "all", limit=2)) == 2


def test_split_selection(gdir):
    local, remote = g.split_selection("chemistry, admin", "en", "hi")
    assert [x["name"] for x in local] == ["chemistry"]
    assert remote == ["admin"]
    local, remote = g.split_selection("all", "en", "hi")
    assert len(local) == 2 and remote == ["all"]


def test_translate_text_passes_matched_terms(gdir):
    captured = {}

    class FakeEngine:
        def translate(self, text, source_lang, target_lang, **kwargs):
            captured.update(kwargs)
            return TranslationResponse("x", source_lang, target_lang, "fake")

    with patch("kalanjiyam.utils.translation_engine.TranslationEngineFactory.create",
               return_value=FakeEngine()) as create:
        translate_text("acid rain falls", "en", "hi", "llm_gemma", glossary="chemistry, admin")

    assert captured["glossary_terms"] == [("acid rain", "अम्ल वर्षा")]
    assert captured["glossary"] == "admin"  # left for the remote service
    # glossary args must not reach engine constructors
    assert "glossary" not in create.call_args.kwargs
    assert "glossary_terms" not in create.call_args.kwargs


def test_format_terms_for_prompt():
    assert g.format_terms_for_prompt([]) == ""
    block = g.format_terms_for_prompt([("acid", "अम्ल")])
    assert "- acid → अम्ल" in block


def test_api_glossaries_merges_local_and_remote(gdir, rama_client, flask_app, monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setitem(flask_app.config, "GLOSSARY_DIR", str(gdir))
    remote = [
        {"name": "chemistry", "source_language_code": "en", "target_language_code": "hi"},
        {"name": "administrative", "source_language_code": "en", "target_language_code": "mr"},
    ]
    with patch("httpx.Client.get") as mock_get:
        mock_get.return_value = Mock(status_code=200, json=Mock(return_value=remote))
        r = rama_client.get("/api/glossaries")
    names = [(x["name"], x["source_language_code"], x["target_language_code"]) for x in r.json]
    assert names.count(("chemistry", "en", "hi")) == 1  # local wins, no duplicate
    assert ("administrative", "en", "mr") in names
    assert ("physics", "hi", "en") in names
