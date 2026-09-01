from dataclasses import dataclass,field
@dataclass(slots=True)
class OsmNode: osm_id:int; lon:float; lat:float; tags:dict[str,str]=field(default_factory=dict)
@dataclass(slots=True)
class OsmWay: osm_id:int; node_ids:list[int]; tags:dict[str,str]=field(default_factory=dict)
@dataclass(slots=True)
class OsmRelation: osm_id:int; tags:dict[str,str]; members:list[dict]
@dataclass
class OsmDataset:
    nodes:dict[int,OsmNode]=field(default_factory=dict); ways:dict[int,OsmWay]=field(default_factory=dict); relations:dict[int,OsmRelation]=field(default_factory=dict)
    def merge_json(self,data):
        for e in data.get("elements",[]):
            typ,oid=e.get("type"),int(e["id"])
            if typ=="node":
                old=self.nodes.get(oid); tags={**(old.tags if old else {}),**e.get("tags",{})}; self.nodes[oid]=OsmNode(oid,float(e["lon"]),float(e["lat"]),tags)
            elif typ=="way":
                old=self.ways.get(oid); tags={**(old.tags if old else {}),**e.get("tags",{})}; self.ways[oid]=OsmWay(oid,list(e.get("nodes",old.node_ids if old else [])),tags)
            elif typ=="relation": self.relations[oid]=OsmRelation(oid,dict(e.get("tags",{})),list(e.get("members",[])))
    def to_overpass_json(self):
        els=[]
        for n in self.nodes.values(): els.append({"type":"node","id":n.osm_id,"lon":n.lon,"lat":n.lat,"tags":n.tags})
        for w in self.ways.values(): els.append({"type":"way","id":w.osm_id,"nodes":w.node_ids,"tags":w.tags})
        for r in self.relations.values(): els.append({"type":"relation","id":r.osm_id,"tags":r.tags,"members":r.members})
        return {"elements":els}
