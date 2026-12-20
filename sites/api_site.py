# -*- coding: utf-8 -*-
# Python 3
#
# Always pay attention to the translations in the menu!
# API Seite: ein JSON-Backend hinter vielen Spiegel-Domains mit demselben Katalog — /data/browse/ (Listen und Suche),
# /data/watch/ (Streams eines Titels, Serien je Staffel ein Eintrag), /data/seasons/ (alle Staffeln einer Serie).
# Nur Filme, Serien und Suche: allein order_by=releases ist bis zur letzten Seite gefuellt.

import re
import xbmcgui
from urllib.parse import quote
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser

SITE_IDENTIFIER = 'api_site'
SITE_NAME = 'API Seite'
SITE_ICON = 'api_site.png'
DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'megakino.to')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)
URL_MAIN = 'https://' + DOMAIN
URL_LIST = URL_MAIN + '/data/browse/?lang=%s&type=%s&order_by=releases&page=%s'
URL_SEARCH = URL_MAIN + '/data/browse/?lang=%s&keyword=%s&page=%s'
URL_WATCH = URL_MAIN + '/data/watch/?_id=%s'
URL_SEASONS = URL_MAIN + '/data/seasons/?lang=%s&original_title=%s'
URL_THUMBNAIL = 'https://image.tmdb.org/t/p/w300%s'
# Doppelter Schraegstrich hinter dem Host einer Hoster-Adresse (die API liefert so verbaute Links)
_RE_SLASHES = re.compile(r'^(https?://[^/?#]+)/{2,}')
# Sprachfilter der API: 2 = Deutsch, 3 = Englisch, all = alles. Hier fest Deutsch, unabhaengig von
# "Bevorzugte Sprache" — Listen, Suche und Staffeln sind bei jeder Einstellung dieselben.
LANG = '2'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

# Serien fuehrt die API je Staffel als eigenen Eintrag, die Staffel steht nur im
# Titel: "Name - Staffel 1", "Name  - Staffel 1", "Name - Season 3", "Name: Season 8".
# Dasselbe Muster nutzt das Frontend der Seite selbst, um den Serientitel zu bilden.
_RE_SEASON_SUFFIX = re.compile(r'\s*[-\u2013:]?\s*(?:Staffel|Season)\s*\d+\s*$')
# Qualitaet aus dem Release-Namen der Streams ("...GERMAN.DL.1080P.WEB.X264-WAYNE"):
# erst eine Aufloesung, sonst die Quelle. Ganze Token, sonst trifft TS auch YTS.
_RE_RESOLUTION = re.compile(r'\b(2160p|1440p|1080p|720p|480p|360p)\b', re.I)
_RE_SOURCE = re.compile(r'\b(BluRay|BDRip|BRRip|WEB-DL|WEBRip|WEB|HDTV|HDRip|DVDRip|HDCAM|CAM|TS|HD|SD)\b', re.I)


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.%s.lastSearchText' % SITE_IDENTIFIER)
    params = ParameterHandler()
    params.setParam('sUrl', URL_LIST % (LANG, 'movies', 1))
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showEntries'), params)  # Filme
    params = ParameterHandler()
    params.setParam('sUrl', URL_LIST % (LANG, 'tvseries', 1))
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showEntries'), params)  # Serien
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Suche
    cGui().setEndOfDirectory()


def _fetchJson(sUrl, sHost, caching, ignoreErrors):
    # Adressen bleiben roh im Parameter und werden erst hier kodiert: Leerzeichen, Umlaute, '#' als %23 (sonst kappt
    # urllib ab dem Fragment). '+' bleibt ein Plus im Begriff; '%' bleibt stehen, damit der schon kodierte Serientitel
    # bei /data/seasons/ nicht doppelt kodiert wird.
    oRequest = cRequestHandler(quote(sUrl, safe=':/?&=%'), caching=caching, ignoreErrors=ignoreErrors)
    oRequest.addHeaderEntry('Referer', 'https://' + sHost + '/')
    oRequest.addHeaderEntry('Origin', 'https://' + sHost)
    return oRequest.requestJson(), oRequest.getStatus()


def _apiRequest(sUrl, caching=True, ignoreErrors=False):
    # Ein Abruf ueber die eingestellte Domain; der requestHandler meldet wie ueberall, in der globalen Suche still
    # (ignoreErrors vom Aufrufer). Kein Cache-Buster: eine Adresse mit unbekanntem Parameter laesst das Backend haengen.
    return _fetchJson(sUrl, DOMAIN, caching, ignoreErrors)[0]


def _isSeries(sTitle):
    return bool(_RE_SEASON_SUFFIX.search(sTitle))


def _seriesTitle(sTitle):
    # Serienname ohne den Staffel-Zusatz — fuer TVShowTitle (Weitere Quellen,
    # Trailer, TMDB-Info suchen damit die Serie statt "Folge 8").
    return _RE_SEASON_SUFFIX.sub('', sTitle).strip()


def _thumbnail(movie):
    for sKey in ('poster_path_season', 'poster_path', 'backdrop_path'):
        if movie.get(sKey):
            return URL_THUMBNAIL % str(movie[sKey])
    return ''


def _pageUrl(sUrl, iPage):
    return re.sub(r'([?&]page=)\d+', r'\g<1>%d' % iPage, sUrl)


def _rx(sText):
    """Die API liest keyword= und original_title= als regulaeren Ausdruck („(" laesst sie haengen, „[REC]" trifft jeden
    Titel mit R, E oder C), darum bekommen die Zeichen mit Bedeutung im Ausdruck einen Rueckstrich."""
    return re.sub(r'([\\^$.|?*+()\[\]{}])', r'\\\1', sText)


def _keyword(sSearchText):
    """Suchbegriff fuer keyword=: _rx und ganz kodiert — roh trennte „&" den Parameter („Fast & Furious" suchte „fast "),
    „%" lief ins Leere („100% Wolf" ohne Treffer). _fetchJson laesst die %XX-Folgen stehen."""
    return quote(_rx(sSearchText), safe='')


def _getQuality(sRelease):
    isMatch = _RE_RESOLUTION.search(sRelease) or _RE_SOURCE.search(sRelease)
    return isMatch.group(1) if isMatch else ''


def _streamKey(sLink):
    # Schluessel fuer den Dubletten-Schnitt in showHosters: die API fuehrt dieselbe Datei vielfach (Tracking-Anhang,
    # Spiegel-Domains desselben Hosters). Ob es dieselbe ist, entscheidet ResolveURL (Resolver plus Media-ID aus dessen
    # Muster); ohne ID ist der Link selbst der Schluessel, der Eintrag bleibt dann stehen.
    try:
        # Erst hier: der Import laedt alle Resolver-Plugins, Menue und Listen der Seite brauchen ihn nicht
        import resolveurl as resolver
        oMediaFile = resolver.HostedMediaFile(url=sLink)
        if oMediaFile.valid_url():
            oResolver = oMediaFile.get_resolvers(validated=True)[0]
            aHostId = oResolver.get_host_and_id(sLink)
            if aHostId and aHostId[1]:
                return (oResolver.name, aHostId[1])
    except Exception:
        pass
    return sLink


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl:
        entryUrl = params.getValue('sUrl')
    aJson = _apiRequest(entryUrl, ignoreErrors=(sGui is not False))
    # Hinter dem Listenende antwortet die API mit movies=0 (Zahl statt Liste)
    aMovies = aJson.get('movies') if isinstance(aJson, dict) else None
    if not isinstance(aMovies, list) or not aMovies:
        if not sGui:
            oGui.showInfo()
        return

    total = len(aMovies)
    iSeries = 0
    for movie in aMovies:
        if '_id' not in movie:
            continue
        sTitle = ' '.join(str(movie.get('title', '')).split())   # doppelte und randstaendige Leerzeichen der API
        if not sTitle:
            continue
        isTvshow = _isSeries(sTitle)
        oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        sThumbnail = _thumbnail(movie)
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        sYear = str(movie.get('year', ''))
        if len(sYear) == 4:
            oGuiElement.setYear(sYear)
        try:
            if float(movie.get('rating') or 0) > 0:
                oGuiElement.addItemValue('rating', movie['rating'])
        except (TypeError, ValueError):
            pass
        # Genre liefert die API je Eintrag mit (Text oder Liste), kein Abruf noetig
        aGenres = movie.get('genres')
        if isinstance(aGenres, list):
            aGenres = ', '.join(str(g).strip() for g in aGenres if str(g).strip())
        if aGenres:
            oGuiElement.addItemValue('genre', str(aGenres).strip())
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        if isTvshow:
            iSeries += 1
            oGuiElement.setTVShowTitle(_seriesTitle(sTitle))
        params.setParam('entryUrl', URL_WATCH % str(movie['_id']))
        params.setParam('sName', sTitle)
        params.setParam('sThumbnail', sThumbnail)
        oGui.addFolder(oGuiElement, params, isTvshow, total)

    if not sGui:
        # Beleg fuer die Folgeseite ist der pager der Antwort, daraus auch die Seitenlage
        pager = aJson.get('pager') or {}
        try:
            iPage, iLast = int(pager.get('currentPage') or 0), int(pager.get('totalPages') or 0)
        except (TypeError, ValueError):
            iPage, iLast = 0, 0
        if iPage and iPage < iLast:
            params = ParameterHandler()
            params.setParam('sUrl', _pageUrl(entryUrl, iPage + 1))
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', params, cGui.pageInfo(iPage, iLast))
        oGui.setView('tvshows' if iSeries == total else 'movies')
        oGui.setEndOfDirectory()


def showSeasons():
    # Staffelebene wie auf der Seite: /data/seasons/ liefert alle Staffeln der Serie, dafuer die Sprache aus der
    # watch-Antwort (fuer die Folgen ohnehin faellig; fehlt sie, gilt Deutsch). Nur eine Staffel oder keine Antwort:
    # direkt die Folgen des angeklickten Eintrags.
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sThumbnail = params.getValue('sThumbnail') or ''
    sName = params.getValue('sName') or ''
    aJson = _apiRequest(sUrl)
    if not isinstance(aJson, dict):
        cGui().showInfo()
        return
    sLang = str(aJson.get('lang') or '')
    if sLang not in ('2', '3'):
        sLang = LANG
    sShowName = str(aJson.get('original_title') or '').strip() or _seriesTitle(sName)
    aSeasons = None
    if sLang in ('2', '3') and sShowName:
        aSeasons = _apiRequest(URL_SEASONS % (sLang, quote(_rx(sShowName), safe='')))
    aSeasons = [x for x in aSeasons if isinstance(x, dict) and x.get('_id')] if isinstance(aSeasons, list) else []
    if len(aSeasons) < 2:
        _showEpisodes(sUrl, sName, sThumbnail, aJson)
        return
    aSeasons.sort(key=lambda x: int(x.get('s') or 0))
    total = len(aSeasons)
    for season in aSeasons:
        sSeason = str(season.get('s') or '')
        sSeasonTitle = ' '.join(str(season.get('title', '')).split())
        oGuiElement = cGuiElement('%s %s' % (cConfig().getLocalizedString(30512), sSeason), SITE_IDENTIFIER, 'showEpisodes')
        sSeasonThumb = _thumbnail(season) or sThumbnail
        oGuiElement.setThumbnail(sSeasonThumb)
        if sSeason:
            oGuiElement.setSeason(sSeason)
        oGuiElement.setTVShowTitle(sShowName)
        oGuiElement.setMediaType('season')
        params.setParam('entryUrl', URL_WATCH % str(season['_id']))
        params.setParam('sName', sSeasonTitle or sName)
        params.setParam('sThumbnail', sSeasonThumb)
        cGui().addFolder(oGuiElement, params, True, total)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes():
    params = ParameterHandler()
    _showEpisodes(params.getValue('entryUrl'), params.getValue('sName') or '', params.getValue('sThumbnail') or '')


def _showEpisodes(sUrl, sName, sThumbnail, aJson=None):
    params = ParameterHandler()
    params.setParam('entryUrl', sUrl)
    params.setParam('sName', sName)
    params.setParam('sThumbnail', sThumbnail)
    sShowName = _seriesTitle(sName)
    if aJson is None:
        aJson = _apiRequest(sUrl)
    aStreams = aJson.get('streams') if isinstance(aJson, dict) else None
    if not isinstance(aStreams, list) or not aStreams:
        cGui().showInfo()
        return
    # jede Folge einmal, aufsteigend — die Streams liegen unsortiert und mehrfach je Folge vor
    aEpisodes = sorted(set(int(stream['e']) for stream in aStreams if str(stream.get('e', '')).isdigit()))
    if not aEpisodes:
        cGui().showInfo()
        return
    sSeason = str(aJson.get('s') or '')
    total = len(aEpisodes)
    for iEpisode in aEpisodes:
        # Eine Form auf allen Sites ("S01E05", cParser.episodeLabel); ohne Staffel im JSON bleibt "Folge N"
        oGuiElement = cGuiElement(cParser.episodeLabel(sSeason, iEpisode), SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setThumbnail(sThumbnail)
        if sSeason:
            oGuiElement.setSeason(sSeason)
        oGuiElement.setEpisode(iEpisode)
        if sShowName:
            oGuiElement.setTVShowTitle(sShowName)
        oGuiElement.setMediaType('episode')
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def showHosters():
    hosters = []
    seen = set()
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sEpisode = params.getValue('episode')
    aJson = _apiRequest(sUrl, caching=False)
    aStreams = aJson.get('streams') if isinstance(aJson, dict) else None
    if not isinstance(aStreams, list):
        return hosters
    aLinks, aRepaired = [], []
    for stream in aStreams:
        sLink = str(stream.get('stream', '')).strip()
        if not sLink.startswith('http'):
            continue
        # Folgen: nur die Streams dieser Folge; Streams ohne Folgennummer gehoeren dem Film
        if 'e' in stream and str(stream['e']) != str(sEpisode):
            continue
        # Reparierte Links kommen nach allen anderen dran: steht dieselbe Datei schon heil in der Liste, bleibt deren
        # Eintrag (Adresse und Gesehen-Haken), der reparierte faellt als Dublette weg
        sFixed = _RE_SLASHES.sub(r'\1/', sLink, count=1)
        (aRepaired if sFixed != sLink else aLinks).append((sFixed, stream))
    for sLink, stream in aLinks + aRepaired:
        # Geprueft wird die ADRESSE, nicht ein Namensfetzen: nur was ResolveURL
        # tatsaechlich kennt, kommt in die Liste (Kurzlinks und fremde Hosts nicht)
        isBlocked, sHostName = cConfig().isBlockedHoster(sLink)
        if isBlocked:
            continue
        # Dieselbe Datei nur einmal, der erste Eintrag gewinnt (_streamKey) — sonst probiert der Auto-Modus eine
        # tote Datei so oft, wie die API sie listet.
        sKey = _streamKey(sLink)
        if sKey in seen:
            continue
        seen.add(sKey)
        sName = sHostName.split('.')[0]
        sQuality = _getQuality(str(stream.get('release', '')).strip())
        if sQuality:
            sName += ' [%s]' % sQuality
        hosters.append({'link': sLink, 'name': sName})
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sKey = 'xstream.%s.lastSearchText' % SITE_IDENTIFIER
    sSearchText = win.getProperty(sKey)
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText:
            return
        win.setProperty(sKey, sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _search(oGui, sSearchText):
    # Titelsuche der API mit Blaettern, Filme und Serien gemischt wie auf der Seite; kein eigener Titelfilter (die
    # Schnittstelle sucht selbst im Titel). Der Begriff steht fertig kodiert in der Adresse (_keyword).
    showEntries(URL_SEARCH % (LANG, _keyword(sSearchText), 1), oGui, sSearchText)
