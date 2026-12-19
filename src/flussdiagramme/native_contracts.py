"""Portable native compatibility contracts shared with reference adapters."""
from functools import lru_cache

ID_ORDER_CONTRACT = "cpython_64_networkx_filtered_v1"
WGS84_A = 6378137.0
WGS84_F = 1.0 / 298.257223563


def unicode_name_contract():
    """Unicode contract for this interpreter, independent of OSM data."""
    # Cache only the reference normalization table; no dataset or PBF cache.
    return _unicode_name_contract()


@lru_cache(maxsize=1)
def _unicode_name_contract():
    folds = {}
    spaces = []
    for codepoint in range(0x110000):
        char = chr(codepoint)
        folded = char.casefold()
        if folded != char: folds[char] = folded
        if char.isspace(): spaces.append(char)
    return folds, ''.join(spaces)


