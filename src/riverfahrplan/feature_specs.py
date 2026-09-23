"""Declarative acquisition and classification of network-bound OSM features.

The same specification is consumed by the Overpass and regional PBF input
paths. A ``network_node`` is either a node referenced by a member Way of the
target waterway relation or, for compatible alternative mapping, a direct
node member of that relation.
"""

from dataclasses import dataclass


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
    tags: tuple[tuple[str, str], ...]
    scope: str
    osmium_filter: str
    variants: tuple[FeatureVariant, ...] = ()

    def matches(self, tags):
        return all(tags.get(key) == value for key, value in self.tags)

    def classify(self, tags):
        if not self.matches(tags):
            return None
        for variant in self.variants:
            if variant.matches(tags):
                return variant.kind
        return self.kind

    def overpass_filter(self):
        return "".join(f'["{key}"="{value}"]' for key, value in self.tags)


NETWORK_NODE_FEATURES = (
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
)


def classify_network_node_feature(tags):
    """Return the specialised feature kind, or ``None`` if no spec matches."""
    for spec in NETWORK_NODE_FEATURES:
        kind = spec.classify(tags)
        if kind is not None:
            return kind
    return None


def regional_pbf_feature_filters():
    return tuple(dict.fromkeys(spec.osmium_filter for spec in NETWORK_NODE_FEATURES))


def overpass_network_node_selectors():
    """Select Way nodes and direct relation nodes for every feature family."""
    lines = []
    for spec in NETWORK_NODE_FEATURES:
        tag_filter = spec.overpass_filter()
        lines.extend((
            f" node.main_nodes{tag_filter};",
            f" node(r.river_relations){tag_filter};",
        ))
    return "\n".join(lines)


def query_placeholders():
    return {"NETWORK_NODE_FEATURES": overpass_network_node_selectors()}
