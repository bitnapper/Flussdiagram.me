"""Review-only P4614 inheritance along proven natural tributary connections."""
import re
from collections import defaultdict

QID = re.compile(r'Q[1-9][0-9]*\Z')


def own_basin(entity):
    """Return one unqualified best-rank basin, never a guessed replacement."""
    claims = (entity or {}).get('claims', {}).get('P4614', [])
    active = [c for c in claims if c.get('rank') in ('normal', 'preferred')]
    preferred = [c for c in active if c.get('rank') == 'preferred']
    active = preferred or active
    values = set()
    for claim in active:
        snak = claim.get('mainsnak', {})
        value = snak.get('datavalue', {}).get('value', {})
        qid = value.get('id') if isinstance(value, dict) else None
        if snak.get('snaktype') != 'value' or not isinstance(qid, str) or not QID.fullmatch(qid) or claim.get('qualifiers'):
            return None
        values.add(qid)
    return next(iter(values)) if len(values) == 1 else None


def verified_confluence(model, branch):
    if getattr(model, 'entity_kind', None) == 'waterbody':
        return bool(branch.waterbody_terminal)
    return type(branch.junction_node_id) is int and branch.junction_node_id > 0 and branch.junction_node_id in model.main_path


def natural_connection(model, branch):
    from .wikidata_import import _source_objects, osm_identity
    if branch.kind != 'tributary' or branch.waterway_type not in {'river', 'stream'}:
        return False
    if branch.qa_flags or getattr(branch, 'transfer_role', None) or getattr(branch, 'transfer_connections', ()):
        return False
    branch_records = _source_objects(model, osm_identity(branch))
    if branch.underground and not any(r.get('tags', {}).get('tunnel') == 'culvert' for r in branch_records):
        return False
    records = branch_records + [
        r for r in model.metadata.get('osm_objects', []) if 'main' in r.get('roles', [])]
    for record in records:
        tags = record.get('tags', {})
        if (tags.get('waterway') in {'canal', 'ditch', 'drain', 'pressurised'}
                or tags.get('tunnel', 'no') not in {'no', 'culvert'}
                or tags.get('man_made') in {'adit', 'pipeline'}):
            return False
    mapping_gaps = {'incomplete_waterway_relation', 'unnamed_waterway_gap'}
    if any(f.get('code') in {'reversed_main_way', 'mixed_main_way_direction'}
           or (f.get('severity') == 'error' and f.get('code') not in mapping_gaps)
           for f in model.metadata.get('qa_findings', [])):
        return False
    return verified_confluence(model, branch)


def basin_export(models, entities, retrieved):
    from .wikidata_import import _existing_wikidata_ids, _quickstatements_source_lines
    from .wikidata_tributaries import _usable_entity
    parents, connections, labels = defaultdict(set), [], {}
    contacts = defaultdict(set)
    for model in models:
        for branch in model.branches:
            if branch.kind != 'tributary':
                continue
            ids = _existing_wikidata_ids(model, branch)
            if len(ids) > 1:
                continue
            child = next(iter(ids), None) or branch.river_id or (
                f'R{branch.relation_id}' if branch.relation_id is not None else f'W{branch.way_id}')
            if not re.fullmatch(r'(?:Q|R|W)[1-9][0-9]*', child) or child == model.wikidata_id:
                continue
            parents[child].add(model.wikidata_id)
            contacts[model.wikidata_id, child].add(branch.junction_node_id)
            connections.append((model.wikidata_id, child, natural_connection(model, branch)))
            labels[child] = branch.label
    # An unsafe duplicate connection blocks inheritance for that pair as well.
    unsafe = {(p, c) for p, c, valid in connections if not valid}
    unsafe.update(pair for pair, nodes in contacts.items() if len(nodes) != 1)
    for parent, child, _ in connections:
        for claim in (entities.get(child) or {}).get('claims', {}).get('P403', []):
            snak = claim.get('mainsnak', {})
            value = snak.get('datavalue', {}).get('value', {})
            if snak.get('snaktype') != 'value' or not isinstance(value, dict) or value.get('id') != parent or claim.get('rank') not in {'normal', 'preferred'}:
                unsafe.add((parent, child))
    edges = {(p, c) for p, c, valid in connections if valid and (p, c) not in unsafe and len(parents[c]) == 1}
    own = {q: own_basin(e) for q, e in entities.items() if _usable_entity(entities, q)}
    known = {q: {(basin, q)} for q, basin in own.items() if basin}
    blocked = {q for q,e in entities.items() if isinstance(e, dict) and e.get('claims', {}).get('P4614') and not own.get(q)}
    # Finite set propagation is cycle-safe. Conflicts remain conflicts downstream.
    changed = True
    while changed:
        changed = False
        for parent, child in sorted(edges):
            if own.get(child) or child in blocked or (QID.fullmatch(child) and not _usable_entity(entities, child)):
                continue
            before = known.get(child, set())
            after = before | known.get(parent, set())
            if after != before:
                known[child] = after
                changed = True
    lines, rows = [], []
    for child in sorted(parents):
        if not QID.fullmatch(child):
            continue
        values = known.get(child, set())
        upstream = set().union(*(known.get(p, set()) for p in parents[child]))
        if not upstream:
            continue
        status, reason = 'review', 'Keine eindeutige natürliche Zuflussverbindung; Einzugsgebiet nicht übernommen'
        if isinstance(entities.get(child), dict) and entities[child].get('claims', {}).get('P4614'):
            status, reason = 'existing' if own.get(child) else 'review', 'Vorhandene P4614-Zuordnung bleibt unverändert'
        elif not _usable_entity(entities, child):
            reason = 'Wikidata-Objekt nicht prüfbar'
        elif len({b for b, _ in values}) == 1:
            basin = next(iter(values))[0]
            refs = [{'derived_from': {'property': 'P3452', 'value': origin}}
                    for origin in sorted({o for _,o in values})]
            lines.extend(_quickstatements_source_lines([child, 'P4614', basin], refs))
            status, reason = 'ready', f'Einzugsgebiet {basin} über natürliche Zuflussverbindung abgeleitet; vor Import prüfen'
        elif values:
            reason = 'Widersprüchliche geerbte Einzugsgebiete; manuell prüfen'
        rows.append(dict(name=labels[child], qid=child, direction=f'{child} P4614', property='P4614', status=status, reason=reason))
    return list(dict.fromkeys(lines)), rows
