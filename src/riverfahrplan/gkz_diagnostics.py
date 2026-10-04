"""Evidence-limited diagnostics; never grants export permission."""
import re
CATEGORIES = {'value_mismatch': ('Widersprüchliche Kennzahlen', 'P1'), 'object_identity_hint': ('Möglicherweise Bauwerk statt Gewässer', 'P1'), 'duplicate_hint': ('Mögliche Wikidata-Dublette', 'P1'), 'section_hint': ('Möglicher Namensabschnitt oder Nebenarm', 'P2'), 'shared_code': ('Mehrfache Kennzahlzuordnung ungeklärt', 'P2'), 'redirected_item': ('Bereits weitergeleitetes Wikidata-Item', 'P3'), 'stale_data': ('Veraltete Aussage oder verzögerter Index', 'P3'), 'evidence_review': ('Belege oder Identität prüfen', 'P2')}

def _values(entity, prop):
    return [c.get('mainsnak', {}).get('datavalue', {}).get('value') for c in entity.get('claims', {}).get(prop, []) if c.get('rank') != 'deprecated']

def classify(row, entities, related_ids, redirects):
    """Names and relationships supply hypotheses, never identity confirmation."""
    qid, code = (row['wikidata_id'], row['gkz'])
    ids = sorted((set(related_ids) | {qid}) - {''})
    findings = []

    def add(category, evidence, action):
        findings.append(dict(category=category, evidence=evidence, action=action))
    for ident in ids:
        e = entities.get(ident, {})
        if ident in redirects:
            add('redirected_item', f'{ident} → {redirects[ident]}', 'OSM-Verweis auf das kanonische Item prüfen und gegebenenfalls aktualisieren; Daten neu einlesen, keine neue GKZ-Korrektur.')
            continue
        claims = e.get('claims', {}).get('P3866', [])
        matching = [c for c in claims if c.get('mainsnak', {}).get('datavalue', {}).get('value') == code]
        active = [v for v in _values(e, 'P3866') if isinstance(v, str)]
        if matching and all((c.get('rank') == 'deprecated' for c in matching)):
            add('stale_data', f"{ident}: {code} nur deprecated; aktive Werte: {', '.join(active) or 'keine'}.", 'Keine erneute Korrektur der alten Aussage; gespeicherte OSM-Kennzahl und PBF-Datenstand prüfen, gegebenenfalls aktualisieren und neu prüfen.')
        elif ident != qid and (not matching) and ('claims' in e):
            add('stale_data', f'{ident}: Query-Service-Zuordnung {code} aktuell nicht bestätigt.', 'Keine Änderung aus dem alten Index-Treffer ableiten; Prüfung später wiederholen.')
        if ident == qid and active and code and (code not in active):
            add('value_mismatch', f"{qid}: OSM/Import {code}; aktive Wikidata-Werte {', '.join(active)}; amtlicher Name {row['official_name']!r}.", 'OSM-Objekte, amtlichen Datensatz und P3866-Quellen räumlich vergleichen; bei widersprüchlichen amtlichen Werten Originalregister prüfen. Keine Seite gilt automatisch als richtig.')
        text = ' '.join((v.get('value', '') for source in ('labels', 'descriptions') for v in e.get(source, {}).values())).casefold()
        if re.search('\\b(durchlass|culvert|wehr|weir|brücke|bridge|staumauer)\\b', text):
            add('object_identity_hint', f'{ident}: Bauwerksbegriff in Name/Beschreibung.', 'OSM-Tags und Item-Typ prüfen; Bauwerk und Wasserlauf unterscheiden. Der Texttreffer ist nur ein Hinweis, keine bestätigte Objektklasse.')
        if re.search('\\b(altarm|nebenarm|unterlauf|oberlauf)\\b|nebenelbe', text):
            add('section_hint', f'{ident}: Abschnitts-/Armbegriff in Name/Beschreibung.', 'Amtlichen Geltungsbereich und Verlauf prüfen; nicht allein wegen gleicher Kennzahl zusammenführen.')
        for target in _values(e, 'P403'):
            if isinstance(target, dict) and target.get('id') in ids and (target['id'] != ident):
                add('section_hint', f"Wikidata P403: {ident} → {target['id']}.", 'Namenswechsel und eigenständigen Zufluss anhand amtlicher Geometrie unterscheiden. P403 allein beweist keine getrennte Kennzahl.')
    for i, first in enumerate(ids):
        e1 = entities.get(first, {})
        name = e1.get('labels', {}).get('de', {}).get('value', '').casefold().strip()
        for second in ids[i + 1:]:
            e2 = entities.get(second, {})
            if name and name == e2.get('labels', {}).get('de', {}).get('value', '').casefold().strip() and (code in _values(e1, 'P3866')) and (code in _values(e2, 'P3866')):
                add('duplicate_hint', f'{first} und {second}: gleicher deutscher Name und aktive Kennzahl {code}.', 'OSM-Relationen, Koordinaten, Artikel und Verlauf vergleichen. Name und Kennzahl beweisen keine Dublette; erst nach Identitätsnachweis zusammenführen.')
    if not findings:
        add('shared_code' if len(ids) > 1 else 'evidence_review', f"Items: {', '.join(ids) or 'keine gültige Wikidata-ID'}; Grund: {row['reason']}.", 'Amtlichen Verlauf und OSM-Objekte vergleichen und Zuordnung je Item belegen; keine automatische Löschung oder Ersatzkennzahl.')
    return dict(categories=';'.join(sorted({f['category'] for f in findings})), priority=min((CATEGORIES[f['category']][1] for f in findings)), findings=findings)
