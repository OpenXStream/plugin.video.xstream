# -*- coding: utf-8 -*-
# Python 3
"""Vavoo-Backend-Schicht: Adresse, Abfragen und Kennung der Live-Schnittstelle (Senderliste und Stream-Adresse per
GET) und der Kopfsatz zum Abspielen; vavoo.py liest die Exporte unten. Ein Wechsel des Wegs fasst nur diese Datei an.
"""


# Der eine Weg im Code; sein Name steckt auch im Cache-Schluessel der Senderliste (vavoo.py).
ACTIVE = "geil"

PROFILES = {
    "geil": {
        # Live-Schnittstelle der Betreiber; die Senderadressen im Katalog lauten auf <base>/live/play/<id>.
        "base": "https://geil.to",
        "catalog_path": "/live/catalog/live/channels.json",
        "resolve_path": "/live/resolve",
        # Feste Teile der Abfragen; Gruppe und Cursor setzt vavoo.py dazu.
        "catalog_query": (("region", "AT"), ("language", "de"), ("sort", "trending")),
        "resolve_query": (("region", "AT"), ("language", "de")),
        # Kennung der Android-App (WebView) fuer Senderliste und Aufloesen.
        "api_headers": (
            ("User-Agent", "Mozilla/5.0 (Linux; Android 14; SM-G998B Build/UP1A.231005.007; wv) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/156.0.8078.47 "
                           "Mobile Safari/537.36"),
            ("Accept", "application/json"),
            ("Accept-Encoding", "gzip, deflate"),
            ("Accept-Language", "de-AT,de;q=0.9,en-US;q=0.8,en;q=0.7"),
            ("X-Requested-With", "net.vypn.app"),
            ("Connection", "keep-alive"),
        ),
        # UA des Players: Vorabruf der Stream-Adresse und Kodis Abruf (Pipe bzw. ISA-Properties).
        "play_ua": "TiviMate/5.0.0 (Linux; Google TV)",
        # Pipe-Option fuer Kodi: der Live-Strom ist nicht spulbar (keine Range-Abrufe).
        "play_options": (("seekable", "0"),),
    },
}

_P = PROFILES[ACTIVE]

# Exporte, die vavoo.py liest (damit im Abrufcode nichts hartkodiert steht).
BASE = _P["base"]
CATALOG_URL = BASE + _P["catalog_path"]
RESOLVE_URL = BASE + _P["resolve_path"]
CATALOG_QUERY = _P["catalog_query"]
RESOLVE_QUERY = _P["resolve_query"]
API_HEADERS = _P["api_headers"]
PLAY_UA = _P["play_ua"]
PLAY_OPTIONS = _P["play_options"]
