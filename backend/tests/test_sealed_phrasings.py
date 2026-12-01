"""Tests for the sealed holdout's own question phrasings: they mirror the base templates' styles and slots,
share no question text with any base template, and keep their ids apart from the base ids."""

from string import Formatter

from finetune.intents import INTENTS, window_for
from finetune.phrasings import SEALED_ID_OFFSET, sealed_templates_for, template_position
from finetune.splits import _normal_question


def _fields(text: str) -> set[str]:
    return {field for _, field, _, _ in Formatter().parse(text) if field}


def _base_normal_texts() -> set[str]:
    return {_normal_question(t.text) for intent in INTENTS for t in intent.templates}


def test_every_intent_has_twelve_sealed_templates_in_the_base_style_order():
    for intent in INTENTS:
        assert len(intent.sealed_templates) == 12, intent.name
        assert [t.style for t in intent.sealed_templates] == [t.style for t in intent.templates], intent.name


def test_sealed_templates_use_only_placeholders_their_intent_base_templates_use():
    for intent in INTENTS:
        base_fields = set().union(*(_fields(t.text) for t in intent.templates))
        for template in intent.sealed_templates:
            assert _fields(template.text) <= base_fields, (template.template_id, _fields(template.text))


def test_sealed_template_has_the_same_placeholders_as_the_base_template_at_its_position():
    for intent in INTENTS:
        for base, sealed in zip(intent.templates, intent.sealed_templates, strict=True):
            assert _fields(sealed.text) == _fields(base.text), (sealed.template_id, base.template_id)


def test_no_sealed_question_text_matches_any_base_template_text_after_normalising():
    base_texts = _base_normal_texts()
    clashes = [
        (t.template_id, t.text)
        for intent in INTENTS
        for t in intent.sealed_templates
        if _normal_question(t.text) in base_texts
    ]
    assert clashes == []


def test_sealed_question_texts_are_unique_among_themselves_after_normalising():
    texts = [_normal_question(t.text) for intent in INTENTS for t in intent.sealed_templates]
    assert len(texts) == len(set(texts))


def test_sealed_ids_are_unique_and_parse_back_to_positions_zero_to_eleven():
    for intent in INTENTS:
        positions = [template_position(t.template_id) for t in intent.sealed_templates]
        assert positions == list(range(12)), intent.name
    sealed_ids = [t.template_id for intent in INTENTS for t in intent.sealed_templates]
    assert len(sealed_ids) == len(set(sealed_ids))


def test_sealed_ids_are_offset_from_the_base_ids_so_they_never_collide():
    base_ids = {t.template_id for intent in INTENTS for t in intent.templates}
    sealed_ids = {t.template_id for intent in INTENTS for t in intent.sealed_templates}
    assert base_ids.isdisjoint(sealed_ids)
    assert sealed_templates_for("upcoming_bills")[0].template_id == f"upcoming_bills.{SEALED_ID_OFFSET:02d}"


def test_base_template_ids_still_parse_to_their_own_positions():
    for intent in INTENTS:
        assert [template_position(t.template_id) for t in intent.templates] == list(range(12)), intent.name


def test_sealed_upcoming_bills_templates_keep_the_base_bill_window_at_each_position():
    intent = next(i for i in INTENTS if i.name == "upcoming_bills")
    for base, sealed in zip(intent.templates, intent.sealed_templates, strict=True):
        assert window_for(sealed) == window_for(base), sealed.template_id
