"""Shortlist-only sector fallbacks reviewed on 2026-12-19.

Use only matching classifications from https://investorsinegypt.com/stock
and https://egxdesk.com/companies/ mapped to the local sector names.
Leave conflicts unknown. Never supply these to historical feature generation.
"""

_GROUPS = {
    "Real Estate": "ARAB MASR",
    "Financials": "AFDI AMIA ASPI ATLC BINV BTFH CCAP CICH CNFN EASB EBSC EOSB GRCA KWIN MOIN ODIN OFH PRMH TWSA TYCN",
    "Food & Beverage": "ADPC AJWA COSG EDFM INFI OLFI POUL",
    "Healthcare & Pharma": "ADCI AMES AXPH CPCI MCRO MIPH MPCI NINH NIPH OCPH PHAR RMDA SPMD",
    "Basic Resources": "ATQA EFIC EGAL EGCH KZPC MICH",
    "Banks": "CANA QNBE SAUD UBEE",
    "Building Materials": "ARCC LCSW MBSC MCQE SCEM SVCE",
    "Tourism": "ELWA MHOT MMAT PHTV SDTI",
    "Trade & Distribution": "BIGP GMCI GOUR MFSC MTIE SMFR",
    "Industrials": "ELEC GBCO GDWA",
    "Textiles": "DSCW ORWE",
    "Technology": "DGTZ OIH",
    "Utilities": "EGAS",
    "Transport": "ALCN CSAG ETRS",
    "Construction": "CRST FNAR GGCC HBCO NCCW WKOL",
}
SECTORS = {symbol: group for group, symbols in _GROUPS.items() for symbol in symbols.split()}


def shortlist_sector(item):
    configured = getattr(item.opportunity_score.stock, "sector", "")
    if configured and configured != "General":
        return configured
    return SECTORS.get(item.symbol, "General")
