# -*- coding: utf-8 -*-
# Python 3
"""Browser-Profil fuer den requestHandler: UA PLUS der Kopfsatz, den genau dieser Browser schickt (Cloudflare prueft,
ob der Rest zum UA passt). NUR Firefox auf Windows: bei Chromium-UAs prueft Cloudflare das TLS, das Python nicht
besteht. Bewusst anders als Firefox: kein br/zstd (kein Decoder), Reihenfolge, Connection und TLS setzt urllib.
"""

from urllib.parse import urlparse

# Versionsstand: Firefox liefert alle zwei Wochen dienstags (Mozillas Release-Kalender whattrainisitnow.com). Beim
# UA-Durchgang die Hauptversion ziehen und jede Kopfzeile gegen einen frischen Mitschnitt und den Quelltext des
# Release-Tags halten (Fundstellen an den Zeilen), nicht nur die Zahl hochzaehlen.
FIREFOX_MAJOR = 162  # Firefox-Hauptversion des aktuellen Releases (whattrainisitnow.com)

MODE_PAGE = 'page'  # Seitenaufruf im Browser (Adresszeile, Link, Formular)
MODE_API = 'api'    # fetch()/XHR der Seite auf ihre eigene Schnittstelle

ACCEPT_PAGE = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'  # Seitenaufruf: Firefox-Mitschnitt; Quelltext DocumentAcceptHeader()
ACCEPT_API = 'application/json, text/plain, */*'  # axios-Satz, den Wert setzt das Skript der Seite; ein nacktes fetch() schickt */* (Mitschnitt; Quelltext ACCEPT_HEADER_ALL)
ACCEPT_ENCODING = 'gzip, deflate'  # an https schickt Firefox 'gzip, deflate, br, zstd', an http genau diesen Wert (Mitschnitt; all.js); siehe oben
ACCEPT_LANGUAGE = 'de,en-US;q=0.9,en;q=0.8'  # deutsche Voreinstellung (Mitschnitt Firefox de); Gewichte je Version (rust_prepare_accept_languages)


def _uaFirefox(sPlatform):
    # Form und fester Gecko-Trail 20100101: Firefox-Mitschnitt; Quelltext nsHttpHandler.cpp BuildUserAgent,
    # LEGACY_UA_GECKO_TRAIL (nsRFPService.h), rv: und Firefox/ = MOZILLA_UAVERSION "<Hauptversion>.0"
    return 'Mozilla/5.0 (%s; rv:%d.0) Gecko/20100101 Firefox/%d.0' % (sPlatform, FIREFOX_MAJOR, FIREFOX_MAJOR)


# Plattform-Token: Firefox-Quelltext nsHttpHandler.cpp OSCPU_WIN64 — die Windows-Version ist dort fest 10.0, auch
# Windows 11 meldet sich so; ein "Windows;" davor gibt es nicht (UA_SPARE_PLATFORM)
PROFILE = {'key': 'firefox-windows', 'ua': _uaFirefox('Windows NT 10.0; Win64; x64')}


def userAgent():
    # Einstieg aller Aufrufer (cRequestHandler.userAgent): der UA des Profils.
    return PROFILE['ua']


def profileForUA(sUA):
    """Das Profil zu einem UA-String, None bei einem fremden UA (z.B. die Vavoo-App-UAs)."""
    return PROFILE if sUA == PROFILE['ua'] else None


def _fetchSite(sUrl, sReferer, bFromPage=False):
    """Sec-Fetch-Site wie Firefox es aus ausloesender Seite (hier der Referer) und Ziel bildet (SecFetch.cpp): none
    nur ohne ausloesende Seite (Adresszeile); fetch() und POST kommen von einer Seite, ohne Referer also same-origin.
    same-site wird nicht unterschieden (braeuchte die Public-Suffix-Liste), der IMDb-Abruf in trailer.py setzt es.
    """
    if not sReferer:
        return 'same-origin' if bFromPage else 'none'
    if (urlparse(sReferer).hostname or '').lower() == (urlparse(sUrl).hostname or '').lower():
        return 'same-origin'
    return 'cross-site'


def buildHeaders(sUA, sUrl, sReferer='', sMode=MODE_PAGE, bEncoding=True, bPost=False):
    """Der komplette Kopfsatz zu einem UA als geordnete Liste (Name, Wert), None bei fremdem UA. Sec-Fetch-Zeilen
    nur an sichere Ziele (SecFetch.cpp); bPost: als POST hinaus (Sec-Fetch-Site nie none, Origin dazu). sReferer:
    Adresse der ausloesenden Seite, hinaus geht _refererFor davon; die Hops einer Weiterleitung bildet redirectHop.
    """
    if not profileForUA(sUA):
        return None
    bSecure = _secure(sUrl)
    bApi = (sMode == MODE_API)

    # Reihenfolge und Werte aller Zeilen: Mitschnitt des offiziellen deutschen Firefox (Seitenaufruf, mit Referer,
    # fetch() auf die eigene Schnittstelle); Quelltext: UA bis Accept-Encoding AddStandardRequestHeaders, Connection
    # BeginConnect, Upgrade-Insecure-Requests und Sec-Fetch OnBeforeConnect, Priority SetupChannelForTransaction
    h = [('User-Agent', sUA), ('Accept', ACCEPT_API if bApi else ACCEPT_PAGE), ('Accept-Language', ACCEPT_LANGUAGE)]
    if bEncoding:
        h.append(('Accept-Encoding', ACCEPT_ENCODING))
    sRefOut = _refererFor(sReferer, sUrl) if sReferer else None
    aReferer = [('Referer', sRefOut)] if sRefOut else []
    # Origin bei jedem POST und bei fetch() an einen fremden Ursprung, Wert = Ursprung der ausloesenden Seite, ohne
    # Referer der eigene (Mitschnitt Firefox de; Quelltext network.http.sendOriginHeader 2). Seitenaufruf: vor
    # Connection, fetch(): hinter dem Referer. Setzt die Site selbst einen, gewinnt ihrer (requestHandler).
    if bPost or (bApi and sReferer and _origin(sReferer) != _origin(sUrl)):
        if bApi:
            aReferer = aReferer + [('Origin', _origin(sReferer or sUrl))]
        else:
            h.append(('Origin', _origin(sReferer or sUrl)))
    aConnection = [('Connection', 'keep-alive')]  # Firefox-Mitschnitt; auf der Leitung steht close, urllib ersetzt den Wert
    # Firefox stellt die beiden je Abruftyp verschieden: fetch() Referer vor Connection,
    # Seitenaufruf Connection vor Referer (Firefox-Mitschnitte)
    h += (aReferer + aConnection) if bApi else (aConnection + aReferer)
    if bApi:
        if bSecure:
            # fetch(): Dest empty, Mode cors (Firefox-Mitschnitt), Site aus dem Referer,
            # ohne Referer same-origin (_fetchSite)
            h += [('Sec-Fetch-Dest', 'empty'), ('Sec-Fetch-Mode', 'cors'), ('Sec-Fetch-Site', _fetchSite(sUrl, sReferer, True))]
        # fetch() ohne Nutzereingabe schickt keinen Priority-Kopf: Firefox stuft fetch() als Unblocked ein, die
        # Dringlichkeit 3 ist die Vorgabe und wird weggelassen (Firefox-Mitschnitt; Quelltext FetchDriver.cpp, SetPriorityHeader)
    else:
        h.append(('Upgrade-Insecure-Requests', '1'))  # Seitenaufruf (Firefox-Mitschnitt); Quelltext: jede Navigation, auch an http
        if bSecure:
            # Seitenaufruf: Dest document, Mode navigate, Site aus dem Referer, User ?1 = vom Nutzer ausgeloest
            # (Adresszeile/Klick; eine Skript-Navigation schickt kein Sec-Fetch-User); Formular-POST per Klick auf
            # derselben Seite: dieselben vier Zeilen mit same-origin (alles Firefox-Mitschnitte)
            h += [('Sec-Fetch-Dest', 'document'), ('Sec-Fetch-Mode', 'navigate'), ('Sec-Fetch-Site', _fetchSite(sUrl, sReferer, bPost)), ('Sec-Fetch-User', '?1')]
        h.append(('Priority', 'u=0, i'))  # Seitenaufruf (Firefox-Mitschnitt)
    return h


def _secure(sUrl):
    """Bekommt diese Adresse Sec-Fetch-Zeilen? Firefox schickt sie nur an vertrauenswuerdige Ziele (SecFetch.cpp,
    potentially trustworthy): https, localhost, 127.0.0.1 — gilt im ersten Abruf und auf jedem Hop."""
    p = urlparse(sUrl)
    return p.scheme == 'https' or (p.hostname or '') in ('localhost', '127.0.0.1')


def _origin(sUrl):
    """Ursprung einer Adresse wie im Origin-Kopf: Schema://Host[:Port], Standard-Port ohne Angabe."""
    p = urlparse(sUrl)
    port = p.port
    if port in (None, {'http': 80, 'https': 443}.get(p.scheme)):
        return '%s://%s' % (p.scheme, (p.hostname or '').lower())
    return '%s://%s:%d' % (p.scheme, (p.hostname or '').lower(), port)


def _refererFor(sReferer, sUrl):
    """Referer nach Firefox' Standard-Policy strict-origin-when-cross-origin: an den eigenen Ursprung voll, an einen
    fremden nur der Ursprung mit /, von https nach http keiner (None) — im ersten Abruf und auf jedem Hop (Firefox-
    Mitschnitte). Eine Seite mit eigener Referrer-Policy traegt das Site-File (serienstream: no-referrer).
    """
    if _origin(sReferer) == _origin(sUrl):
        return sReferer
    if urlparse(sReferer).scheme == 'https' and urlparse(sUrl).scheme != 'https':
        return None
    return _origin(sReferer) + '/'


def redirectHop(sOldUrl, sNewUrl, sReferer, sSite, sOrigin, bCors, bPost, bPostHop=False):
    """Naechster Hop einer Weiterleitung, wie Firefox ihn bildet: {Kopfzeile: Wert}, None = weglassen; Eingaben vom
    bisherigen Hop (Referer, Sec-Fetch-Site, Origin, bCors, bPost, bPostHop). Nach Firefox-Mitschnitten, SecFetch.cpp
    und Fetch-Standard: Sec-Fetch-Site ueber die ganze Kette, Referer strict-origin-when-cross-origin, Origin je Lage.
    """
    dOut = {}
    sOld, sNew = _origin(sOldUrl), _origin(sNewUrl)
    if sSite and sSite != 'none':
        dOut['Sec-Fetch-Site'] = 'same-origin' if sSite == 'same-origin' and sNew == sOld else 'cross-site'
    if sReferer and _origin(sReferer) != sNew:
        dOut['Referer'] = _refererFor(sReferer, sNewUrl)
    sSeite = sOrigin or sOld  # ohne Origin war der Abruf bis hierher same-origin
    # Ein POST traegt Origin auch beim eigenen Ursprung; ob er schon fremden Boden betreten hat, zeigt der bisherige
    # Hop (sOld). fetch() POST an einen fremden Ursprung, dessen 302 zurueck zur Seite fuehrt, schickt Origin: null
    # (Firefox-Mitschnitt).
    if bCors and (sOrigin == 'null' or (sOrigin and (not bPost or sOld != sSeite)) or sNew != sSeite):
        bTainted = sOrigin == 'null' or (sNew != sOld and sSeite != sOld)
        dOut['Origin'] = 'null' if bTainted else sSeite
    elif bPostHop:
        # Der Hop bleibt ein POST und traegt Origin wie jeder POST, den Ursprung der Seite; "null" erst, wenn die
        # Kette schon auf fremdem Boden war und den Ursprung erneut wechselt (Fetch-Standard redirect-taint), und
        # bei https auf http. Firefox-Mitschnitt: Formular-POST auf 307 ueber einen fremden Host zurueck.
        bTainted = sOrigin == 'null' or (sNew != sOld and sSeite != sOld)
        bAbstieg = sSeite.lower().startswith('https://') and not sNewUrl.lower().startswith('https://')
        dOut['Origin'] = 'null' if (bTainted or bAbstieg) else sSeite
    else:
        dOut['Origin'] = None
    if not _secure(sNewUrl):
        for sKey in ('Sec-Fetch-Dest', 'Sec-Fetch-Mode', 'Sec-Fetch-Site', 'Sec-Fetch-User'):
            dOut[sKey] = None
    return dOut
