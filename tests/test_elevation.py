import pytest

from flussdiagramme.elevation import build_profile, main_stem_coordinates, sample_positions


GEOJSON = {"features": [{
    "properties": {"feature_type": "main_stem", "coordinate_order": "source_to_mouth", "wikidata_id": "Q1"},
    "geometry": {"type": "LineString", "coordinates": [[10, 50], [10.001, 50]]},
}]}


class Raster:
    crs = "EPSG:4326"
    count = 1

    def sample(self, points, indexes, masked):
        assert indexes == 1 and masked
        for index, _ in enumerate(points):
            yield [float("nan") if index == 1 else 123.0]


def test_samples_include_endpoints_without_tributaries():
    profile = build_profile(GEOJSON, Raster(), "Synthetic DEM", spacing_m=40)
    samples = profile["samples"]
    assert len(samples) == 3
    assert samples[0]["distance_from_source_m"] == 0
    assert samples[-1]["longitude"] == pytest.approx(10.001, abs=1e-7)
    assert samples[1]["terrain_elevation_m"] is None
    assert profile["profile_type"] == "terrain_surface_along_main_stem"
    assert profile["dem_source"] == "Synthetic DEM"


def test_invalid_main_stem_and_sample_limit():
    with pytest.raises(ValueError, match="Quelle zur Mündung"):
        main_stem_coordinates({"features": [{**GEOJSON["features"][0], "properties": {"feature_type": "main_stem"}}]})
    with pytest.raises(ValueError, match="Zu viele"):
        sample_positions([[10, 50], [10.001, 50]], 0.001, max_samples=100)
