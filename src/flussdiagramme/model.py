from dataclasses import asdict, dataclass, field


@dataclass
class RiverEvent:
    node_id: int | None
    km: float
    kind: str
    label: str
    object_type: str = "node"
    osm_id: int | None = None
    match_method: str | None = None
    matched_node_ids: list[int] = field(default_factory=list)
    matched_km_range: list[float] = field(default_factory=list)
    boundary_object_type: str | None = None
    boundary_osm_id: int | None = None
    side_distance_km: float | None = None
    side_route_index: int | None = None


@dataclass
class RiverPassage:
    object_type: str
    osm_id: int
    kind: str
    label: str | None
    downstream_node_id: int
    upstream_node_id: int
    downstream_km: float
    upstream_km: float
    match_method: str = "shared_main_nodes"
    matched_node_ids: list[int] = field(default_factory=list)


@dataclass
class RiverBranch:
    way_id: int
    kind: str
    label: str | None
    junction_node_id: int
    junction_km: float
    side: str | None = None
    rejoin_node_id: int | None = None
    rejoin_km: float | None = None
    waterway_type: str | None = None
    ref: str | None = None
    way_ids: list[int] = field(default_factory=list)
    relation_id: int | None = None
    wikidata_id: str | None = None
    river_id: str | None = None
    path_node_ids: list[int] = field(default_factory=list)
    path_length_km: float | None = None
    connections: list[dict] = field(default_factory=list)
    name_source: str | None = None
    qa_flags: list[str] = field(default_factory=list)
    underground: bool = False
    side_distance_km: float | None = None
    side_route_index: int | None = None
    side_tributaries: list["RiverBranch"] = field(default_factory=list)
    side_events: list[RiverEvent] = field(default_factory=list)
    side_paths: list[dict] = field(default_factory=list)
    underground_sections: list[list[float]] = field(default_factory=list)
    junction_lon: float | None = None
    junction_lat: float | None = None
    junction_areas: list[dict] = field(default_factory=list)
    transfer_role: str | None = None
    transfer_connections: list[dict] = field(default_factory=list)


@dataclass
class MouthReceiver:
    object_type: str
    osm_id: int
    name: str | None
    kind: str | None
    bank: str | None = None
    wikidata_id: str | None = None
    flow_direction: str | None = None
    connection_kind: str | None = None
    river_id: str | None = None


@dataclass
class SourceBranch:
    name: str
    way_id: int
    way_ids: list[int] = field(default_factory=list)
    relation_id: int | None = None
    wikidata_id: str | None = None
    destination: str | None = None
    waterway_type: str | None = None
    side: str | None = None


@dataclass
class RiverSource:
    """Explicit source description derived from the selected main-path end.

    ``kind`` distinguishes a plain endpoint, a named endpoint, a mapped spring,
    a confluence and a source area.  ``subtype`` preserves the more specific OSM
    area or spring value without making it part of that stable classification.
    """

    kind: str
    object_type: str
    osm_id: int
    name: str | None = None
    subtype: str | None = None
    wikidata_id: str | None = None


@dataclass
class RiverModel:
    wikidata_id: str
    name: str
    mouth_node_id: int
    source_node_id: int
    main_length_km: float
    main_path: list[int]
    events: list[RiverEvent] = field(default_factory=list)
    branches: list[RiverBranch] = field(default_factory=list)
    mouth_receiver: MouthReceiver | None = None
    source_waterbody: MouthReceiver | None = None
    source_donor: MouthReceiver | None = None
    source_kind: str = "point"
    source_branches: list[SourceBranch] = field(default_factory=list)
    passages: list[RiverPassage] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    source: RiverSource | None = None

    def as_dict(self):
        data = asdict(self)
        if self.wikidata_id.startswith(("R", "W")):
            data["river_id"] = self.wikidata_id
            data["wikidata_id"] = None
        return data

    @classmethod
    def from_dict(cls, data):
        """Restore the neutral model written by :meth:`as_dict`."""
        values = dict(data)
        # Browser publications bundle map geometry alongside the neutral model.
        values.pop("geojson", None)
        values["wikidata_id"] = values.get("wikidata_id") or values.pop("river_id", None)
        values.pop("river_id", None)
        values["events"] = [RiverEvent(**item) for item in values.get("events", [])]
        def restore_branch(item):
            record = dict(item)
            record["side_tributaries"] = [
                restore_branch(child) for child in record.get("side_tributaries", [])
            ]
            record["side_events"] = [
                RiverEvent(**event) for event in record.get("side_events", [])
            ]
            return RiverBranch(**record)

        values["branches"] = [restore_branch(item) for item in values.get("branches", [])]
        values["source_branches"] = [
            SourceBranch(**item) for item in values.get("source_branches", [])
        ]
        if values.get("source") is not None:
            values["source"] = RiverSource(**values["source"])
        values["passages"] = [
            RiverPassage(**item) for item in values.get("passages", [])
        ]
        for key in ("mouth_receiver", "source_waterbody", "source_donor"):
            if values.get(key) is not None:
                values[key] = MouthReceiver(**values[key])
        return cls(**values)
