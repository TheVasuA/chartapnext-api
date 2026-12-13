"""
US Stocks & ETFs (Binance Futures TradFi Perpetuals) for Touch Profile scanner.
Mirrors the US stock categories in chartapnext/src/app/stocks/symbols.js.
"""

STOCK_SYMBOLS: list[str] = [
    # Big Tech (FAANG+)
    "AAPLUSDT", "MSFTUSDT", "GOOGLUSDT", "METAUSDT", "AMZNUSDT",
    "NFLXUSDT", "TSLAUSDT", "ADBEUSDT", "CRMUSDT", "IBMUSDT",
    # AI & Data Center
    "NVDAUSDT", "AMDUSDT", "ARMUSDT", "SMCIUSDT", "TSMUSDT",
    "MUUSDT", "MRVLUSDT", "CRWDUSDT", "SNOWUSDT", "PLTRUSDT",
    "NOWUSDT", "CSCOUSDT", "COHRUSDT",
    # Semiconductors
    "INTCUSDT", "QCOMUSDT", "AMATUSDT", "LRCXUSDT", "KLACUSDT",
    "TXNUSDT", "AVGOUSDT", "ASMLUSDT",
    # Cybersecurity & Cloud
    "PANWUSDT", "ZMUSDT", "ORCLUSDT", "DELLUSDT", "HPEUSDT",
    # Fintech & Crypto-exposed
    "COINUSDT", "MSTRUSDT", "HOODUSDT", "SOFIUSDT", "PYPLUSDT",
    # Banks & Finance
    "JPMUSDT", "GSUSDT", "VUSDT", "BRKBUSDT", "BXUSDT",
    # Healthcare & Pharma
    "LLYUSDT", "NVOUSDT", "HIMSUSDT",
    # Consumer & Retail
    "DISUSDT", "WMTUSDT", "COSTUSDT", "KOUSDT", "HDUSDT", "DKNGUSDT",
    # EV, Space & Mobility
    "RIVNUSDT", "RKLBUSDT", "ASTSUSDT", "UBERUSDT", "BABAUSDT",
    # ETFs & Indices
    "SPYUSDT", "QQQUSDT", "IWMUSDT", "TQQQUSDT", "SQQQUSDT", "SMHUSDT",
]

# Commodities (Binance Futures TradFi Perpetuals, matching chartapnext/src/app/stocks/symbols.js)
COMMODITY_SYMBOLS: list[str] = [
    "XAUUSDT", "XAGUSDT", "XPTUSDT", "XPDUSDT",
    "COPPERUSDT", "CLUSDT", "BZUSDT", "NATGASUSDT",
]
