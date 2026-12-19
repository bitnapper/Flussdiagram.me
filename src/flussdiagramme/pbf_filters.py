"""Declarative PBF acquisition filters, independent of dataset loading."""
from .feature_specs import regional_pbf_feature_filters


# Osmium expressions are ORed. QID-tagged ways and relations form catalogue
# candidates; all waterway relations are also retained so their identity and
# complete member geometry remain available when the QID sits on a member way.
OSMIUM_FILTER_EXPRESSIONS = (
    "wr/wikidata",
    "r/type=waterway",
    "r/waterway",
    "r/barrier=weir,dam",
)

# The regional renderer additionally needs the nearby network, water areas and
# linear structures that the per-river Overpass queries would normally return.
REGIONAL_FILTER_EXPRESSIONS = (
    *regional_pbf_feature_filters(),
    "w/waterway",
    "r/type=waterway",
    "r/waterway",
    "r/barrier=weir,dam",
    "wr/natural=water",
    "wr/water",
    "w/natural=coastline",
    "w/barrier=weir,dam",
    # Grade-separated ways usually have no shared node with the waterway.
    # Keep their geometry so the per-river subset can test real crossings.
    "w/bridge",
)

# Extract boundaries separately: their member geometries must not be copied
# into each river's network subset.
BOUNDARY_FILTER_EXPRESSIONS = (
    "wr/boundary=administrative,national_park,protected_area",
)


