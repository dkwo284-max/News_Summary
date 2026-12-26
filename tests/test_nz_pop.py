from nz_pop import build, slug

CSV = """DATAFLOW,CEN23_YEAR_001,CEN23_GEO_008,CEN23_ETH_003,CEN23_AGE_003,CEN23_GEN_002,OBS_VALUE
x,2023,001: Far North District,777777: Total,99: Total,99: Total,71430
x,2023,076: Auckland,777777: Total,99: Total,99: Total,1656486
x,2023,07615: Maungakiekie-Tāmaki Local Board Area,777777: Total,99: Total,99: Total,78102
x,2023,022: Hawkes Bay,777777: Total,99: Total,99: Total,175074
x,2023,01: Northland Region,777777: Total,99: Total,99: Total,194007
x,2023,999: Area Outside Territorial Authority,777777: Total,99: Total,99: Total,-999
"""


def test_slug_matches_the_map_keys():
    assert slug("Queenstown-Lakes District") == "queenstownlakesdistrict"
    assert slug("Central Hawke's Bay District") == "centralhawkesbaydistrict"
    assert slug("Ōtara-Papatoetoe Local Board Area") == "otarapapatoetoe"


def test_build_sorts_rows_into_councils_boards_and_regions():
    got = build(CSV)
    assert got["areas"] == {"ta:farnorthdistrict": 71430, "ta:aucklandcity": 1656486, "lb:maungakiekietamaki": 78102}
    assert got["regions"] == {"northland": 194007}
