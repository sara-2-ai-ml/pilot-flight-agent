"""Pilot's coverage area: European airports, and European towns that have none.

Pilot books flights inside Europe only (for now). This module is the single source of
truth for:

* which airports are covered (``EUROPE_AIRPORTS``),
* the names people use for their cities, in English, the local language and Albanian
  (``CITY_ALIASES``),
* towns without an airport and the airport travellers actually use instead
  (``TOWNS_WITHOUT_AIRPORT``),
* well-known places outside Europe, so Pilot can say clearly that they're not covered
  yet instead of asking the same question again (``OUTSIDE_EUROPE_PLACES``).

Claude can map any European town to its nearest airport by itself; the town table
below makes the common cases work without Claude too (limited mode, tests).
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Airport:
    code: str
    city: str  # English name, used in English replies
    city_sq: str  # Albanian name, used in Albanian replies
    country: str
    lat: float
    lon: float
    tz: str


def _a(code, city, city_sq, country, lat, lon, tz) -> tuple[str, Airport]:
    return code, Airport(code, city, city_sq or city, country, lat, lon, tz)


# fmt: off
EUROPE_AIRPORTS: dict[str, Airport] = dict([
    # Albania, Kosovo, North Macedonia, Montenegro, Serbia, Bosnia
    _a("TIA", "Tirana", "Tiranë", "Albania", 41.41, 19.72, "Europe/Tirane"),
    _a("PRN", "Pristina", "Prishtinë", "Kosovo", 42.57, 21.04, "Europe/Belgrade"),
    _a("SKP", "Skopje", "Shkup", "North Macedonia", 41.96, 21.62, "Europe/Skopje"),
    _a("OHD", "Ohrid", "Ohër", "North Macedonia", 41.18, 20.74, "Europe/Skopje"),
    _a("TGD", "Podgorica", "Podgoricë", "Montenegro", 42.36, 19.25, "Europe/Podgorica"),
    _a("TIV", "Tivat", "Tivar", "Montenegro", 42.40, 18.72, "Europe/Podgorica"),
    _a("BEG", "Belgrade", "Beograd", "Serbia", 44.82, 20.31, "Europe/Belgrade"),
    _a("INI", "Niš", "Nish", "Serbia", 43.34, 21.85, "Europe/Belgrade"),
    _a("SJJ", "Sarajevo", "Sarajevë", "Bosnia and Herzegovina", 43.82, 18.33, "Europe/Sarajevo"),
    # Croatia, Slovenia
    _a("ZAG", "Zagreb", "Zagreb", "Croatia", 45.74, 16.07, "Europe/Zagreb"),
    _a("SPU", "Split", "Split", "Croatia", 43.54, 16.30, "Europe/Zagreb"),
    _a("DBV", "Dubrovnik", "Dubrovnik", "Croatia", 42.56, 18.27, "Europe/Zagreb"),
    _a("ZAD", "Zadar", "Zadar", "Croatia", 44.11, 15.35, "Europe/Zagreb"),
    _a("PUY", "Pula", "Pula", "Croatia", 44.89, 13.92, "Europe/Zagreb"),
    _a("LJU", "Ljubljana", "Lubjanë", "Slovenia", 46.22, 14.46, "Europe/Ljubljana"),
    # Greece, Cyprus, Turkey (European side and main hubs)
    _a("ATH", "Athens", "Athinë", "Greece", 37.94, 23.94, "Europe/Athens"),
    _a("SKG", "Thessaloniki", "Selanik", "Greece", 40.52, 22.97, "Europe/Athens"),
    _a("CFU", "Corfu", "Korfuz", "Greece", 39.60, 19.91, "Europe/Athens"),
    _a("HER", "Heraklion", "Heraklion", "Greece", 35.34, 25.18, "Europe/Athens"),
    _a("RHO", "Rhodes", "Rodos", "Greece", 36.41, 28.09, "Europe/Athens"),
    _a("JTR", "Santorini", "Santorini", "Greece", 36.40, 25.48, "Europe/Athens"),
    _a("JMK", "Mykonos", "Mikonos", "Greece", 37.44, 25.35, "Europe/Athens"),
    _a("CHQ", "Chania", "Hania", "Greece", 35.53, 24.15, "Europe/Athens"),
    _a("LCA", "Larnaca", "Larnaka", "Cyprus", 34.88, 33.62, "Asia/Nicosia"),
    _a("PFO", "Paphos", "Pafos", "Cyprus", 34.72, 32.49, "Asia/Nicosia"),
    _a("IST", "Istanbul", "Stamboll", "Turkey", 41.26, 28.74, "Europe/Istanbul"),
    _a("SAW", "Istanbul Sabiha Gökçen", "Stamboll Sabiha Gökçen", "Turkey", 40.90, 29.31, "Europe/Istanbul"),
    # Italy, Malta
    _a("FCO", "Rome", "Romë", "Italy", 41.80, 12.25, "Europe/Rome"),
    _a("CIA", "Rome Ciampino", "Romë Ciampino", "Italy", 41.80, 12.59, "Europe/Rome"),
    _a("MXP", "Milan", "Milano", "Italy", 45.63, 8.72, "Europe/Rome"),
    _a("LIN", "Milan Linate", "Milano Linate", "Italy", 45.45, 9.28, "Europe/Rome"),
    _a("BGY", "Bergamo", "Bergamo", "Italy", 45.67, 9.70, "Europe/Rome"),
    _a("VCE", "Venice", "Venecia", "Italy", 45.51, 12.35, "Europe/Rome"),
    _a("BLQ", "Bologna", "Bolonja", "Italy", 44.53, 11.29, "Europe/Rome"),
    _a("FLR", "Florence", "Firence", "Italy", 43.81, 11.20, "Europe/Rome"),
    _a("PSA", "Pisa", "Piza", "Italy", 43.68, 10.39, "Europe/Rome"),
    _a("NAP", "Naples", "Napoli", "Italy", 40.88, 14.29, "Europe/Rome"),
    _a("BRI", "Bari", "Bari", "Italy", 41.14, 16.76, "Europe/Rome"),
    _a("BDS", "Brindisi", "Brindizi", "Italy", 40.66, 17.95, "Europe/Rome"),
    _a("TRN", "Turin", "Torino", "Italy", 45.20, 7.65, "Europe/Rome"),
    _a("VRN", "Verona", "Verona", "Italy", 45.40, 10.89, "Europe/Rome"),
    _a("GOA", "Genoa", "Genova", "Italy", 44.41, 8.84, "Europe/Rome"),
    _a("CTA", "Catania", "Katania", "Italy", 37.47, 15.07, "Europe/Rome"),
    _a("PMO", "Palermo", "Palermo", "Italy", 38.18, 13.10, "Europe/Rome"),
    _a("CAG", "Cagliari", "Kaliari", "Italy", 39.25, 9.06, "Europe/Rome"),
    _a("MLA", "Malta", "Maltë", "Malta", 35.86, 14.48, "Europe/Malta"),
    # Germany, Austria, Switzerland
    _a("FRA", "Frankfurt", "Frankfurt", "Germany", 50.03, 8.57, "Europe/Berlin"),
    _a("MUC", "Munich", "Mynih", "Germany", 48.35, 11.79, "Europe/Berlin"),
    _a("BER", "Berlin", "Berlin", "Germany", 52.37, 13.50, "Europe/Berlin"),
    _a("HAM", "Hamburg", "Hamburg", "Germany", 53.63, 9.99, "Europe/Berlin"),
    _a("DUS", "Düsseldorf", "Dyseldorf", "Germany", 51.29, 6.77, "Europe/Berlin"),
    _a("CGN", "Cologne", "Këln", "Germany", 50.87, 7.14, "Europe/Berlin"),
    _a("STR", "Stuttgart", "Shtutgart", "Germany", 48.69, 9.22, "Europe/Berlin"),
    _a("NUE", "Nuremberg", "Nuremberg", "Germany", 49.50, 11.08, "Europe/Berlin"),
    _a("HAJ", "Hanover", "Hanover", "Germany", 52.46, 9.69, "Europe/Berlin"),
    _a("LEJ", "Leipzig", "Lajpcig", "Germany", 51.42, 12.24, "Europe/Berlin"),
    _a("DRS", "Dresden", "Dresden", "Germany", 51.13, 13.77, "Europe/Berlin"),
    _a("BRE", "Bremen", "Bremen", "Germany", 53.05, 8.79, "Europe/Berlin"),
    _a("VIE", "Vienna", "Vjenë", "Austria", 48.11, 16.57, "Europe/Vienna"),
    _a("SZG", "Salzburg", "Salcburg", "Austria", 47.79, 13.00, "Europe/Vienna"),
    _a("INN", "Innsbruck", "Insbruk", "Austria", 47.26, 11.34, "Europe/Vienna"),
    _a("GRZ", "Graz", "Grac", "Austria", 46.99, 15.44, "Europe/Vienna"),
    _a("ZRH", "Zurich", "Cyrih", "Switzerland", 47.46, 8.55, "Europe/Zurich"),
    _a("GVA", "Geneva", "Gjenevë", "Switzerland", 46.24, 6.11, "Europe/Zurich"),
    _a("BSL", "Basel", "Bazel", "Switzerland", 47.59, 7.53, "Europe/Zurich"),
    # France, Benelux
    _a("CDG", "Paris", "Paris", "France", 49.01, 2.55, "Europe/Paris"),
    _a("ORY", "Paris Orly", "Paris Orly", "France", 48.72, 2.38, "Europe/Paris"),
    _a("NCE", "Nice", "Nicë", "France", 43.66, 7.21, "Europe/Paris"),
    _a("LYS", "Lyon", "Lion", "France", 45.73, 5.08, "Europe/Paris"),
    _a("MRS", "Marseille", "Marsejë", "France", 43.44, 5.22, "Europe/Paris"),
    _a("TLS", "Toulouse", "Tuluzë", "France", 43.63, 1.37, "Europe/Paris"),
    _a("BOD", "Bordeaux", "Bordo", "France", 44.83, -0.72, "Europe/Paris"),
    _a("NTE", "Nantes", "Nant", "France", 47.15, -1.61, "Europe/Paris"),
    _a("BRU", "Brussels", "Bruksel", "Belgium", 50.90, 4.48, "Europe/Brussels"),
    _a("CRL", "Brussels Charleroi", "Bruksel Charleroi", "Belgium", 50.46, 4.45, "Europe/Brussels"),
    _a("AMS", "Amsterdam", "Amsterdam", "Netherlands", 52.31, 4.76, "Europe/Amsterdam"),
    _a("EIN", "Eindhoven", "Ajndhoven", "Netherlands", 51.45, 5.37, "Europe/Amsterdam"),
    _a("RTM", "Rotterdam", "Roterdam", "Netherlands", 51.96, 4.44, "Europe/Amsterdam"),
    _a("LUX", "Luxembourg", "Luksemburg", "Luxembourg", 49.63, 6.21, "Europe/Luxembourg"),
    # UK, Ireland
    _a("LHR", "London", "Londër", "United Kingdom", 51.47, -0.45, "Europe/London"),
    _a("LGW", "London Gatwick", "Londër Gatwick", "United Kingdom", 51.15, -0.18, "Europe/London"),
    _a("STN", "London Stansted", "Londër Stansted", "United Kingdom", 51.89, 0.24, "Europe/London"),
    _a("LTN", "London Luton", "Londër Luton", "United Kingdom", 51.87, -0.37, "Europe/London"),
    _a("MAN", "Manchester", "Mançester", "United Kingdom", 53.35, -2.27, "Europe/London"),
    _a("BHX", "Birmingham", "Birmingam", "United Kingdom", 52.45, -1.75, "Europe/London"),
    _a("EDI", "Edinburgh", "Edinburg", "United Kingdom", 55.95, -3.37, "Europe/London"),
    _a("GLA", "Glasgow", "Glasgou", "United Kingdom", 55.87, -4.43, "Europe/London"),
    _a("BRS", "Bristol", "Bristol", "United Kingdom", 51.38, -2.72, "Europe/London"),
    _a("DUB", "Dublin", "Dublin", "Ireland", 53.42, -6.27, "Europe/Dublin"),
    # Iberia
    _a("MAD", "Madrid", "Madrid", "Spain", 40.49, -3.57, "Europe/Madrid"),
    _a("BCN", "Barcelona", "Barcelonë", "Spain", 41.30, 2.08, "Europe/Madrid"),
    _a("AGP", "Málaga", "Malaga", "Spain", 36.67, -4.50, "Europe/Madrid"),
    _a("PMI", "Palma de Mallorca", "Palma de Majorka", "Spain", 39.55, 2.74, "Europe/Madrid"),
    _a("VLC", "Valencia", "Valencia", "Spain", 39.49, -0.48, "Europe/Madrid"),
    _a("SVQ", "Seville", "Sevilje", "Spain", 37.42, -5.90, "Europe/Madrid"),
    _a("ALC", "Alicante", "Alikante", "Spain", 38.28, -0.56, "Europe/Madrid"),
    _a("IBZ", "Ibiza", "Ibiza", "Spain", 38.87, 1.37, "Europe/Madrid"),
    _a("BIO", "Bilbao", "Bilbao", "Spain", 43.30, -2.91, "Europe/Madrid"),
    _a("LIS", "Lisbon", "Lisbonë", "Portugal", 38.77, -9.13, "Europe/Lisbon"),
    _a("OPO", "Porto", "Porto", "Portugal", 41.24, -8.68, "Europe/Lisbon"),
    _a("FAO", "Faro", "Faro", "Portugal", 37.01, -7.97, "Europe/Lisbon"),
    # Nordics, Baltics
    _a("CPH", "Copenhagen", "Kopenhagë", "Denmark", 55.62, 12.65, "Europe/Copenhagen"),
    _a("ARN", "Stockholm", "Stokholm", "Sweden", 59.65, 17.92, "Europe/Stockholm"),
    _a("GOT", "Gothenburg", "Goteborg", "Sweden", 57.66, 12.29, "Europe/Stockholm"),
    _a("OSL", "Oslo", "Oslo", "Norway", 60.19, 11.10, "Europe/Oslo"),
    _a("BGO", "Bergen", "Bergen", "Norway", 60.29, 5.22, "Europe/Oslo"),
    _a("HEL", "Helsinki", "Helsinki", "Finland", 60.32, 24.96, "Europe/Helsinki"),
    _a("KEF", "Reykjavik", "Rejkjavik", "Iceland", 63.98, -22.61, "Atlantic/Reykjavik"),
    _a("RIX", "Riga", "Riga", "Latvia", 56.92, 23.97, "Europe/Riga"),
    _a("TLL", "Tallinn", "Talin", "Estonia", 59.41, 24.83, "Europe/Tallinn"),
    _a("VNO", "Vilnius", "Vilnius", "Lithuania", 54.63, 25.29, "Europe/Vilnius"),
    # Central & Eastern Europe
    _a("PRG", "Prague", "Pragë", "Czechia", 50.10, 14.26, "Europe/Prague"),
    _a("BUD", "Budapest", "Budapest", "Hungary", 47.44, 19.26, "Europe/Budapest"),
    _a("WAW", "Warsaw", "Varshavë", "Poland", 52.17, 20.97, "Europe/Warsaw"),
    _a("KRK", "Kraków", "Krakov", "Poland", 50.08, 19.78, "Europe/Warsaw"),
    _a("GDN", "Gdańsk", "Gdansk", "Poland", 54.38, 18.47, "Europe/Warsaw"),
    _a("WRO", "Wrocław", "Vroclav", "Poland", 51.10, 16.89, "Europe/Warsaw"),
    _a("BTS", "Bratislava", "Bratisllavë", "Slovakia", 48.17, 17.21, "Europe/Bratislava"),
    _a("OTP", "Bucharest", "Bukuresht", "Romania", 44.57, 26.10, "Europe/Bucharest"),
    _a("CLJ", "Cluj-Napoca", "Kluzh", "Romania", 46.79, 23.69, "Europe/Bucharest"),
    _a("SOF", "Sofia", "Sofje", "Bulgaria", 42.70, 23.41, "Europe/Sofia"),
    _a("VAR", "Varna", "Varna", "Bulgaria", 43.23, 27.83, "Europe/Sofia"),
    _a("BOJ", "Burgas", "Burgas", "Bulgaria", 42.57, 27.52, "Europe/Sofia"),
    _a("KIV", "Chișinău", "Kishinau", "Moldova", 46.93, 28.93, "Europe/Chisinau"),
])
# fmt: on


# Extra names people use for a covered city (any language). City names from the table
# above (English and Albanian) are added automatically.
_EXTRA_ALIASES: dict[str, str] = {
    "tirane": "TIA", "rinas": "TIA", "nene tereza": "TIA",
    "prishtina": "PRN", "pristine": "PRN", "priština": "PRN",
    "skopje": "SKP", "shkupi": "SKP",
    "beograd": "BEG", "beogradi": "BEG",
    "athina": "ATH", "athens": "ATH", "athine": "ATH",
    "thessaloniki": "SKG", "selaniku": "SKG", "saloniki": "SKG",
    "kerkyra": "CFU", "korfuzi": "CFU", "corfu": "CFU", "korfu": "CFU",
    "kreta": "HER", "crete": "HER",
    "istanbul": "IST", "stambolli": "IST", "constantinople": "IST",
    "roma": "FCO", "rome": "FCO", "romë": "FCO",
    "milano": "MXP", "milan": "MXP",
    "venezia": "VCE", "venecie": "VCE",
    "firenze": "FLR", "florence": "FLR",
    "napoli": "NAP", "naples": "NAP",
    "torino": "TRN", "genova": "GOA", "sicilia": "CTA", "sicily": "CTA",
    "sardegna": "CAG", "sardinia": "CAG",
    "valletta": "MLA",
    "munchen": "MUC", "münchen": "MUC", "munich": "MUC",
    "koln": "CGN", "köln": "CGN", "cologne": "CGN",
    "nurnberg": "NUE", "nürnberg": "NUE",
    "hannover": "HAJ",
    "wien": "VIE", "vienna": "VIE", "vjena": "VIE",
    "zurich": "ZRH", "zürich": "ZRH", "zyrih": "ZRH", "cyrihu": "ZRH",
    "geneve": "GVA", "genève": "GVA", "geneva": "GVA", "zhenevë": "GVA",
    "paris": "CDG", "parisi": "CDG",
    "marseille": "MRS",
    "bruxelles": "BRU", "brussel": "BRU", "brukseli": "BRU",
    "london": "LHR", "londra": "LHR", "londer": "LHR", "londra uk": "LHR",
    "barcelona": "BCN", "barcelone": "BCN",
    "lisboa": "LIS", "lisbon": "LIS",
    "kobenhavn": "CPH", "københavn": "CPH",
    "praha": "PRG", "prague": "PRG",
    "warszawa": "WAW", "warsaw": "WAW", "krakow": "KRK",
    "bucuresti": "OTP", "bucurești": "OTP",
    "reykjavík": "KEF",
    # Country names are handled separately (COUNTRY_ALIASES): "Greqi" asks which city.
}


@dataclass(frozen=True)
class NearestAirport:
    airport: str
    distance_km: int


def _town(lat: float, lon: float, airport: str) -> tuple[float, float, str]:
    return lat, lon, airport


# Towns people fly from/to that have no airport of their own → the airport they use.
# Coordinates give an honest "about N km" in the reply.
# fmt: off
_TOWNS: dict[str, tuple[float, float, str]] = {
    # Albania
    "durres": _town(41.32, 19.45, "TIA"), "durrës": _town(41.32, 19.45, "TIA"),
    "lushnje": _town(40.94, 19.70, "TIA"), "lushnjë": _town(40.94, 19.70, "TIA"), "lushnja": _town(40.94, 19.70, "TIA"),
    "ballsh": _town(40.60, 19.73, "TIA"), "ballshi": _town(40.60, 19.73, "TIA"),
    "fier": _town(40.72, 19.56, "TIA"), "fieri": _town(40.72, 19.56, "TIA"),
    "vlore": _town(40.47, 19.49, "TIA"), "vlorë": _town(40.47, 19.49, "TIA"), "vlora": _town(40.47, 19.49, "TIA"),
    "elbasan": _town(41.11, 20.08, "TIA"), "elbasani": _town(41.11, 20.08, "TIA"),
    "berat": _town(40.70, 19.95, "TIA"), "berati": _town(40.70, 19.95, "TIA"),
    "shkoder": _town(42.07, 19.51, "TIA"), "shkodër": _town(42.07, 19.51, "TIA"), "shkodra": _town(42.07, 19.51, "TIA"),
    "korce": _town(40.62, 20.78, "TIA"), "korçë": _town(40.62, 20.78, "TIA"), "korca": _town(40.62, 20.78, "TIA"),
    "pogradec": _town(40.90, 20.65, "TIA"),
    "kavaje": _town(41.19, 19.56, "TIA"), "kavajë": _town(41.19, 19.56, "TIA"),
    "kruje": _town(41.51, 19.79, "TIA"), "krujë": _town(41.51, 19.79, "TIA"),
    "lezhe": _town(41.78, 19.64, "TIA"), "lezhë": _town(41.78, 19.64, "TIA"),
    "gjirokaster": _town(40.08, 20.14, "TIA"), "gjirokastër": _town(40.08, 20.14, "TIA"), "gjirokastra": _town(40.08, 20.14, "TIA"),
    "sarande": _town(39.88, 20.01, "TIA"), "sarandë": _town(39.88, 20.01, "TIA"), "saranda": _town(39.88, 20.01, "TIA"),
    "tepelene": _town(40.30, 20.02, "TIA"), "tepelenë": _town(40.30, 20.02, "TIA"),
    "permet": _town(40.24, 20.35, "TIA"), "përmet": _town(40.24, 20.35, "TIA"),
    "kukes": _town(42.08, 20.42, "TIA"), "kukës": _town(42.08, 20.42, "TIA"),
    "peshkopi": _town(41.69, 20.43, "TIA"),
    "patos": _town(40.68, 19.62, "TIA"), "cerrik": _town(41.03, 20.01, "TIA"),
    "kucove": _town(40.80, 19.91, "TIA"), "kuçovë": _town(40.80, 19.91, "TIA"),
    "himare": _town(40.10, 19.75, "TIA"), "himarë": _town(40.10, 19.75, "TIA"),
    # Kosovo
    "prizren": _town(42.21, 20.74, "PRN"), "prizreni": _town(42.21, 20.74, "PRN"),
    "peje": _town(42.66, 20.29, "PRN"), "pejë": _town(42.66, 20.29, "PRN"), "peja": _town(42.66, 20.29, "PRN"),
    "gjakove": _town(42.38, 20.43, "PRN"), "gjakovë": _town(42.38, 20.43, "PRN"), "gjakova": _town(42.38, 20.43, "PRN"),
    "ferizaj": _town(42.37, 21.16, "PRN"), "gjilan": _town(42.46, 21.47, "PRN"), "mitrovice": _town(42.89, 20.87, "PRN"),
    # North Macedonia, Montenegro
    "tetove": _town(42.01, 20.97, "SKP"), "tetovë": _town(42.01, 20.97, "SKP"), "tetovo": _town(42.01, 20.97, "SKP"),
    "gostivar": _town(41.80, 20.91, "SKP"), "kumanove": _town(42.13, 21.71, "SKP"), "kumanovo": _town(42.13, 21.71, "SKP"),
    "struga": _town(41.18, 20.68, "OHD"), "strugë": _town(41.18, 20.68, "OHD"), "bitola": _town(41.03, 21.33, "OHD"),
    "ulqin": _town(41.93, 19.21, "TGD"), "ulcinj": _town(41.93, 19.21, "TGD"),
    "budva": _town(42.29, 18.84, "TIV"), "kotor": _town(42.42, 18.77, "TIV"),
    # Well-known European towns elsewhere
    "bad homburg": _town(50.23, 8.62, "FRA"), "wiesbaden": _town(50.08, 8.24, "FRA"), "mainz": _town(50.00, 8.27, "FRA"),
    "darmstadt": _town(49.87, 8.65, "FRA"), "heidelberg": _town(49.40, 8.67, "FRA"),
    "bonn": _town(50.74, 7.10, "CGN"), "aachen": _town(50.78, 6.08, "CGN"), "potsdam": _town(52.39, 13.06, "BER"),
    "oxford": _town(51.75, -1.26, "LHR"), "cambridge": _town(52.21, 0.12, "STN"), "brighton": _town(50.82, -0.14, "LGW"),
    "versailles": _town(48.80, 2.13, "ORY"), "cannes": _town(43.55, 7.02, "NCE"), "monaco": _town(43.74, 7.42, "NCE"),
    "siena": _town(43.32, 11.33, "FLR"), "lecce": _town(40.35, 18.17, "BDS"),
    "salerno": _town(40.68, 14.77, "NAP"), "sorrento": _town(40.63, 14.38, "NAP"), "amalfi": _town(40.63, 14.60, "NAP"),
    "padova": _town(45.41, 11.88, "VCE"), "padua": _town(45.41, 11.88, "VCE"),
    "toledo": _town(39.86, -4.02, "MAD"), "girona": _town(41.98, 2.82, "BCN"), "sintra": _town(38.80, -9.38, "LIS"),
    "lausanne": _town(46.52, 6.63, "GVA"), "lucerne": _town(47.05, 8.31, "ZRH"),
    "luzern": _town(47.05, 8.31, "ZRH"), "bern": _town(46.95, 7.45, "ZRH"),
    "utrecht": _town(52.09, 5.12, "AMS"), "the hague": _town(52.07, 4.30, "AMS"), "antwerp": _town(51.22, 4.40, "BRU"),
    "bruges": _town(51.21, 3.22, "BRU"), "ghent": _town(51.05, 3.72, "BRU"),
    "patras": _town(38.25, 21.73, "ATH"), "ioannina": _town(39.66, 20.85, "CFU"), "janina": _town(39.66, 20.85, "CFU"),
    "kalamata": _town(37.04, 22.11, "ATH"), "volos": _town(39.36, 22.94, "SKG"), "larisa": _town(39.64, 22.42, "SKG"),
    "mostar": _town(43.34, 17.81, "SJJ"), "novi sad": _town(45.27, 19.83, "BEG"),
}
# fmt: on


# Places people often ask about that Pilot doesn't cover yet (outside Europe).
OUTSIDE_EUROPE_PLACES: dict[str, str] = {
    name: name.title()
    for name in (
        "toronto", "montreal", "vancouver", "canada", "kanada",
        "new york", "nyc", "nju jork", "boston", "chicago", "miami", "los angeles", "san francisco",
        "washington", "america", "amerike", "amerikë", "usa", "shba",
        "dubai", "abu dhabi", "doha", "qatar", "katar",
        "cairo", "kajro", "egypt", "egjipt", "marrakech", "casablanca", "tunis", "tunisia",
        "tel aviv", "israel", "izrael",
        "tokyo", "tokio", "japan", "japoni", "beijing", "pekin", "shanghai", "china", "kina",
        "bangkok", "thailand", "tajlande", "tajlandë", "bali", "singapore", "singapor",
        "delhi", "mumbai", "india", "indi",
        "sydney", "melbourne", "australia", "australi",
        "mexico", "meksike", "meksikë", "rio de janeiro", "buenos aires", "brazil", "brazili",
        "moscow", "moskë", "moske", "russia", "rusi",
        "mars", "moon", "hëna", "hena",
    )
}
# "mars" in Albanian is March; only treat it as the planet when Claude says so.
OUTSIDE_EUROPE_PLACES.pop("mars")


def normalize_place(value: str) -> str:
    """Lower-case, strip accents and punctuation: 'Durrës!' -> 'durres'."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_like = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", ascii_like))


def _build_city_aliases() -> dict[str, str]:
    aliases: dict[str, str] = {}
    for airport in EUROPE_AIRPORTS.values():
        for name in (airport.city, airport.city_sq):
            aliases.setdefault(normalize_place(name), airport.code)
    for name, code in _EXTRA_ALIASES.items():
        aliases[normalize_place(name)] = code
    return aliases


CITY_ALIASES: dict[str, str] = _build_city_aliases()
TOWNS_WITHOUT_AIRPORT: dict[str, tuple[float, float, str]] = {normalize_place(k): v for k, v in _TOWNS.items()}
_OUTSIDE_NORMALIZED = {normalize_place(k): v for k, v in OUTSIDE_EUROPE_PLACES.items()}


def is_covered_airport(code: str | None) -> bool:
    return bool(code) and code.upper() in EUROPE_AIRPORTS


def airport(code: str | None) -> Airport | None:
    return EUROPE_AIRPORTS.get((code or "").upper())


def city_name(code: str | None, *, albanian: bool = False) -> str | None:
    found = airport(code)
    if found is None:
        return None
    return found.city_sq if albanian else found.city


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * 6371 * math.asin(math.sqrt(h)) / 5) * 5)


def nearest_airport_for_town(name: str) -> NearestAirport | None:
    """Known European town without an airport → the airport travellers use."""
    entry = TOWNS_WITHOUT_AIRPORT.get(normalize_place(name))
    if entry is None:
        return None
    lat, lon, code = entry
    target = EUROPE_AIRPORTS[code]
    return NearestAirport(airport=code, distance_km=_distance_km(lat, lon, target.lat, target.lon))


def find_towns_in_text(text: str) -> list[tuple[int, str]]:
    """(position, town name) for towns without an airport mentioned in ``text``."""
    normalized = f" {normalize_place(text)} "
    found: list[tuple[int, str]] = []
    for town in sorted(TOWNS_WITHOUT_AIRPORT, key=len, reverse=True):
        position = normalized.find(f" {town} ")
        if position >= 0 and not any(start <= position < start + len(t) + 1 for start, t in found):
            found.append((position, town))
    return sorted(found)


def find_outside_europe_place(text: str) -> str | None:
    """The first well-known non-European place named in ``text``, as a display name."""
    normalized = f" {normalize_place(text)} "
    best: tuple[int, str] | None = None
    for key, display in _OUTSIDE_NORMALIZED.items():
        position = normalized.find(f" {key} ")
        if position >= 0 and (best is None or position < best[0]):
            best = (position, display)
    return best[1] if best else None


def distinct_towns(names: list[str]) -> list[str]:
    """Drop repeats of the same town in another form ("ballsh"/"ballshi"), keeping order."""
    seen: set[tuple[float, float]] = set()
    result: list[str] = []
    for name in names:
        entry = TOWNS_WITHOUT_AIRPORT.get(normalize_place(name))
        if entry is None or entry[:2] in seen:
            continue
        seen.add(entry[:2])
        result.append(normalize_place(name))
    return result


# -- countries: "Greqi" means "which city in Greece?", unless the country has one airport --

# Albanian name used in replies, per country.
COUNTRY_SQ: dict[str, str] = {
    "Albania": "Shqipëri", "Kosovo": "Kosovë", "North Macedonia": "Maqedoni të Veriut",
    "Montenegro": "Mal të Zi", "Serbia": "Serbi", "Bosnia and Herzegovina": "Bosnjë", "Croatia": "Kroaci",
    "Slovenia": "Slloveni", "Greece": "Greqi", "Cyprus": "Qipro", "Turkey": "Turqi", "Italy": "Itali",
    "Malta": "Maltë", "Germany": "Gjermani", "Austria": "Austri", "Switzerland": "Zvicër", "France": "Francë",
    "Belgium": "Belgjikë", "Netherlands": "Holandë", "Luxembourg": "Luksemburg", "United Kingdom": "Mbretërinë e Bashkuar",
    "Ireland": "Irlandë", "Spain": "Spanjë", "Portugal": "Portugali", "Denmark": "Danimarkë", "Sweden": "Suedi",
    "Norway": "Norvegji", "Finland": "Finlandë", "Iceland": "Islandë", "Latvia": "Letoni", "Estonia": "Estoni",
    "Lithuania": "Lituani", "Czechia": "Çeki", "Hungary": "Hungari", "Poland": "Poloni", "Slovakia": "Sllovaki",
    "Romania": "Rumani", "Bulgaria": "Bullgari", "Moldova": "Moldavi",
}

_COUNTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "Albania": ("albania", "shqiperi", "shqiperia"),
    "Kosovo": ("kosovo", "kosove", "kosova"),
    "North Macedonia": ("north macedonia", "macedonia", "maqedoni", "maqedonia", "maqedonia e veriut", "maqedoni e veriut"),
    "Montenegro": ("montenegro", "mal i zi", "malin e zi", "mali i zi"),
    "Serbia": ("serbia", "serbi"),
    "Bosnia and Herzegovina": ("bosnia", "bosnje", "bosnja"),
    "Croatia": ("croatia", "kroaci", "kroacia", "hrvatska"),
    "Slovenia": ("slovenia", "slloveni", "sllovenia"),
    "Greece": ("greece", "greqi", "greqia", "hellas"),
    "Cyprus": ("cyprus", "qipro", "qiproja"),
    "Turkey": ("turkey", "turkiye", "turqi", "turqia"),
    "Italy": ("italy", "itali", "italia"),
    "Malta": ("malta", "malte"),
    "Germany": ("germany", "gjermani", "gjermania", "deutschland"),
    "Austria": ("austria", "austri", "osterreich"),
    "Switzerland": ("switzerland", "zvicer", "zvicra", "schweiz"),
    "France": ("france", "france", "franca", "francë", "francia"),
    "Belgium": ("belgium", "belgique", "belgi", "belgjike", "belgjika"),
    "Netherlands": ("netherlands", "holland", "holande", "holanda", "hollande", "hollanda"),
    "Luxembourg": ("luxembourg", "luksemburg"),
    "United Kingdom": ("united kingdom", "uk", "england", "britain", "great britain", "angli", "anglia", "britani", "britania", "mbreteria e bashkuar"),
    "Ireland": ("ireland", "irlande", "irlanda"),
    "Spain": ("spain", "spanje", "spanja", "espana"),
    "Portugal": ("portugal", "portugali", "portugalia"),
    "Denmark": ("denmark", "danimarke", "danimarka"),
    "Sweden": ("sweden", "suedi", "suedia"),
    "Norway": ("norway", "norvegji", "norvegjia"),
    "Finland": ("finland", "finlande", "finlanda"),
    "Iceland": ("iceland", "islande", "islanda"),
    "Latvia": ("latvia", "letoni", "letonia"),
    "Estonia": ("estonia", "estoni"),
    "Lithuania": ("lithuania", "lituani", "lituania"),
    "Czechia": ("czechia", "czech republic", "ceki", "cekia"),
    "Hungary": ("hungary", "hungari", "hungaria"),
    "Poland": ("poland", "poloni", "polonia"),
    "Slovakia": ("slovakia", "sllovaki", "sllovakia"),
    "Romania": ("romania", "rumani", "rumania"),
    "Bulgaria": ("bulgaria", "bullgari", "bullgaria"),
    "Moldova": ("moldova", "moldavi", "moldavia"),
}
COUNTRY_ALIASES: dict[str, str] = {
    normalize_place(alias): country for country, aliases in _COUNTRY_ALIASES.items() for alias in aliases
}

# The cities people usually mean first, per country (others still work by name).
_MAIN_CITIES: dict[str, tuple[str, ...]] = {
    "Italy": ("FCO", "MXP", "VCE"), "Germany": ("FRA", "MUC", "BER"), "United Kingdom": ("LHR", "MAN", "EDI"),
    "Spain": ("MAD", "BCN", "AGP"), "France": ("CDG", "NCE", "LYS"), "Greece": ("ATH", "SKG", "CFU"),
    "Switzerland": ("ZRH", "GVA", "BSL"), "Austria": ("VIE", "SZG", "INN"), "Croatia": ("ZAG", "SPU", "DBV"),
    "Netherlands": ("AMS", "EIN", "RTM"), "Portugal": ("LIS", "OPO", "FAO"), "Poland": ("WAW", "KRK", "GDN"),
    "Turkey": ("IST",), "Belgium": ("BRU",), "Cyprus": ("LCA", "PFO"),
}


def country_for(name: str | None) -> str | None:
    """'Greqi' / 'Greece' → 'Greece' (None when it isn't a European country)."""
    return COUNTRY_ALIASES.get(normalize_place(name or "")) if name else None


def main_cities(country: str) -> list[str]:
    """Airport codes of the distinct cities people usually mean in ``country``."""
    curated = _MAIN_CITIES.get(country)
    if curated:
        return list(curated)
    codes: list[str] = []
    seen_cities: list[str] = []
    for code, found in EUROPE_AIRPORTS.items():
        if found.country != country:
            continue
        if any(found.city.startswith(city) for city in seen_cities):  # "Rome Ciampino" after "Rome"
            continue
        seen_cities.append(found.city)
        codes.append(code)
    return codes[:3]
