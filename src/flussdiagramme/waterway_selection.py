"""Tag and relation membership selection, independent of graph construction.

These rules are shared by acquisition and the reference graph builder. They
select OSM records only; they do not infer flow direction or compute geometry.
"""
from .structure_relations import is_waterway_relation
from .shared_data import WATER_RULES
from .river_identity import matching_relation, OSM_WAY_ID, way_only_components

FLOWING_WATERWAYS = frozenset(WATER_RULES['flowing'])
MAIN_CONNECTOR_WATERWAYS = frozenset(WATER_RULES['main_connectors'])
CATALOGUE_WATERWAYS = (FLOWING_WATERWAYS | MAIN_CONNECTOR_WATERWAYS).difference(WATER_RULES['catalogue_excluded'])
NON_WATERWAY_GEOMETRY_KEYS = frozenset(WATER_RULES['non_waterway_keys'])
def is_flowing_waterway(tags,is_main=False):
 return tags.get("waterway") in FLOWING_WATERWAYS or (is_main and tags.get("waterway") in MAIN_CONNECTOR_WATERWAYS)


def untyped_waterway_member(tags):
 return not tags.get("waterway") and not NON_WATERWAY_GEOMETRY_KEYS.intersection(tags)


def inferred_main_way_ids(dataset, river_id):
 """Untagged Ways may inherit a flowing type from an explicit main relation."""
 ids=set()
 for relation in dataset.relations.values():
  if not matching_relation(relation,river_id) or not is_waterway_relation(relation): continue
  if not is_flowing_waterway(relation.tags,is_main=True): continue
  for member in relation.members:
   if (member.get("type")!="way" or member.get("ref") is None
       or (member.get("role") or "") not in {"","main_stream"}): continue
   way=dataset.ways.get(int(member["ref"]))
   if way and untyped_waterway_member(way.tags): ids.add(way.osm_id)
 return ids
def determine_main_way_ids(dataset,wikidata_id):
 named = set()
 if OSM_WAY_ID.fullmatch(wikidata_id) or wikidata_id.startswith("Q"):
  named = way_only_components(dataset,CATALOGUE_WATERWAYS).get(wikidata_id,set())
  if OSM_WAY_ID.fullmatch(wikidata_id):
   return named
 direct_ids={w.osm_id for w in dataset.ways.values() if w.tags.get("wikidata")==wikidata_id}
 direct_ids.update(named)
 included_relation_ids=set(); excluded_relation_ids=set()
 for rel in dataset.relations.values():
  if not matching_relation(rel,wikidata_id) or not is_waterway_relation(rel): continue
  for m in rel.members:
   if m.get("type")!="way": continue
   way_id=int(m["ref"]); role=m.get("role","") or ""
   if role in {"side_stream","anabranch","tributary"}: excluded_relation_ids.add(way_id)
   else: included_relation_ids.add(way_id)
 # An explicit non-main relation role overrides wikidata=* on the Way itself.
 # If inconsistent relation memberships contain both roles, an explicit main
 # membership wins so that valid main-stream geometry is not discarded.
 return (direct_ids-excluded_relation_ids)|included_relation_ids
