from dataclasses import dataclass,field
import xml.etree.ElementTree as ET
@dataclass(slots=True)
class OsmNode: osm_id:int; lon:float; lat:float; tags:dict[str,str]=field(default_factory=dict)
@dataclass(slots=True)
class OsmWay: osm_id:int; node_ids:list[int]; tags:dict[str,str]=field(default_factory=dict)
@dataclass(slots=True)
class OsmRelation: osm_id:int; tags:dict[str,str]; members:list[dict]
@dataclass
class OsmDataset:
    nodes:dict[int,OsmNode]=field(default_factory=dict); ways:dict[int,OsmWay]=field(default_factory=dict); relations:dict[int,OsmRelation]=field(default_factory=dict)
    def merge_dataset(self,other):
        """Merge another normalised dataset by stable OSM object identity."""
        self.nodes.update(other.nodes)
        self.ways.update(other.ways)
        self.relations.update(other.relations)
    def merge_json(self,data):
        for e in data.get("elements",[]):
            typ,oid=e.get("type"),int(e["id"])
            if typ=="node":
                old=self.nodes.get(oid); tags={**(old.tags if old else {}),**e.get("tags",{})}; self.nodes[oid]=OsmNode(oid,float(e["lon"]),float(e["lat"]),tags)
            elif typ=="way":
                old=self.ways.get(oid); tags={**(old.tags if old else {}),**e.get("tags",{})}; self.ways[oid]=OsmWay(oid,list(e.get("nodes",old.node_ids if old else [])),tags)
            elif typ=="relation": self.relations[oid]=OsmRelation(oid,dict(e.get("tags",{})),list(e.get("members",[])))
    def merge_xml(self,source):
        """Merge an OSM XML stream without loading the complete file in memory."""
        for _, element in ET.iterparse(source, events=("end",)):
            element_type = element.tag.rsplit("}", 1)[-1]
            if element_type not in {"node", "way", "relation"}:
                continue

            tags = {
                child.attrib["k"]: child.attrib["v"]
                for child in element
                if child.tag.rsplit("}", 1)[-1] == "tag"
            }
            osm_id = int(element.attrib["id"])
            if element_type == "node":
                old = self.nodes.get(osm_id)
                tags = {**(old.tags if old else {}), **tags}
                self.nodes[osm_id] = OsmNode(
                    osm_id,
                    float(element.attrib["lon"]),
                    float(element.attrib["lat"]),
                    tags,
                )
            elif element_type == "way":
                node_ids = [
                    int(child.attrib["ref"])
                    for child in element
                    if child.tag.rsplit("}", 1)[-1] == "nd"
                ]
                old = self.ways.get(osm_id)
                self.ways[osm_id] = OsmWay(
                    osm_id,
                    node_ids or (old.node_ids if old else []),
                    {**(old.tags if old else {}), **tags},
                )
            else:
                members = [
                    {
                        "type": child.attrib["type"],
                        "ref": int(child.attrib["ref"]),
                        "role": child.attrib.get("role", ""),
                    }
                    for child in element
                    if child.tag.rsplit("}", 1)[-1] == "member"
                ]
                self.relations[osm_id] = OsmRelation(osm_id, tags, members)
            element.clear()
    def to_overpass_json(self):
        els=[]
        for n in self.nodes.values(): els.append({"type":"node","id":n.osm_id,"lon":n.lon,"lat":n.lat,"tags":n.tags})
        for w in self.ways.values(): els.append({"type":"way","id":w.osm_id,"nodes":w.node_ids,"tags":w.tags})
        for r in self.relations.values(): els.append({"type":"relation","id":r.osm_id,"tags":r.tags,"members":r.members})
        return {"elements":els}
