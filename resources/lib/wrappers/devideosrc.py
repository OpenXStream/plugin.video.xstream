# -*- coding: utf-8 -*-
# Python 3
"""Wrapper-Resolver fuer die DEVIDEOSRC-Plattform (auch meinecloud): Filme (resolveDevideosrc), Serien
(resolveDevideosrcSerial, buildMergedHosters). Schema: GET Embed-Seite -> Token (gebunden, kurzlebig, deshalb ohne
Cache), POST /api/embed-links -> Quellen. Nutzer: hdfilme (Serien-Merge mit den nativen Hostern) und streamcloud.
"""

import base64
import json
import re
import time
from urllib.parse import urlparse

from resources.lib.handler.requestHandler import cRequestHandler, REQUEST_ERRORS
from resources.lib.logger import logger
from resources.lib.tools import cParser, cUtil


# ══════════════════════════════════════════════
#   devideosrc — gemeinsame Konstanten
# ══════════════════════════════════════════════

# Trigger fuer den URL-Match ohne TLD (robust gegen TLD-Wechsel): zwei Markennamen derselben Plattform, gleicher
# Katalog, gleiche Hoster. Seiten betten noch meinecloud-Adressen ein, gefragt wird nur unter PLATFORM_SERIAL_HOSTS.
DEVIDEOSRC_TRIGGER = 'devideosrc'
MEINECLOUD_TRIGGER = 'meinecloud'
PLATFORM_TRIGGERS = (DEVIDEOSRC_TRIGGER, MEINECLOUD_TRIGGER)

# Bekannte Hosts der Plattform (gleicher Katalog, gleiche API) in fester Reihenfolge, die Hauptdomain zuerst; ein Host,
# den die Site nennt und der hier fehlt, kommt danach. Bewusste Ausnahme vom Kein-Hardcoding: die Hosts sind
# Plattform-Eigenschaft.
PLATFORM_SERIAL_HOSTS = ('devideosrc.co',)

# So viele Sekunden muss ein Token beim POST mindestens noch gelten.
_TOKEN_MARGIN = 30

# JSON-API der Plattform (Schema siehe Kopf).
EMBED_API_PATH = '/api/embed-links'

# Token im Inline-Skript der Embed-Seite:  token: "<b64>.<sig>"
_RE_TOKEN = re.compile(r"token\s*:\s*[\"']([^\"']{16,})[\"']")
# Erster Plattform-Host im Site-HTML (Embed-Snippet der Seite).
_RE_PLATFORM_HOST = re.compile(r'https?://([a-z0-9.-]*(?:%s)[a-z0-9.-]*)' % '|'.join(re.escape(t) for t in PLATFORM_TRIGGERS), re.I)
_RE_IMDB = re.compile(r'tt\d+')
# tt-ID im Plattform-Snippet der Site, alle Formen (`var imdb` / `var rawImdb`, Wert auch in `String(…)`, siehe platformImdbId).
_RE_SNIPPET_IMDB = re.compile(r"var (?:imdb|rawImdb) = (?:String\()?'\s*(tt\d+)\s*'")
# tt-ID aus einer Serien-Adresse der Plattform im Site-HTML (Player-iframe oder Link, …/serial/<tt>…), bis zum
# Ende der Adresse begrenzt (kein Anfuehrungszeichen, kein Leerzeichen, keine spitze Klammer dazwischen).
_RE_PLATFORM_SERIAL_IMDB = re.compile(r'(?:%s)[^"\'\s<>]*?/serial/(tt\d+)' % '|'.join(re.escape(t) for t in PLATFORM_TRIGGERS), re.I)
# tt-ID aus dem Feld imdb der Seitendaten einer App (Next.js-Datenstrom der Seite, dort mit \" geschrieben, oder JSON
# ohne Maskierung), siehe platformImdbId.
_RE_APP_IMDB = re.compile(r'\\?"imdb\\?"\s*:\s*\\?"(tt\d+)\\?"')
# Film-Adresse der Plattform im Site-HTML (…/movie/<tt>, auch …/custom/movie/<tt>), als iframe oder Link und in den
# Seitendaten einer App (dort mit \" geschrieben: die Adresse endet am Backslash), siehe platformMovieUrl.
_RE_PLATFORM_MOVIE = re.compile(r'https?://[a-z0-9.-]*(?:%s)[^"\'\s<>\\]*?/movie/tt\d+' % '|'.join(re.escape(t) for t in PLATFORM_TRIGGERS), re.I)


def isPlatformUrl(sUrl):
    """True, wenn die URL zur devideosrc/meinecloud-Plattform gehoert — fuer beide Markennamen (kein Substring steckt
    in beiden, deshalb eine Funktion statt einer zweiten Konstante)."""
    return bool(sUrl) and any(t in sUrl for t in PLATFORM_TRIGGERS)


def platformSnippetId(sHtml):
    """tt-ID aus dem Plattform-Snippet der Seite, '' wenn keins da ist — ohne Rueckfall auf das Muster.
    Die eine Stelle fuer den Snippet-Ausdruck (alle Formen, siehe platformImdbId).
    """
    m = _RE_SNIPPET_IMDB.search(sHtml or '')
    return m.group(1) if m else ''


def platformImdbId(sHtml):
    """IMDb-ID fuer den Serienweg aus dem Site-HTML, '' wenn nichts gefunden (der Caller ueberspringt dann den
    devideosrc-Weg): zuerst das Snippet (var imdb / var rawImdb, auch in String(…)), dann die erste Serien-Adresse der
    Plattform, dann das Feld imdb der Seitendaten, sonst tt+7-9 Ziffern — das Muster allein kuerzt verlaengerte IDs.
    """
    if not sHtml:
        return ''
    sId = platformSnippetId(sHtml)
    if sId:
        return sId
    m = _RE_PLATFORM_SERIAL_IMDB.search(sHtml)
    if m:
        return m.group(1)
    m = _RE_APP_IMDB.search(sHtml)
    if m:
        return m.group(1)
    m = re.search(r'(tt\d{7,9})', sHtml)
    return m.group(1) if m else ''


def platformMovieUrl(sHtml):
    """Plattform-Adresse eines Films aus dem Site-HTML (…/movie/<tt>, fuer resolveDevideosrc), '' wenn keine da ist:
    die erste Film-Adresse der Plattform (iframe oder Seitendaten der Next.js-App), begrenzt bis zum Adress-Ende;
    Download- und Serien-Adressen zaehlen nicht. Die ID wird ohne Laengengrenze gelesen (verlaengerte IDs bleiben ganz).
    """
    m = _RE_PLATFORM_MOVIE.search(sHtml or '')
    return m.group(0) if m else ''


# Hoster-URLs ohne brauchbare Media-ID: (1) LEERE Platzhalter, nach dem Hoster-Praefix kommt nichts (auch die
# Plattform-eigenen movie|serial — sonst ein Abruf auf einen sicheren 404 mit Fehlerfenster); (2) SCHROTT-IDs
# 'embed-<1-2 Zeichen>.html' aus auskommentierten Bloecken (echte IDs sind zwoelfstellig und bleiben).
EMPTY_ID_PATTERN = re.compile(r'/(?:e|d|f|v|embed|embed-|movie|serial)/?(?:\.html)?$|/embed-[a-z0-9]{1,2}\.html$', re.I)


def _decodeLink(sValue):
    """Eine Hoster-Adresse der Plattform normalisieren: base64 dekodieren, Klartext durchreichen — nur wenn der Wert
    keine Adresse ist UND die Dekodierung eine ergibt (die Plattform lieferte kodierte und Klartext-Werte gemischt).
    Nie None.
    """
    if not sValue:
        return sValue
    sTrimmed = sValue.strip()
    if sTrimmed.startswith('//') or sTrimmed.lower().startswith('http'):
        return sValue
    try:
        # Padding ergaenzen (die Plattform liefert es mit; fehlt ein '=', fiele sonst eine gueltige Adresse weg).
        sDecoded = base64.b64decode(sTrimmed + '=' * (-len(sTrimmed) % 4)).decode('utf-8', 'ignore').strip()
    except Exception:
        return sValue
    if sDecoded.startswith('//') or sDecoded.lower().startswith('http'):
        return sDecoded
    return sValue


def _fixScheme(sUrl):
    """Protokoll-relative URL (//host/...) auf https: normalisieren — eine Stelle fuer buildHosterFromUrl() und den
    Dedup-Schluessel in expandHosterList(): devideosrc liefert //host/x, Sites https://host/x (sonst doppelt).
    """
    return ('https:' + sUrl) if sUrl.startswith('//') else sUrl


def _platformBase(sUrl):
    """Schema und Host einer Plattform-Adresse ('https://host'), '' wenn keine."""
    sUrl = _fixScheme(sUrl or '')
    if not isPlatformUrl(sUrl):
        return ''
    oParts = urlparse(sUrl)
    if not oParts.hostname:
        return ''
    return '%s://%s' % (oParts.scheme or 'https', oParts.hostname)


def _discoverPlatformBase(sHtml):
    """Plattform-Host fuer den Serien-Resolver: der erste Plattform-Link im
    Site-HTML, sonst der erste Host aus PLATFORM_SERIAL_HOSTS (Begruendung dort)."""
    m = _RE_PLATFORM_HOST.search(sHtml or '')
    if m:
        return 'https://' + m.group(1)
    return 'https://' + PLATFORM_SERIAL_HOSTS[0]


def _embedPage(sBase, sKind, sImdb, referer=''):
    """Embed-Seite der Plattform laden (Film: movie, Serie: serial) -> HTML oder ''. Ohne Cache (der Token gilt nur
    kurz), ohne Fehlerfenster (Hilfsabruf, der Nutzer hat die Plattform nicht angeklickt).
    """
    sUrl = '%s/%s/%s' % (sBase, sKind, sImdb)
    try:
        oRequest = cRequestHandler(sUrl, caching=False, ignoreErrors=True)
        if referer:
            oRequest.addHeaderEntry('Referer', referer)
        sHtml = oRequest.request()
        if not sHtml or sHtml in REQUEST_ERRORS:
            logger.info('wrappers.devideosrc: keine Antwort von %s (Status %s)' % (sUrl, oRequest.getStatus()))
            return ''
        return sHtml
    except Exception as e:
        logger.error('wrappers.devideosrc: %s bei %s' % (e, sUrl))
    return ''


def _embedToken(sHtml):
    """Token aus dem Inline-Skript der Embed-Seite, '' wenn keiner da ist."""
    m = _RE_TOKEN.search(sHtml or '')
    return m.group(1) if m else ''


def _tokenFresh(sToken):
    """True, wenn der Ablauf in der Token-Nutzlast noch mindestens _TOKEN_MARGIN
    Sekunden hin ist; ohne lesbare Nutzlast True (dann entscheidet die API)."""
    try:
        sRaw = (sToken or '').split('.', 1)[0]
        aParts = base64.b64decode(sRaw + '=' * (-len(sRaw) % 4)).decode('utf-8', 'replace').split('|')
        return int(aParts[4]) > int(time.time()) + _TOKEN_MARGIN
    except Exception:
        return True


def _hostOrder(sNamed):
    """Reihenfolge der Plattform-Hosts: PLATFORM_SERIAL_HOSTS in fester Folge, danach ein anderer genannter Host —
    nie einer der Marke meinecloud: deren Domain ist aus der Liste genommen, die Plattform antwortet unter den festen."""
    aOrder = ['https://' + sHost for sHost in PLATFORM_SERIAL_HOSTS]
    sHost = urlparse(sNamed).hostname if sNamed else ''
    if sHost and sHost not in PLATFORM_SERIAL_HOSTS and MEINECLOUD_TRIGGER not in sHost:
        aOrder.append(sNamed)
    return aOrder


def _freshToken(aBases, sKind, sImdb, referer=''):
    """Embed-Seite auf den Hosts der Reihe nach holen, bis ein gueltiger Token da ist -> (base, token,
    seitenadresse) oder ('', '', '') — jeder Abbruch steht im Log.
    """
    for sBase in aBases:
        sPageUrl = '%s/%s/%s' % (sBase, sKind, sImdb)
        sHtml = _embedPage(sBase, sKind, sImdb, referer)
        if not sHtml:
            continue
        sToken = _embedToken(sHtml)
        if not sToken:
            logger.info('wrappers.devideosrc: kein Token auf %s (Titel unbekannt oder Seite umgebaut)' % sPageUrl)
            continue
        if not _tokenFresh(sToken):
            logger.info('wrappers.devideosrc: Token von %s schon abgelaufen (gecachte Seite), naechster Host' % sPageUrl)
            continue
        return sBase, sToken, sPageUrl
    return '', '', ''


def _embedLinks(sBase, sType, sId, sToken, referer=''):
    """POST /api/embed-links -> Antwort-Dict mit ok=True, sonst None (Log). 403 heisst: zu dieser ID gibt es den
    angefragten Typ nicht (tv fuer einen Film und umgekehrt) oder der Token passt nicht mehr.
    """
    sUrl = sBase + EMBED_API_PATH
    try:
        oRequest = cRequestHandler(sUrl, caching=False, ignoreErrors=True, method='POST',
                                   data=json.dumps({'type': sType, 'id': sId, 'token': sToken}))
        oRequest.addHeaderEntry('Content-Type', 'application/json')
        oRequest.addHeaderEntry('Origin', sBase)
        if referer:
            oRequest.addHeaderEntry('Referer', referer)
        oData = oRequest.requestJson()
        if oData is None:
            logger.info('wrappers.devideosrc: keine JSON-Antwort fuer %s/%s (Status %s)' % (sType, sId, oRequest.getStatus()))
            return None
        if not isinstance(oData, dict) or not oData.get('ok'):
            sError = oData.get('error') if isinstance(oData, dict) else 'kein Objekt'
            logger.info('wrappers.devideosrc: API lehnt %s/%s ab (%s)' % (sType, sId, sError))
            return None
        return oData
    except Exception as e:
        logger.error('wrappers.devideosrc: %s bei %s' % (e, sUrl))
    return None


def _sourceUrls(aSources):
    """Hoster-Adressen aus einer 'sources'-Liste der API: normalisiert
    (_decodeLink), ohne Plattform-Self-Refs, ohne Dubletten, in API-Reihenfolge."""
    aOut = []
    for oSource in aSources or []:
        if not isinstance(oSource, dict):
            continue
        sUrl = _decodeLink((oSource.get('url') or '').strip())
        if not sUrl or isPlatformUrl(sUrl) or sUrl in aOut:
            continue
        aOut.append(sUrl)
    return aOut


# ══════════════════════════════════════════════
#   devideosrc — Filme
# ══════════════════════════════════════════════

def resolveDevideosrc(sUrl, referer=''):
    """Plattform-Adresse eines Films (<host>/movie/<imdb>) -> Liste der Hoster-Adressen; Fehlerwege liefern [] und
    eine Logzeile, nie ein Fenster.
    """
    try:
        sBase = _platformBase(sUrl)
        m = _RE_IMDB.search(sUrl or '')
        if not sBase or not m:
            logger.info('wrappers.devideosrc: keine Plattform-Adresse mit IMDb-ID: %s' % sUrl)
            return []
        sImdb = m.group(0)
        sBase, sToken, sPageUrl = _freshToken(_hostOrder(sBase), 'movie', sImdb, referer)
        if not sToken:
            return []
        oData = _embedLinks(sBase, 'movie', sImdb, sToken, sPageUrl)
        aUrls = _sourceUrls((oData or {}).get('sources'))
        if not aUrls:
            logger.info('wrappers.devideosrc: keine Hoster fuer %s' % sImdb)
        return aUrls
    except Exception as e:
        logger.error('wrappers.devideosrc: %s bei %s' % (e, sUrl))
    return []


def expandHosterList(aRawUrls, referer=''):
    """Hoster-Liste expandieren: Plattform-URLs durch resolveDevideosrc() ersetzen, andere durchreichen (referer
    fuer den devideosrc-Abruf), Dedup schema-normalisiert (_fixScheme). Ausgeliefert wird die Original-URL (kann
    protokoll-relativ sein, den Schema-Fix macht buildHosterFromUrl).
    """
    seen = set()
    expanded = []
    for sUrl in aRawUrls or []:
        if not sUrl:
            continue
        # Platzhalter ohne brauchbare ID sofort verwerfen — VOR dem devideosrc-Zweig: ein leerer
        # Plattform-Link liefe sonst als Netzabruf auf einen sicheren 404 mit Fehlerfenster. Fuer die
        # uebrigen Hoster derselbe Filter wie in buildHosterFromUrl().
        if EMPTY_ID_PATTERN.search(sUrl):
            continue
        if isPlatformUrl(sUrl):
            for sResolvedUrl in resolveDevideosrc(sUrl, referer=referer):
                if sResolvedUrl and _fixScheme(sResolvedUrl) not in seen:
                    seen.add(_fixScheme(sResolvedUrl))
                    expanded.append(sResolvedUrl)
        elif _fixScheme(sUrl) not in seen:
            seen.add(_fixScheme(sUrl))
            expanded.append(sUrl)
    return expanded


def buildHosterFromUrl(sUrl, sQuality='', includeQualitySuffix=True):
    """Aus einer Hoster-URL ein Standard-Hoster-Dict ('link', 'name', 'displayedName') bauen: YouTube-Trailer skippen,
    Schema-Fix, Hostname als Name, Blocked-Hoster-Check; 'quality' und der Suffix im Namen (includeQualitySuffix) nur
    mit einer Qualitaet der Seite. None, wenn die URL geskippt wird (YouTube, Blocked, leer, ungueltig).
    """
    if not sUrl:
        return None
    if 'youtube' in sUrl:
        return None
    if EMPTY_ID_PATTERN.search(sUrl):
        return None
    sUrl = _fixScheme(sUrl)
    try:
        sName = cParser.urlparse(sUrl).split('.')[0].strip()
    except Exception:
        sName = ''
    if not sName:
        return None
    try:
        from resources.lib.config import cConfig
        if cConfig().isBlockedHoster(sName)[0]:
            return None
    except Exception:
        pass
    hoster = {'link': sUrl, 'name': sName, 'displayedName': sName}
    if sQuality:
        hoster['quality'] = sQuality
        if includeQualitySuffix:
            hoster['displayedName'] = '%s [I][%sp][/I]' % (sName, sQuality)
    return hoster


# Mehrere Quellen einer Folge gehen als EIN Parameter (devideosrc_url) durch die Kodi-Runde: Trenner ist der
# Zeilenumbruch (in keiner Adresse, ueberlebt urlencode/parse_qsl als %0A). Ein Wert mit einer Adresse entpackt zu
# einer Liste mit einem Eintrag.
SOURCE_SEPARATOR = '\n'


def packSourceUrls(aUrls):
    """Adressen einer Folge -> ein Parameterwert (Trenner SOURCE_SEPARATOR)."""
    return SOURCE_SEPARATOR.join(sUrl for sUrl in (aUrls or []) if sUrl)


def unpackSourceUrls(sValue):
    """Parameterwert aus packSourceUrls -> Liste der Adressen (leer -> [])."""
    return [sUrl.strip() for sUrl in (sValue or '').split(SOURCE_SEPARATOR) if sUrl.strip()]


def buildMergedHosters(aNativeRawUrls, devideosrcUrls='', referer='', sQuality=''):
    """Native Hoster-URLs und die devideosrc-Adressen einer Episode zu EINER deduplizierten Hoster-Dict-Liste: native
    zuerst (meist mehr Hoster), devideosrc dazu, gleiche finale URL raus. devideosrcUrls als Liste oder gepackter
    Wert (packSourceUrls); leere Eingaben ok, kein Crash.
    """
    hosters = []
    seen = set()
    # Native zuerst — devideosrc-Wrapper expandieren, interne /vod/-Links filtern.
    for sUrl in expandHosterList(aNativeRawUrls or [], referer=referer):
        # Interne Site-URLs (z.B. /vod/vpn.html) raus, aber NICHT protokoll-relative (//host/...): externe Hoster.
        if sUrl.startswith('/') and not sUrl.startswith('//'):
            continue
        hoster = buildHosterFromUrl(sUrl, sQuality=sQuality, includeQualitySuffix=True)
        if hoster and hoster['link'] not in seen:
            seen.add(hoster['link'])
            hosters.append(hoster)
    # devideosrc-Adressen als zusaetzliche Hoster (String = gepackter Parameter)
    aDevideosrcUrls = unpackSourceUrls(devideosrcUrls) if isinstance(devideosrcUrls, str) else list(devideosrcUrls or [])
    for sUrl in aDevideosrcUrls:
        hoster = buildHosterFromUrl(sUrl, sQuality=sQuality, includeQualitySuffix=True)
        if hoster and hoster['link'] not in seen:
            seen.add(hoster['link'])
            hosters.append(hoster)
    return hosters


# ══════════════════════════════════════════════
#   devideosrc — Serien
# ══════════════════════════════════════════════

def _apiEpisodes(oTv):
    """'tv'-Objekt der API -> Episoden-Dicts der Sites, sortiert nach Staffel/Folge; Folgen ohne Quelle fallen weg,
    season/episode sind int (die Sites rechnen damit).
    """
    aEpisodes = []
    for oSeason in (oTv or {}).get('seasons') or []:
        if not isinstance(oSeason, dict):
            continue
        try:
            iSeason = int(oSeason.get('season_number'))
        except (TypeError, ValueError):
            continue
        for oEpisode in oSeason.get('episodes') or []:
            if not isinstance(oEpisode, dict):
                continue
            try:
                iEpisode = int(oEpisode.get('episode_number'))
            except (TypeError, ValueError):
                continue
            aUrls = _sourceUrls(oEpisode.get('sources'))
            if not aUrls:
                continue
            aEpisodes.append({
                'season':  iSeason,
                'episode': iEpisode,
                'title':   cUtil.unescape((oEpisode.get('title') or '').strip()),
                'urls':    aUrls,
            })
    aEpisodes.sort(key=lambda oEp: (oEp['season'], oEp['episode']))
    return aEpisodes


def resolveDevideosrcSerial(sImdbId, referer='', siteHtml=None):
    """Serien-Daten der Plattform zu einer IMDb-ID ('tt…' oder Ziffern) -> Episoden-Dicts; Hosts nach _hostOrder
    (siteHtml kann einen weiteren nennen), referer ist die Adresse der Site-Seite. [] wenn die Plattform keine Serie zu
    dieser ID kennt oder nicht antwortet (Logzeile, kein Fenster).
    """
    try:
        sImdbId = str(sImdbId or '').strip()
        if sImdbId.startswith('tt'):
            sImdbId = sImdbId[2:]
        if not sImdbId.isdigit():
            logger.info('wrappers.devideosrc_serial: ungueltige IMDb-ID "%s"' % sImdbId)
            return []
        sImdb = 'tt' + sImdbId
        sBase, sToken, sPageUrl = _freshToken(_hostOrder(_discoverPlatformBase(siteHtml)), 'serial', sImdb, referer)
        if not sToken:
            return []
        oData = _embedLinks(sBase, 'tv', sImdb, sToken, sPageUrl)
        if not oData:
            return []
        aEpisodes = _apiEpisodes(oData.get('tv'))
        logger.info('wrappers.devideosrc_serial: %d Folgen fuer %s' % (len(aEpisodes), sImdb))
        return aEpisodes
    except Exception as e:
        logger.error('wrappers.devideosrc_serial: %s bei %s' % (e, sImdbId))
    return []
