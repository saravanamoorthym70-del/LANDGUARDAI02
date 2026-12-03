import numpy as np

from ml.scripts.train_satellite_model import (
    select_holdout_blocks,
    shared_features,
    spatial_block_codes,
    spatial_holdout_mask,
)


def test_shared_features_excludes_coordinates_target_and_state_specific_columns():
    first = ["latitude", "longitude", "slope", "NDVI", "only_karnataka", "Decision"]
    second = ["longitude", "latitude", "NDVI", "slope", "only_maharashtra", "Decision"]

    assert shared_features(first, second) == ["slope", "NDVI"]


def test_spatial_holdout_is_deterministic_for_all_pixels_in_same_block():
    latitudes = np.array([12.301, 12.302, 12.321, 12.322, 12.341, 12.342])
    longitudes = np.array([74.801, 74.802, 74.821, 74.822, 74.841, 74.842])
    codes = spatial_block_codes(latitudes, longitudes)

    heldout_blocks = select_holdout_blocks("Karnataka", codes)
    first = spatial_holdout_mask(latitudes, longitudes, heldout_blocks)
    second = spatial_holdout_mask(latitudes, longitudes, heldout_blocks)

    assert first.tolist() == second.tolist()
    assert first[0] == first[1]
    assert first[2] == first[3]
    assert first[4] == first[5]
    assert first.any()
    assert not first.all()
