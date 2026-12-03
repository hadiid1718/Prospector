"""Country detection used to apply the blocked-countries policy.

Signals: the lead's location text and the country-code TLD of their email domain.
Detection is best-effort; anything undetected is flagged "unknown" for the reviewer.
"""
import re

_RAW = """Afghanistan:AF;Albania:AL;Algeria:DZ;Andorra:AD;Angola:AO;Antigua and Barbuda:AG;Argentina:AR;Armenia:AM;
Australia:AU;Austria:AT;Azerbaijan:AZ;Bahamas:BS;Bahrain:BH;Bangladesh:BD;Barbados:BB;Belarus:BY;Belgium:BE;Belize:BZ;
Benin:BJ;Bhutan:BT;Bolivia:BO;Bosnia and Herzegovina:BA;Botswana:BW;Brazil:BR;Brunei:BN;Bulgaria:BG;Burkina Faso:BF;
Burundi:BI;Cambodia:KH;Cameroon:CM;Canada:CA;Cape Verde:CV;Central African Republic:CF;Chad:TD;Chile:CL;China:CN;
Colombia:CO;Comoros:KM;Congo:CG;Costa Rica:CR;Croatia:HR;Cuba:CU;Cyprus:CY;Czech Republic:CZ;Denmark:DK;Djibouti:DJ;
Dominica:DM;Dominican Republic:DO;DR Congo:CD;Ecuador:EC;Egypt:EG;El Salvador:SV;Equatorial Guinea:GQ;Eritrea:ER;
Estonia:EE;Eswatini:SZ;Ethiopia:ET;Fiji:FJ;Finland:FI;France:FR;Gabon:GA;Gambia:GM;Georgia:GE;Germany:DE;Ghana:GH;
Greece:GR;Grenada:GD;Guatemala:GT;Guinea:GN;Guinea-Bissau:GW;Guyana:GY;Haiti:HT;Honduras:HN;Hong Kong:HK;Hungary:HU;
Iceland:IS;India:IN;Indonesia:ID;Iran:IR;Iraq:IQ;Ireland:IE;Israel:IL;Italy:IT;Ivory Coast:CI;Jamaica:JM;Japan:JP;
Jordan:JO;Kazakhstan:KZ;Kenya:KE;Kiribati:KI;Kosovo:XK;Kuwait:KW;Kyrgyzstan:KG;Laos:LA;Latvia:LV;Lebanon:LB;Lesotho:LS;
Liberia:LR;Libya:LY;Liechtenstein:LI;Lithuania:LT;Luxembourg:LU;Macau:MO;Madagascar:MG;Malawi:MW;Malaysia:MY;
Maldives:MV;Mali:ML;Malta:MT;Marshall Islands:MH;Mauritania:MR;Mauritius:MU;Mexico:MX;Micronesia:FM;Moldova:MD;
Monaco:MC;Mongolia:MN;Montenegro:ME;Morocco:MA;Mozambique:MZ;Myanmar:MM;Namibia:NA;Nauru:NR;Nepal:NP;Netherlands:NL;
New Zealand:NZ;Nicaragua:NI;Niger:NE;Nigeria:NG;North Korea:KP;North Macedonia:MK;Norway:NO;Oman:OM;Pakistan:PK;
Palau:PW;Palestine:PS;Panama:PA;Papua New Guinea:PG;Paraguay:PY;Peru:PE;Philippines:PH;Poland:PL;Portugal:PT;
Puerto Rico:PR;Qatar:QA;Romania:RO;Russia:RU;Rwanda:RW;Saint Kitts and Nevis:KN;Saint Lucia:LC;
Saint Vincent and the Grenadines:VC;Samoa:WS;San Marino:SM;Sao Tome and Principe:ST;Saudi Arabia:SA;Senegal:SN;
Serbia:RS;Seychelles:SC;Sierra Leone:SL;Singapore:SG;Slovakia:SK;Slovenia:SI;Solomon Islands:SB;Somalia:SO;
South Africa:ZA;South Korea:KR;South Sudan:SS;Spain:ES;Sri Lanka:LK;Sudan:SD;Suriname:SR;Sweden:SE;Switzerland:CH;
Syria:SY;Taiwan:TW;Tajikistan:TJ;Tanzania:TZ;Thailand:TH;Timor-Leste:TL;Togo:TG;Tonga:TO;Trinidad and Tobago:TT;
Tunisia:TN;Turkey:TR;Turkmenistan:TM;Tuvalu:TV;Uganda:UG;Ukraine:UA;United Arab Emirates:AE;United Kingdom:GB;
United States:US;Uruguay:UY;Uzbekistan:UZ;Vanuatu:VU;Vatican City:VA;Venezuela:VE;Vietnam:VN;Yemen:YE;Zambia:ZM;
Zimbabwe:ZW"""

COUNTRIES: list[tuple[str, str]] = []  # (name, ISO2), alphabetical
for part in re.split(r";\s*", _RAW.replace("\n", "")):
    if ":" in part:
        n, i = part.rsplit(":", 1)
        COUNTRIES.append((n.strip(), i.strip()))
ISO_SET = {i for _, i in COUNTRIES}
ISO_NAME = {i: n for n, i in COUNTRIES}

_NAME_TO_ISO = {n.lower(): i for n, i in COUNTRIES}
_NAME_TO_ISO.update({
    "uae": "AE", "u.a.e.": "AE", "emirates": "AE", "uk": "GB", "u.k.": "GB", "great britain": "GB",
    "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB",
    "usa": "US", "u.s.": "US", "u.s.a.": "US", "america": "US", "united states of america": "US",
    "türkiye": "TR", "turkiye": "TR", "czechia": "CZ", "korea": "KR", "republic of korea": "KR",
    "russian federation": "RU", "viet nam": "VN", "ksa": "SA", "kingdom of saudi arabia": "SA",
    "côte d'ivoire": "CI", "cote d'ivoire": "CI", "democratic republic of the congo": "CD",
    "congo-kinshasa": "CD", "swaziland": "SZ", "macedonia": "MK", "burma": "MM", "cabo verde": "CV",
    "east timor": "TL", "the netherlands": "NL", "holland": "NL", "deutschland": "DE",
    "españa": "ES", "brasil": "BR", "méxico": "MX", "italia": "IT", "österreich": "AT",
    "schweiz": "CH", "suisse": "CH", "belgique": "BE", "panamá": "PA", "perú": "PE",
})

# ccTLDs that are mostly used as generic domains, so they say nothing about location.
_GENERIC_TLDS = {"io", "co", "ai", "me", "tv", "cc", "ly", "fm", "ws", "to", "sh", "ac", "gg",
                 "im", "tk", "ml", "ga", "cf", "gq", "vc", "gl", "ms", "nu", "so", "la", "ai"}


def from_location(location: str) -> str | None:
    text = (location or "").strip().lower()
    if not text:
        return None
    tokens = [t.strip(" .") for t in re.split(r"[,·|/\-–()]+", text) if t.strip(" .")]
    for tok in reversed(tokens):
        if tok in _NAME_TO_ISO:
            return _NAME_TO_ISO[tok]
    for name, iso in sorted(_NAME_TO_ISO.items(), key=lambda kv: -len(kv[0])):
        if len(name) > 4 and re.search(rf"\b{re.escape(name)}\b", text):
            return iso
    return None


def from_email_tld(email: str) -> str | None:
    domain = (email or "").rsplit("@", 1)[-1].lower().strip()
    tld = domain.rsplit(".", 1)[-1] if "." in domain else ""
    if len(tld) != 2 or tld in _GENERIC_TLDS:
        return None
    iso = "GB" if tld == "uk" else tld.upper()
    return iso if iso in ISO_SET else None


def flag_for(location: str, email: str, blocked: list[str]) -> tuple[str, str]:
    """Return (flag, iso): flag is 'blocked', 'ok' or 'unknown'."""
    loc, tld = from_location(location), from_email_tld(email)
    isos = {x for x in (loc, tld) if x}
    hit = sorted(isos & set(blocked))
    if hit:
        return "blocked", hit[0]
    if isos:
        return "ok", loc or tld or ""
    return "unknown", ""