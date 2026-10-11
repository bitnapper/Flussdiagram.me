from dataclasses import dataclass
import networkx as nx
from pyproj import Geod
from .structure_relations import is_waterway_relation
from .river_identity import matching_relation, OSM_WAY_ID, way_only_components
GEOD=Geod(ellps="WGS84")
FLOWING_WATERWAYS=frozenset({"river","stream","canal","drain","ditch","tidal_channel","fairway","fish_pass","wadi","flowline"})
MAIN_CONNECTOR_WATERWAYS=frozenset({"pressurised"})
CATALOGUE_WATERWAYS=FLOWING_WATERWAYS.difference({"fish_pass"})|MAIN_CONNECTOR_WATERWAYS
NON_WATERWAY_GEOMETRY_KEYS=frozenset({
 "highway","railway","aeroway","building","barrier","natural", "landuse",
 "area","water","power","boundary",
})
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
@dataclass
class GraphResult: graph:nx.Graph; directed_votes:nx.DiGraph; main_way_ids:set[int]; main_edge_keys:set[tuple[int,int]]
def edge_key(a,b): return (a,b) if a<b else (b,a)
def determine_main_way_ids(dataset,wikidata_id):
 if OSM_WAY_ID.fullmatch(wikidata_id):
  return way_only_components(dataset,CATALOGUE_WATERWAYS).get(wikidata_id,set())
 direct_ids={w.osm_id for w in dataset.ways.values() if w.tags.get("wikidata")==wikidata_id}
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
def build_graph(dataset,wikidata_id,*,backend="python",rust_command=None):
 if backend not in {"python", "rust", "compare"}: raise ValueError("graph backend must be python, rust or compare")
 if backend != "python":
  from .graph_rust import build_graph_rust, assert_graph_equivalent
  native=build_graph_rust(dataset,wikidata_id,command=rust_command)
  if backend == "rust": return native
  reference=build_graph(dataset,wikidata_id)
  assert_graph_equivalent(reference,native)
  return reference
 main_ids=determine_main_way_ids(dataset,wikidata_id); inferred_ids=inferred_main_way_ids(dataset,wikidata_id); g=nx.Graph(); d=nx.DiGraph(); main_edges=set()
 for w in dataset.ways.values():
  is_main=w.osm_id in main_ids
  if not (is_flowing_waterway(w.tags,is_main=is_main) or (is_main and w.osm_id in inferred_ids)): continue
  for a_id,b_id in zip(w.node_ids,w.node_ids[1:]):
   a,b=dataset.nodes.get(a_id),dataset.nodes.get(b_id)
   if not a or not b or a_id==b_id: continue
   _,_,length=GEOD.inv(a.lon,a.lat,b.lon,b.lat); length=abs(float(length))
   if g.has_edge(a_id,b_id): g[a_id][b_id]["way_ids"].add(w.osm_id); g[a_id][b_id]["is_main"]|=is_main; g[a_id][b_id]["length_m"]=min(g[a_id][b_id]["length_m"],length)
   else: g.add_edge(a_id,b_id,length_m=length,way_ids={w.osm_id},is_main=is_main)
   if d.has_edge(a_id,b_id): d[a_id][b_id]["votes"]+=1
   else: d.add_edge(a_id,b_id,votes=1)
   if is_main: main_edges.add(edge_key(a_id,b_id))
 return GraphResult(g,d,main_ids,main_edges)
def main_component(result):
 g=nx.Graph()
 for a,b in result.main_edge_keys:
  if result.graph.has_edge(a,b): g.add_edge(a,b,**result.graph[a][b])
 if not g.number_of_edges(): raise ValueError("No main-river edges were found")
 comp=max(nx.connected_components(g),key=lambda c:g.subgraph(c).size(weight="length_m")); return g.subgraph(comp).copy()
def choose_mouth(main,directed):
 candidates=[n for n,degree in main.degree if degree==1] or list(main.nodes)
 def score(n):
  incoming=sum(directed[p][n].get("votes",1) for p in directed.predecessors(n) if main.has_edge(p,n)); outgoing=sum(directed[n][s].get("votes",1) for s in directed.successors(n) if main.has_edge(n,s)); return incoming-outgoing,incoming,-outgoing
 return max(candidates,key=score)
def main_path(main,mouth):
 lengths=nx.single_source_dijkstra_path_length(main,mouth,weight="length_m"); source=max(lengths,key=lengths.get); return nx.shortest_path(main,mouth,source,weight="length_m")

def select_main_path(result,*,backend="python",rust_command=None):
 if backend not in {"python", "rust", "compare"}: raise ValueError("main path backend must be python, rust or compare")
 if backend != "python":
  from .main_path_rust import select_main_path_rust, assert_selection_equivalent
  native=select_main_path_rust(result,command=rust_command)
  if backend == "rust": return native
  reference=select_main_path(result)
  assert_selection_equivalent(reference,native)
  return reference
 main=main_component(result); mouth=choose_mouth(main,result.directed_votes)
 return main,mouth,main_path(main,mouth)
