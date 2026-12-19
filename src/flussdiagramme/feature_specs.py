"""Declarative acquisition and classification of point-like OSM features.

The same specifications drive semantic classification, Overpass selectors and
regional PBF filters. ``main_path_node`` features are meaningful only on the
selected main path. A ``network_node`` may additionally be projected when it
is referenced by a member Way or directly by the target waterway relation.
"""

from dataclasses import dataclass


MAIN_PATH_NODE_SCOPE = "main_path_node"
NETWORK_NODE_SCOPE = "network_node"


@dataclass(frozen=True)
class FeatureVariant:
    kind: str
    tags: tuple[tuple[str, str], ...]

    def matches(self, tags):
        return all(tags.get(key) == value for key, value in self.tags)


@dataclass(frozen=True)
class FeatureSpec:
    kind: str
    tags: tuple[tuple[str, str], ...] = ()
    present_tags: tuple[str, ...] = ()
    scope: str = MAIN_PATH_NODE_SCOPE
    osmium_filter: str | None = None
    variants: tuple[FeatureVariant, ...] = ()

    def matches(self, tags):
        return (
            all(tags.get(key) == value for key, value in self.tags)
            and all(key in tags for key in self.present_tags)
        )

    def classify(self, tags):
        if not self.matches(tags):
            return None
        for variant in self.variants:
            if variant.matches(tags):
                return variant.kind
        return self.kind

    def overpass_filter(self):
        exact = "".join(
            f'["{key}"="{value}"]' for key, value in self.tags
        )
        present = "".join(f'["{key}"]' for key in self.present_tags)
        return exact + present


POINT_FEATURES = (
    FeatureSpec("weir", tags=(("waterway", "weir"),),
                osmium_filter="n/waterway=weir"),
    FeatureSpec("dam", tags=(("waterway", "dam"),),
                osmium_filter="n/waterway=dam"),
    FeatureSpec("waterfall", tags=(("waterway", "waterfall"),),
                osmium_filter="n/waterway=waterfall"),
    FeatureSpec("rapids", tags=(("waterway", "rapids"),),
                osmium_filter="n/waterway=rapids"),
    FeatureSpec("lock_gate", tags=(("waterway", "lock_gate"),),
                osmium_filter="n/waterway=lock_gate"),
    FeatureSpec("sluice_gate", tags=(("waterway", "sluice_gate"),),
                osmium_filter="n/waterway=sluice_gate"),
    FeatureSpec("floodgate", tags=(("waterway", "floodgate"),),
                osmium_filter="n/waterway=floodgate"),
    FeatureSpec("fish_pass", tags=(("waterway", "fish_pass"),),
                osmium_filter="n/waterway=fish_pass"),
    FeatureSpec("weir", tags=(("barrier", "weir"),),
                osmium_filter="n/barrier=weir"),
    FeatureSpec("dam", tags=(("barrier", "dam"),),
                osmium_filter="n/barrier=dam"),
    FeatureSpec("spring", tags=(("natural", "spring"),),
                osmium_filter="n/natural=spring"),
    FeatureSpec("ford", present_tags=("ford",), osmium_filter="n/ford"),
    FeatureSpec(
        kind="mine_shaft",
        tags=(("man_made", "mineshaft"),),
        scope=NETWORK_NODE_SCOPE,
        osmium_filter="n/man_made=mineshaft",
        variants=(
            FeatureVariant(
                kind="air_shaft",
                tags=(("mineshaft_type", "air"),),
            ),
        ),
    ),
    # Named main-path nodes are already present as references of waterway
    # Ways. Filtering every named node from a regional PBF would be wasteful.
    FeatureSpec("named_point", present_tags=("name",)),
)


def classify_point_feature(tags, scopes=None):
    """Return the first specialised feature kind matching tags and scope."""
    allowed_scopes = None if scopes is None else set(scopes)
    for spec in POINT_FEATURES:
        if allowed_scopes is not None and spec.scope not in allowed_scopes:
            continue
        kind = spec.classify(tags)
        if kind is not None:
            return kind
    return None


def classify_network_node_feature(tags):
    return classify_point_feature(tags, scopes=(NETWORK_NODE_SCOPE,))


def regional_pbf_feature_filters():
    return tuple(dict.fromkeys(
        spec.osmium_filter
        for spec in POINT_FEATURES
        if spec.osmium_filter is not None
    ))


def overpass_point_feature_selectors():
    """Create scope-aware node selectors for all point feature families."""
    lines = []
    for spec in POINT_FEATURES:
        tag_filter = spec.overpass_filter()
        lines.append(f" node.main_nodes{tag_filter};")
        if spec.scope == NETWORK_NODE_SCOPE:
            lines.append(f" node(r.river_relations){tag_filter};")
    return "\n".join(dict.fromkeys(lines))


def query_placeholders():
    return {
        "POINT_FEATURES": overpass_point_feature_selectors(),
        "TRANSFER_RELATION_IDS": "0",
    }


def feature_rules(scopes=None):
    """Serialize the shared declarative rules, preserving specification order."""
    return [{'kind': spec.kind, 'tags': list(spec.tags),
             'present_tags': list(spec.present_tags), 'variants': [
                 {'kind': v.kind, 'tags': list(v.tags)} for v in spec.variants]}
            for spec in POINT_FEATURES if scopes is None or spec.scope in scopes]


