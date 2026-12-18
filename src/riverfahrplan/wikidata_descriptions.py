"""Conservative bilingual descriptions for direct river tributaries."""
import re

GENDERS = {'Q499327': 'm', 'Q1775415': 'f', 'Q1775461': 'n'}
# Deliberately use known names and real compounds, not probabilistic endings.
KNOWN = {
    'm': ('Rhein', 'Main', 'Neckar', 'Inn', 'Lech', 'Regen', 'Kocher', 'Kamp',
          'Rhin', 'Alpenrhein', 'Vorderrhein', 'Hinterrhein'),
    'f': ('Elbe', 'Oder', 'Donau', 'Weser', 'Ems', 'Isar', 'Aller', 'Leine',
          'Oker', 'Rhume', 'Bode', 'Söse', 'Sieber', 'Lahn', 'Werra', 'Fulda',
          'Saale', 'Spree', 'Havel', 'Mosel', 'Ruhr', 'Lippe', 'Emscher', 'Sieg',
          'Ahr', 'Nahe', 'Aare', 'Reuss', 'Limmat', 'Thur', 'Drau', 'Mur', 'Enns',
          'Traun', 'Salzach', 'Wertach', 'Wutach', 'Iller', 'Altmühl', 'Ilmenau',
          'Unstrut', 'Helme', 'Leitha', 'Saar', 'Erft', 'Nidda', 'Pegnitz',
          'Regnitz', 'Jagst', 'Ilz', 'Sperrlutter', 'Neile'),
}
GENUS = {name.casefold(): gender for gender, names in KNOWN.items() for name in names}
COMPOUNDS = {'bach': 'm', 'graben': 'm', 'kanal': 'm', 'fluss': 'm',
             'wasser': 'n', 'fleet': 'n', 'bäke': 'f'}
ADJECTIVE = re.compile(r'^(Große[rs]?|Kleine[rs]?|Alte[rs]?|Neue[rs]?|'
                       r'Obere[rs]?|Untere[rs]?|Weiße[rs]?|Schwarze[rs]?|'
                       r'Rote[rs]?|Wilde[rs]?|Vordere[rs]?|Hintere[rs]?) ')


def _item(snak):
    value = snak.get('datavalue', {}).get('value')
    return value.get('id') if isinstance(value, dict) else None


def _explicit_gender(entity):
    """Only gender claims explicitly qualified as German are relevant."""
    claims = [c for c in entity.get('claims', {}).get('P5185', [])
              if c.get('rank') in {'normal', 'preferred'}
              and {_item(s) for s in c.get('qualifiers', {}).get('P407', [])} == {'Q188'}]
    if not claims:
        return None
    claims = [c for c in claims if c['rank'] == 'preferred'] or claims
    values = {GENDERS.get(_item(c.get('mainsnak', {}))) for c in claims}
    return next(iter(values)) if len(values) == 1 and None not in values else 'unknown'


def _name(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    # QuickStatements field separator and newlines cannot occur in a name.
    return value if value and not any(c in value for c in '|\n\r') else None


def _localized_name(entity, language):
    label = entity.get('labels', {}).get(language, {})
    if label.get('language') == language:
        return _name(label.get('value'))
    return None


def german_receiver(name, entity):
    """Return a genitive or an article-free fallback for an unknown genus."""
    article = re.match(r'^(der|die|das) (.+)$', name, re.I)
    if article:
        name = article[2]
    adjective = ADJECTIVE.match(name)
    stem = name[adjective.end():] if adjective else name
    gender = _explicit_gender(entity)
    if gender is None:
        gender = ({'der': 'm', 'die': 'f', 'das': 'n'}[article[1].lower()]
                  if article else GENUS.get(stem.casefold()))
        if gender is None:
            gender = next((g for suffix, g in COMPOUNDS.items()
                           if stem.casefold().endswith(suffix)), None)
    if gender not in {'m', 'f', 'n'}:
        return f'von {name}'
    if adjective:
        name = adjective[1].rstrip('rs') + 'n ' + stem
    if gender == 'f':
        return f'der {name}'
    # Names ending in a sibilant have irregular genitives; prefer a safe fallback
    # unless the final word is the ordinary noun Fluss.
    if stem.casefold().endswith('fluss'):
        return f'des {name}es'
    if stem.casefold().endswith(('s', 'ß', 'x', 'z', 'tz', 'sch')):
        return f'von {name}'
    return f'des {name}s'


def tributary_descriptions(parent_name, entity=None, bank=None):
    """Generate German and English independently, using localized names if available."""
    entity = entity or {}
    de = _localized_name(entity, 'de') or _name(parent_name)
    en = _localized_name(entity, 'en') or de
    descriptions = {}
    if de:
        prefix = {'left': 'linker', 'right': 'rechter'}.get(bank)
        descriptions['de'] = f'{prefix + " " if prefix else ""}Nebenfluss {german_receiver(de, entity)}'
    if en:
        # Keep the German/Osm name as fallback, but do not carry its article over.
        if not _localized_name(entity, 'en'):
            en = re.sub(r'^(der|die|das) ', '', en, flags=re.I)
        if not en.lower().startswith('the '):
            en = 'the ' + en
        prefix = {'left': 'left', 'right': 'right'}.get(bank)
        descriptions['en'] = f'{prefix + " " if prefix else ""}tributary of {en}'
    return descriptions

def missing_descriptions(entity, proposed):
    """Only emit language slots that were actually read and are absent."""
    descriptions = entity.get('descriptions')
    if not isinstance(descriptions, dict):
        return {}
    # wbgetentities can return a fallback under the requested language key.
    # Do not mistake such a fallback for an actual description in that language.
    return {lang: description for lang, description in proposed.items()
            if lang not in descriptions
            or (isinstance(descriptions[lang], dict)
                and isinstance(descriptions[lang].get('language'), str)
                and descriptions[lang]['language'] != lang
                and descriptions[lang].get('for') == lang)}
