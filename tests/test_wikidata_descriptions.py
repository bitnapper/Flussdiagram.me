import pytest
from flussdiagramme.wikidata_descriptions import tributary_descriptions


@pytest.mark.parametrize('name,receiver', [
    ('Rhein', 'des Rheins'), ('Oder', 'der Oder'), ('Rhume', 'der Rhume'),
    ('Rehberger Graben', 'des Rehberger Grabens'),
    ('Schwarzwasser', 'des Schwarzwassers'),
    ('Große Oker', 'der Großen Oker'), ('Kleiner Bach', 'des Kleinen Bachs'),
    ('Zarün', 'von Zarün'), ('Unbekanntera', 'von Unbekanntera'),
])
def test_german_genitive_or_unknown(name, receiver):
    assert tributary_descriptions(name, bank='left')['de'] == f'linker Nebenfluss {receiver}'


def gender(gender_id, language_id='Q188'):
    return {'rank': 'normal', 'mainsnak': {'datavalue': {'value': {'id': gender_id}}},
            'qualifiers': {'P407': [{'datavalue': {'value': {'id': language_id}}}]}}


def test_german_gender_claim_takes_priority_but_foreign_claim_does_not():
    entity = {'claims': {'P5185': [gender('Q1775415')]}}
    assert tributary_descriptions('Sonderbach', entity)['de'] == 'Nebenfluss der Sonderbach'
    entity['claims']['P5185'] = [gender('Q1775415', 'Q150')]
    assert tributary_descriptions('Sonderbach', entity)['de'] == 'Nebenfluss des Sonderbachs'
    entity['claims']['P5185'].append(gender('Q499327'))
    entity['claims']['P5185'].append(gender('Q1775415'))
    assert tributary_descriptions('Sonderbach', entity)['de'] == 'Nebenfluss von Sonderbach'


def test_localized_labels_and_unknown_bank():
    entity = {'labels': {'de': {'language': 'de', 'value': 'Rhein'},
                         'en': {'language': 'en', 'value': 'Rhine'}}}
    assert tributary_descriptions('Rhein', entity) == {
        'de': 'Nebenfluss des Rheins', 'en': 'tributary of the Rhine'}
    entity['labels']['en'] = {'language': 'de', 'value': 'Rhein'}
    assert tributary_descriptions('Rhein', entity, 'right')['en'] == 'right tributary of the Rhein'


def test_description_fallback_is_not_an_existing_language():
    from flussdiagramme.wikidata_descriptions import missing_descriptions
    entity = {'descriptions': {'de': {'language': 'de', 'value': 'vorhanden'},
                               'en': {'language': 'de', 'for': 'en', 'value': 'vorhanden'}}}
    assert missing_descriptions(entity, {'de': 'neu', 'en': 'new'}) == {'en': 'new'}
    assert missing_descriptions({}, {'de': 'neu'}) == {}
