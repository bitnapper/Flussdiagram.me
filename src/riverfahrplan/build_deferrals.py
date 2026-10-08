"""Explicit local review decisions, separate from OSM mapping and render cache."""
import json
from pathlib import Path
import tempfile

DEFERRALS = {
    'Q91891598': {
        'category': 'unsupported_special_case',
        'reason': 'Baggerelbe Derben: Sonderfall; derzeit nicht als Flussdiagramm unterstützt.',
    },
    'Q258109': {
        'category': 'incomplete_mapping',
        'reason': 'Kleine Schweimke: Mapping unvollständig; ohne belastbare Quelle derzeit nicht korrigierbar.',
    },
}


class BuildDeferrals:
    def __init__(self, output_dir):
        output_dir = Path(output_dir)
        self.path = output_dir.parent / (output_dir.name + '-review-state.json')
        self.state = {'schema_version': 1, 'rivers': {}}
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding='utf-8'))
            if self.state.get('schema_version') != 1 or not isinstance(self.state.get('rivers'), dict):
                raise ValueError(f'Ungültiger Prüfstand: {self.path}')
        self.changed = False

    def result(self, river_id, name, fingerprint):
        decision = DEFERRALS.get(river_id)
        if decision is None:
            return None
        reviewed = self.state['rivers'].get(river_id)
        first_seen = reviewed is None
        if first_seen:
            reviewed = {'data_fingerprint': fingerprint}
            self.state['rivers'][river_id] = reviewed
            self.changed = True
        changed = reviewed['data_fingerprint'] != fingerprint
        return {
            'wikidata_id': river_id, 'name': name,
            'status': 'review_required' if changed else 'deferred',
            **decision,
            'message': ('OSM-Daten geändert; Zurückstellung erneut prüfen. ' if changed else '') + decision['reason'],
            'review': {
                'fingerprint_kind': 'loaded_osm_content_sha256',
                'reviewed_data_fingerprint': reviewed['data_fingerprint'],
                'current_data_fingerprint': fingerprint,
                'data_changed': changed, 'baseline_created': first_seen,
            },
        }

    def save(self):
        if not self.changed:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                         delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(self.state, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        temporary.replace(self.path)
