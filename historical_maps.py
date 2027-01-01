"""Province-level starting scenarios. Run this file after changing the atlas or dates."""
import gzip
import json
from pathlib import Path
from functools import lru_cache

# Unless the era has its own date, take the situation on 1 January.
# Same ISO key is used for successive regimes as elsewhere in the campaign.
INDEPENDENCE = {
    # Last colonial power -> first January as independent
    "FRA": {"SYR":1947,"LBN":1944,"TUN":1957,"MAR":1957,"GIN":1959,"DZA":1963,
            "MLI":1961,"SEN":1961,"CIV":1961,"NER":1961,"BEN":1961,"BFA":1961,
            "MRT":1961,"MDG":1961,"CMR":1961,"GAB":1961,"TCD":1961,"CAF":1961,
            "COG":1961,"TGO":1961,"DJI":1978,"KHM":1954,"LAO":1954},
    "GBR": {"IND":1948,"PAK":1948,"MMR":1949,"LKA":1949,"MYS":1958,"BRN":1984,
            "JOR":1947,"KWT":1962,"ARE":1972,"QAT":1972,"CYP":1961,"MLT":1965,
            "SDN":1956,"GHA":1958,"NGA":1961,"SLE":1962,"GMB":1966,"KEN":1964,
            "UGA":1963,"MWI":1965,"ZMB":1965,"BWA":1967,"LSO":1967,"SWZ":1969,
            "ZWE":1981,"JAM":1963,"TTO":1963,"GUY":1967,"BHS":1974,"BRB":1967,
            "GRD":1975,"DMA":1979,"LCA":1980,"VCT":1980,"ATG":1982,"BLZ":1982,
            "KNA":1984,"FJI":1971,"SLB":1979,"VUT":1981,"TON":1971},
    "PRT": {"AGO":1976,"MOZ":1976,"GNB":1975},
    "BEL": {"COD":1961,"RWA":1963,"BDI":1963},
    "NLD": {"SUR":1976}, "ESP": {"GNQ":1969}, "AUS": {"PNG":1976},
    "USA": {"PHL":1947}, "NZL": {"WSM":1962}, "ZAF": {"NAM":1991},
}
USSR = "ARM AZE BLR EST GEO KAZ KGZ LTU LVA MDA TJK TKM UKR UZB"
YUGOSLAVIA = "HRV BIH SVN SRB MKD MNE"
ROOT = Path(__file__).parent


@lru_cache(maxsize=1)
def source():
    with gzip.open(ROOT / "campaign_map.json.gz", "rt", encoding="utf8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def areas():
    groups = {}
    for i, pid in enumerate(source()["ids"]):
        groups.setdefault(pid.split("-")[0], []).append(i)
    return groups


@lru_cache(maxsize=127)
def scenario(year):
    data = source()
    y = max(1900, min(2026, year))
    owners = data["maps"][data["years"][str(y)]].copy()

    def assign(country, targets):
        for code in targets.split():
            for i in areas()[code]:
                owners[i] = country or code

    def give(country, *indices):
        for i in indices:
            owners[i] = country

    # Borders that the coarse raster had assigned to another continent.
    assign("DNK", "GRL")
    assign("GBR", "FLK")
    assign("FRA", "NCL")
    assign("CHE", "CHE")            # Швейцария нейтральна: в опорной карте 1991 г. её области записаны за соседями
    assign("SWE" if y <= 1905 else "NOR", "NOR")
    assign("DNK" if y < 1919 else "ISL", "ISL")
    assign("GBR" if y < 1922 else "IRL", "IRL")
    if y < 1912:
        assign("TUR", "LBY ALB")

    if 1913 <= y < 1943:
        assign("ITA", "LBY")
    if y < 1945:
        assign("GBR", "MLT CYP LKA SDN SSD")
        assign("FRA", "DZA TUN")
        assign("MAR" if y < 1913 else "FRA", "MAR")
        if y >= 1933:
            assign("IRQ", "IRQ")
        if y >= 1919:
            assign("GBR", "PSE ISR JOR KWT")
            assign("FRA", "LBN SYR")
        if 1942 <= y <= 1944:
            assign("JPN", "MYS PHL")
            if y >= 1943:
                assign("JPN", "IDN")
    if y < 1919:
        assign("DEU" if y < 1915 else "ZAF", "NAM")
        if y < 1915:
            assign("DEU", "CMR TGO TZA")
        if y <= 1910:
            assign("KOR", "KOR PRK")
        if y == 1918:
            # The post-WWI settlement does not yet exist.
            old = data["maps"]["y1914"]
            for code in ("AUT CZE SVK HUN POL ROU HRV SVN BIH SRB UKR BLR LTU LVA EST").split():
                for i in areas()[code]:
                    owners[i] = old[i]
    if y >= 1918:
        assign("FIN", "FIN")
    if 1919 <= y < 1945:
        assign(None, "POL AUT")
        assign("DEU", "DEU")
        give("DEU", 638, 1031, 1032, 1034, 1035, 1036)
        give("RUS", 464, 475)
        give("ROU", 462)
        assign("ROU", "MDA")
        if 1921 <= y <= 1939:
            give("POL", 568, 457, 458, 463, 466, 476)
        assign("CZE", "CZE SVK")
        give("CZE", 461)
        assign("SRB", YUGOSLAVIA)
        if y >= 1939:
            assign("DEU", "AUT CZE")
            assign("SVK", "SVK")
            give("HUN", 461, 1027)
            give("DEU", 572)
        if y >= 1940:
            assign("DEU", "POL")
            give("RUS", 1033, 457, 458, 463, 466, 476)
            assign("RUS", "BLR")
            give("LTU", 568)
        if y >= 1941:
            assign("DEU", "DNK NOR BEL NLD LUX")
            assign("RUS", "MDA LTU LVA EST")
            give("DEU", 572, 324, 327, 332, 341, 343, 344, 345, 2346, 2347)
            give("RUS", 462)
            give("HUN", 1003, 1009, 1010)
        if y >= 1942:
            assign("DEU", "LTU LVA EST BLR SVN SRB")
            assign("HRV", "HRV BIH")
            assign("ITA", "MNE")
            assign("BGR", "MKD")
            assign("ROU", "MDA")
            give("ROU", 462, 464)
            give("DEU", 1033, 457, 458, 459, 460, 463, 465, 466, 475, 476, 478, 480)
            if y < 1944:
                give("DEU", 456, 467, 468, 470, 471, 472, 473, 474, 477, 479)
            else:
                give("RUS", 459, 460, 480)
    if y >= 1914:
        assign("GRC", "GRC")
    if y >= 1922:
        assign("TUR", "TUR")
        assign("EGY", "EGY")
    if 1942 <= y <= 1944:
        assign("DEU" if y == 1944 else "ITA", "GRC")
        give("DEU", 1068, 1073, 1076)
        give("BGR", 1069)
    if 1937 <= y <= 1941:
        assign("ITA", "ETH")
    if 1911 <= y < 1945:
        assign("JPN", "KOR PRK")
    if y < 1945:
        assign("JPN", "TWN")
        if y >= 1933:
            give("JPN", 187, 188, 189)
        if y >= 1919:
            assign("JPN" if y >= 1942 else "FRA", "VNM LAO KHM")
    if y >= 1945:
        assign(None, "KOR PRK DEU AUT POL ROU HUN BGR FIN NOR DNK BEL NLD LUX GRC FRA")
        if 1950 <= y <= 1990:
            give("DDR", 726, 734, 735, 739, 740, 741)
        assign("CZE" if y < 1993 else "SVK", "SVK")
        assign("CZE", "CZE")
        assign("RUS" if y < 1991 else None, USSR)
        give("RUS" if y < 1991 or y >= 2015 else "UKR", 662, 665)
        assign("SRB" if y < 1992 else None, YUGOSLAVIA)
        if y <= 1992:
            assign("SRB", "BIH")
        if y < 2007:
            assign("SRB", "MNE")
        assign("FRA" if y <= 1954 else "VNM", "VNM")
        if 1955 <= y <= 1975:
            for i in areas()["VNM"]:
                owners[i] = data["maps"]["y1962"][i]
        assign("GBR" if y < 1949 else "ISR", "ISR")
        assign("GBR" if y < 1949 else "JOR" if y <= 1967 else "ISR" if y < 1995 else "PSE", "PSE")
        assign("NLD" if y < 1950 else "IDN", "IDN")
        if 1950 <= y < 1963:
            for i in areas()["IDN"]:
                if data["maps"]["y1945"][i] == "NLD":
                    owners[i] = "NLD"
        assign("PRT" if y < 1976 else "IDN" if y < 2000 else "TLS", "TLS")
        assign("GBR" if y < 1952 else "LBY", "LBY")
        assign("ITA" if y < 1961 else "SOM", "SOM")
        assign("GBR" if y < 1962 else "TZA", "TZA")
        assign("GBR" if y < 1953 else "ETH" if y < 1994 else "ERI", "ERI")
        assign("GBR" if y < 1956 else "SDN" if y < 2012 else "SSD", "SSD")
        for power, dates in INDEPENDENCE.items():
            for code, first in dates.items():
                assign(code if y >= first else power, code)
        if y == 1962:  # October 16, after independence
            assign(None, "DZA UGA BDI RWA TTO JAM")
        if 1949 <= y <= 1967:
            give("EGY", 220)
    # Island groups and small states have province ids of the closest mainland.
    pacific = "DEU" if y < 1915 else "JPN" if y < 1945 else "USA"
    give("NLD", 511)
    give("KWT" if y >= 1962 else "GBR", 1503)
    give("MCO", 1526)
    give("GBR", 1907, 2348, 2390)
    give("DEU" if 1941 <= y < 1945 else "GBR", 2346, 2347)
    give("FIN" if y >= 1918 else "RUS", 2349, 2350)
    give("DNK", 2351)
    give("AUS" if y >= 1956 else "GBR", 2352)
    give("AUS" if y >= 1959 else "GBR", 2353)
    give("AUS" if y >= 1915 else "GBR", 2357)
    give("NZL" if y >= 1902 else "GBR", *range(2358, 2364))
    give("FJI" if y >= 1971 else "GBR", 2367)
    give("TON" if y >= 1971 else "GBR", 2370)
    give("SLB" if y >= 1979 else "GBR", 2376, 2377)
    give("TUV" if y >= 1979 else "GBR", 2381)
    give("DEU" if y < 1915 else "JPN" if 1943 <= y < 1945 else "AUS"
         if y < 1969 else "NRU", 2384, 2385)
    give(pacific if y < 1987 else "FSM", 2386, 2387, 2388, 2389)
    give(pacific if y < 1995 else "PLW", 2398, 2399, 2400)
    give("JPN" if 1942 <= y <= 1944 else "USA", 2401)
    give(pacific, 2402, 2403, 2404, 2405)
    give("BHR" if y >= 1972 else "GBR", 2406, 2407)
    give("FRA", 2410)
    give("PRT" if y < 2000 else "CHN", 2411)
    # The island became independent in 1960, except for the two UK bases.
    give("GBR", 143, 2146)
    give("GBR", 2323, 2327, 2328, 2329, 2331, 2332, 2333)
    give("GBR" if y < 1968 else "YEM", 2104)
    if y < 1945:
        assign("GBR", "BHS GMB TTO JAM BLZ GHA KEN UGA NGA ZMB BWA ZWE GUY SLE LSO SWZ MWI "
                      "BRB GRD DMA LCA VCT ATG KNA FJI SLB BRN ARE QAT KWT")
        assign("JPN" if 1943 <= y else "GBR", "MYS BRN")
    give("JPN" if 1943 <= y < 1945 else "GBR" if y < 1964 else
         "MYS" if y < 1966 else "SGP", 2355, 2356)
    give("JPN" if 1942 <= y < 1945 else "GBR" if y < 1998 else "CHN", 2140, 2141)
    # South Asia. The January 1947 start predates partition. Jagged modern
    # administrative areas cannot represent a split jurisdiction within one tile.
    assign("GBR" if y < 1948 else "IND", "IND")
    assign("GBR" if y < 1948 else "PAK", "PAK")
    assign("GBR" if y < 1948 else "PAK" if y < 1972 else "BGD", "BGD")
    assign("JPN" if 1943 <= y <= 1944 else "GBR" if y < 1949 else "MMR", "MMR")
    assign("GBR" if y < 1949 else "LKA", "LKA")
    give("GBR", 2354)
    give("MDV" if y >= 1966 else "GBR", 2382, 2383)
    give("JPN" if 1943 <= y <= 1945 else "GBR" if y < 1948 else "IND", 174)
    give("PRT" if y < 1962 else "IND", 166, 168)
    give("FRA" if y < 1955 else "IND", 171)
    give("GBR" if y < 1969 else "MUS", 2334, 2335, 2336)
    give("JPN" if 1943 <= y <= 1944 else "GBR" if y < 1964 else "MYS", 76, 81, 89)
    # Keep dominions separate once they have their own government.
    give("GBR" if y < 1901 else "AUS", *range(2174,2185))
    give("GBR" if y < 1908 else "NZL", *(i for i in areas()["NZL"] if 2147 <= i <= 2170))
    give("FRA", 2276, 2277, 2278, 2258, 2259)
    give("GBR" if y < 1950 else "CAN", 1968)
    if y >= 1911:
        give("ZAF", *range(501,510))
    return tuple(owners)


def build():
    """Emit only changes to the existing nine templates, once per distinct delta."""
    data = source()
    versions, years = [], {}
    for year in range(1900, 2027):
        base = data["maps"][data["years"][str(year)]]
        delta = {}
        for i, (a, b) in enumerate(zip(base, scenario(year), strict=True)):
            if a != b:
                delta.setdefault(b, []).append(i)
        if delta not in versions:
            versions.append(delta)
        years[year] = versions.index(delta)
    target = ROOT.parent / "telegram miniapp" / "js" / "data" / "history_maps.js"
    obj = json.dumps(dict(years=years, versions=versions), separators=(",", ":"))
    target.write_text("// Generated by historical_maps.py\nwindow.HISTORY_BORDERS="+obj+";\n", encoding="utf8")
    print(len(versions), "border sets,", len(obj), "bytes")


if __name__ == "__main__":
    build()
