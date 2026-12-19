"""Validate retained catalogue replies and restore the publisher's key order."""
import math


def decode(value, generator):
    def require(condition):
        if not condition:
            raise ValueError('invalid retained catalogue response')

    def bbox(value):
        require(type(value) is list and len(value) == 4
                and all(type(v) in (int, float) and math.isfinite(v) for v in value)
                and value[0] <= value[2] and value[1] <= value[3])
        return value

    require(type(value) is dict and set(value) == {'schema_version','catalogue','way_river_ids'}
            and type(value['schema_version']) is int and value['schema_version'] == 1)
    source = value['catalogue']
    require(type(source) is dict and set(source) in (
        {'type','schema_version','generator','features'},
        {'type','schema_version','generator','features','bbox'})
        and source['type'] == 'FeatureCollection' and type(source['schema_version']) is int
        and source['schema_version'] == 1 and source['generator'] == generator
        and type(source['features']) is list)
    result = {'type':'FeatureCollection','schema_version':1,'generator':dict(generator),'features':[]}
    ids = []
    for feature in source['features']:
        require(type(feature) is dict and set(feature) in (
            {'type','id','properties','geometry'}, {'type','id','properties','geometry','bbox'})
            and feature['type'] == 'Feature' and type(feature['id']) is str)
        properties = feature['properties']
        names = ['feature_type','wikidata_id','name','waterway_types','osm_relation_ids','osm_way_ids','geometry_complete']
        require(type(properties) is dict and set(properties) in (set(names),set(names)|{'river_id'}))
        require(properties['feature_type'] == 'waterway' and type(properties['geometry_complete']) is bool
                and (properties['name'] is None or type(properties['name']) is str)
                and (properties['wikidata_id'] is None or type(properties['wikidata_id']) is str))
        require(type(properties['waterway_types']) is list
                and all(type(v) is str for v in properties['waterway_types']))
        for key in ['osm_relation_ids','osm_way_ids']:
            require(type(properties[key]) is list and all(type(v) is int for v in properties[key])
                    and properties[key] == sorted(set(properties[key])))
        identity = properties.get('river_id') or properties['wikidata_id']
        require(type(identity) is str and identity and feature['id'] == 'waterway-'+identity)
        ids.append(identity)
        if 'river_id' in properties:
            names.append('river_id')
        geometry = feature['geometry']
        if geometry is not None:
            require(type(geometry) is dict and set(geometry) == {'type','coordinates'}
                    and geometry['type'] in {'LineString','MultiLineString'})
            lines = [geometry['coordinates']] if geometry['type'] == 'LineString' else geometry['coordinates']
            require(type(lines) is list and bool(lines))
            for line in lines:
                require(type(line) is list and len(line) >= 2)
                for point in line:
                    require(type(point) is list and len(point) == 2
                            and all(type(v) in (int,float) and math.isfinite(v) for v in point))
            geometry = {'type':geometry['type'],'coordinates':geometry['coordinates']}
        output = {'type':'Feature','id':feature['id'],
                  'properties':{key:properties[key] for key in names},'geometry':geometry}
        if 'bbox' in feature:
            output['bbox'] = bbox(feature['bbox'])
        result['features'].append(output)
    require(ids == sorted(set(ids)))
    id_set = set(ids)
    if 'bbox' in source:
        result['bbox'] = bbox(source['bbox'])
    require(type(value['way_river_ids']) is list)
    identities = {}
    for item in value['way_river_ids']:
        require(type(item) is dict and set(item) == {'way_id','river_id'}
                and type(item['way_id']) is int and type(item['river_id']) is str
                and item['way_id'] not in identities and item['river_id'] in id_set)
        identities[item['way_id']] = item['river_id']
    return result, identities
