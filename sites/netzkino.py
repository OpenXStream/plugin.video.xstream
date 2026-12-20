# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!
# Browse und Suche ueber das JSON der Seite (__NEXT_DATA__, Suche ueber die simplecache-API), Serien ueber das
# GraphQL-Backend: das __NEXT_DATA__ der Serien-Detailseite fuehrt keine Quelle. GraphQL (POST) wird nie gecacht.


import json
import re
import time

import xbmcgui
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'netzkino'
SITE_NAME = 'NetzKino'
SITE_ICON = 'netzkino.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'netzkino.de')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN + '/'
# Frontpage (featured Filme der Startseite)
URL_FRONTPAGE = URL_MAIN
# Kategorie-Listing nach Slug (Neu, Highlights, einzelne Genres ...)
URL_CATEGORY = URL_MAIN + 'kategorie/%s'
# Genre-Übersicht (liefert die einzelnen Genre-Kategorien)
URL_GENRE = URL_MAIN + 'genre'
# Serien-Seite (Reihen nur mit Serien)
URL_SERIES = URL_MAIN + 'serien'
# Film-Detailseite nach Slug (liefert MovieDetails mit videoSource.pmdUrl)
URL_DETAIL = URL_MAIN + 'details/%s'
# Suche über die simplecache-API (liefert custom_fields mit Stream)
URL_SEARCH = 'https://api.netzkino.de.simplecache.net/capi-2.0a/search?q=%s&d=www&l=de-DE'
# Stream-Host (pmdUrl wird angehängt)
URL_STREAM = 'https://pmd.netzkino-seite.netzkino.de/'
# GraphQL-Backend der Seite, NUR fuer Serien: das __NEXT_DATA__ der Serien-Detailseite liefert Staffeln, aber
# keine Episoden mit Stream-Pfad (videoSource leer); hier kommen Episodentitel und pmdUrl in EINER Abfrage je Serie.
URL_GRAPHQL = 'https://data.netzkino.de/netzkino/graphql'


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.netzkino.lastSearchText')
    # Startseite (die Kategorie-Reihen der Seite)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30881), SITE_IDENTIFIER, 'showStart'))  # Startseite
    # Serien (alle Serien der Serien-Seite in einer Liste)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showSeries'))  # Serien
    # Genres (dynamisch)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenres'))  # Genre (Hausstring wie alle Sites)
    # Suche
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))
    cGui().setEndOfDirectory()


def showStart():
    # Startseite: listet die Kategorie-Reihen der Frontpage (Neu, Highlights, Actionfilme ...)
    oGui = cGui()
    params = ParameterHandler()
    oNext = _getNextData(URL_FRONTPAGE)
    data = _findQuery(oNext, 'AllContent') if oNext else None
    nodes = []
    if data:
        try:
            nodes = data['parentCategory']['subcategories']['nodes']
        except (KeyError, TypeError):
            nodes = []
    if not nodes:
        oGui.showInfo()
        return
    for cat in nodes:
        sTitle = str(cat.get('title') or '')
        sSlug = cat.get('slug') or ''
        if not sTitle or not sSlug:
            continue
        params.setParam('sUrl', URL_CATEGORY % sSlug)
        oGui.addFolder(cGuiElement(sTitle, SITE_IDENTIFIER, 'showEntries'), params)
    oGui.setEndOfDirectory()


def _getNextData(sUrl, sGui=False, caching=True):
    # Holt das __NEXT_DATA__-JSON einer Seite als dict (oder None); caching=False fuer die Hosterliste (immer frisch).
    # Die Adresse wird hier am Abruf kodiert: Slugs tragen Nicht-ASCII ("Teenie-Komödien-frontpage"), der
    # ParameterHandler liefert sie roh, und http.client scheitert sonst an request.encode('ascii').
    sUrl = cParser.urlEncode(sUrl, "%:/?#[]@!$&'()*+,;=~")  # nur Nicht-ASCII kodieren, %XX/Struktur unberührt
    oRequest = cRequestHandler(sUrl, caching=caching, ignoreErrors=(sGui is not False))
    sHtmlContent = oRequest.request()
    isMatch, sJson = cParser.parseSingleResult(sHtmlContent, r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>')
    if not isMatch:
        return None
    try:
        return json.loads(sJson)
    except ValueError:
        return None


def _findQuery(oNext, sQueryName):
    # Sucht in __dehydratedState.queries nach der ersten Query mit passendem Namen und gibt deren state.data.data zurück.
    try:
        queries = oNext['props']['__dehydratedState']['queries']
    except (KeyError, TypeError):
        return None
    for q in queries:
        key = q.get('queryKey') or []
        if key and key[0] == sQueryName:
            try:
                return q['state']['data']['data']
            except (KeyError, TypeError):
                return None
    return None


def _getMovieNodes(oNext):
    # Liefert die Film-Nodes einer Seite, egal ob Frontpage (AllContent.featured.content)
    # oder Kategorie (CategoryDataBySlug.category.content).
    data = _findQuery(oNext, 'CategoryDataBySlug')
    if data:
        try:
            return data['category']['content']['nodes']
        except (KeyError, TypeError):
            pass
    data = _findQuery(oNext, 'AllContent')
    if data:
        try:
            return data['featured']['content']['nodes']
        except (KeyError, TypeError):
            pass
    return []


def _getSubcategoryNodes(oNext):
    # Unterkategorien einer Kategorie-Seite, beide Query-Formen: CategoryDataBySlug (Kategorie-Seiten) unter
    # category.subcategories, AllContent (Frontpage/Genre) unter parentCategory.subcategories.
    data = _findQuery(oNext, 'CategoryDataBySlug')
    if data:
        try:
            nodes = data['category']['subcategories']['nodes']
            if nodes:
                return nodes
        except (KeyError, TypeError):
            pass
    data = _findQuery(oNext, 'AllContent')
    if data:
        try:
            return data['parentCategory']['subcategories']['nodes']
        except (KeyError, TypeError):
            pass
    return []


def _artUrl(sUrl):
    # Bild-Adressen der API tragen den Dateinamen roh, auch mit Leerzeichen — Kodi laedt so eine Adresse nicht
    # (libcurl lehnt sie ab), kodiert schon. Reservierte Zeichen und '%' bleiben stehen (wie beim Stream-Pfad unten),
    # eine kodierte Adresse wird also nicht doppelt kodiert.
    return cParser.urlEncode(sUrl, safe=":/?#[]@!$&'()*+,;=%~|") if sUrl else sUrl


def _imageUrl(oMovie, *keys):
    # Gibt die masterUrl des ersten vorhandenen Bild-Feldes zurück (kodiert, siehe _artUrl).
    for k in keys:
        img = oMovie.get(k)
        if isinstance(img, dict) and img.get('masterUrl'):
            return _artUrl(img['masterUrl'])
    return ''


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl:
        entryUrl = params.getValue('sUrl')
    oNext = _getNextData(entryUrl, sGui)
    if not oNext:
        if not sGui: oGui.showInfo()
        return
    nodes = _getMovieNodes(oNext)
    # Die Unterbereiche einer Kategorie (Dokus: History, Wissen …) kommen IMMER als Ordner vor die Filme: sie sind
    # KEINE Teilmenge der Kategorieliste und fuehren viele Titel, die nirgends sonst stehen. Nur die Genre-Kategorien
    # haben Unterbereiche (eine Ebene). Bei der Suche (sGui/sSearchText) keine Ordner.
    subs = [] if (sGui or sSearchText) else _getSubcategoryNodes(oNext)
    if not nodes and not subs:
        if not sGui: oGui.showInfo()
        return
    for cat in subs:
        sTitle = str(cat.get('title') or '')
        sSlug = cat.get('slug') or ''
        if not sTitle or not sSlug:
            continue
        # frischer Handler je Ordner, sonst erben die Filme darunter sUrl/sMode
        subParams = ParameterHandler()
        subParams.setParam('sUrl', URL_CATEGORY % sSlug)
        subParams.setParam('sMode', 'category')
        oGui.addFolder(cGuiElement(sTitle, SITE_IDENTIFIER, 'showEntries'), subParams)

    total = len(nodes)
    for node in nodes:
        try:
            movie = node.get('contentMovie')
            if not movie:
                # Serien-Knoten: eigene Ebene ueber das GraphQL-Backend (Staffeln/Episoden)
                _addSeriesFolder(oGui, node, sSearchText, total)
                continue
            sSlug = movie.get('slug') or ''
            if not sSlug:
                continue  # ohne Slug keine Detailseite abrufbar
            sTitle = str(movie.get('title') or '')
            if sSearchText and not cParser.searchTitle(sSearchText, sTitle):
                continue
            oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showHosters')
            oGuiElement.setMediaType('movie')
            sThumb = _imageUrl(movie, 'coverImage', 'widescreenImage', 'headerImage')
            if sThumb:
                oGuiElement.setThumbnail(sThumb)
            sFanart = _imageUrl(movie, 'widescreenImage', 'headerImage', 'coverImage')
            if sFanart:
                oGuiElement.setFanart(sFanart)
            if movie.get('longSynopsis') or movie.get('shortSynopsis'):
                oGuiElement.setDescription(str(movie.get('longSynopsis') or movie.get('shortSynopsis')))
            if movie.get('productionYear'):
                oGuiElement.setYear(str(movie.get('productionYear')))
            # Slug an showHosters -> dort wird die Detailseite fuer die pmdUrl geladen
            params.setParam('sSlug', sSlug)
            params.setParam('mediaType', 'movie')
            oGui.addFolder(oGuiElement, params, False, total)
        except Exception:
            continue

    if not sGui:
        if nodes:
            oGui.setView('movies')
        oGui.setEndOfDirectory()


def showGenres():
    oGui = cGui()
    params = ParameterHandler()
    oNext = _getNextData(URL_GENRE)
    data = _findQuery(oNext, 'AllContent') if oNext else None
    nodes = []
    if data:
        try:
            nodes = data['parentCategory']['subcategories']['nodes']
        except (KeyError, TypeError):
            nodes = []
    if not nodes:
        oGui.showInfo()
        return
    for cat in nodes:
        sTitle = str(cat.get('title') or '')
        sSlug = cat.get('slug') or ''
        if not sTitle or not sSlug:
            continue
        params.setParam('sUrl', URL_CATEGORY % sSlug)
        params.setParam('sMode', 'category')
        oGui.addFolder(cGuiElement(sTitle, SITE_IDENTIFIER, 'showEntries'), params)
    oGui.setEndOfDirectory()


def showSeries():
    # Die Serien-Seite verteilt ihre Serien auf wenige kurze Reihen: hier alle in einer Liste, in der Reihenfolge der
    # Seite und je Serie einmal, als Ordner wie in den Kategorien (gleiche Adresse bis zur Folge).
    oGui = cGui()
    oNext = _getNextData(URL_SERIES)
    nodes, seen = [], set()
    for cat in (_getSubcategoryNodes(oNext) if oNext else []):
        for node in (((cat or {}).get('content') or {}).get('nodes') or []):
            sSlug = ((node or {}).get('contentSeries') or {}).get('slug')
            if sSlug and sSlug not in seen:
                seen.add(sSlug)
                nodes.append(node)
    if not nodes:
        oGui.showInfo()
        return
    for node in nodes:
        _addSeriesFolder(oGui, node, False, len(nodes))
    oGui.setView('tvshows')
    oGui.setEndOfDirectory()


def _addSeriesFolder(oGui, node, sSearchText, total):
    # Legt fuer einen contentSeries-Knoten einen Ordner an, der in die Staffelauswahl fuehrt.
    series = node.get('contentSeries') or {}
    sSlug = series.get('slug') or ''
    sTitle = str(series.get('title') or '')
    if not sSlug or not sTitle:
        return
    if sSearchText and not cParser.searchTitle(sSearchText, sTitle):
        return
    params = ParameterHandler()
    oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showSeasons')
    oGuiElement.setMediaType('tvshow')
    sThumb = _imageUrl(series, 'coverImage', 'widescreenImage', 'headerImage24By9')
    if sThumb:
        oGuiElement.setThumbnail(sThumb)
    sFanart = _imageUrl(series, 'widescreenImage', 'headerImage24By9', 'coverImage')
    if sFanart:
        oGuiElement.setFanart(sFanart)
    if series.get('longSynopsis') or series.get('shortSynopsis'):
        oGuiElement.setDescription(str(series.get('longSynopsis') or series.get('shortSynopsis')))
    if series.get('productionYear'):
        oGuiElement.setYear(str(series.get('productionYear')))
    params.setParam('sSlug', sSlug)
    params.setParam('TVShowTitle', sTitle)
    if sThumb:
        params.setParam('sThumbnail', sThumb)
    oGui.addFolder(oGuiElement, params, True, total)


def _graphql(sQuery):
    # Fragt das GraphQL-Backend ab, Rueckgabe der 'data'-Teil (oder None). POST mit JSON-Body: der Handler liest
    # bei POST nur data (addParameters waere wirkungslos), und ohne Content-Type-Header schickt er form-urlencoded
    # und die Gegenstelle antwortet mit einem Parse-Fehler.
    oRequest = cRequestHandler(URL_GRAPHQL, caching=False, method='POST',
                               data=json.dumps({'query': sQuery}))
    oRequest.addHeaderEntry('Content-Type', 'application/json')
    sResponse = oRequest.request()
    if not sResponse:
        return None
    try:
        jResponse = json.loads(sResponse)
    except ValueError:
        logger.info('[%s] GraphQL: Antwort ist kein JSON.' % SITE_NAME)
        return None
    if jResponse.get('errors'):
        logger.info('[%s] GraphQL meldet Fehler: %s' % (SITE_NAME, jResponse['errors']))
    return jResponse.get('data')


def _seasonNumber(season, iIndex):
    # seasonInSeries kommt haeufig als null (bei mehrstaffligen Serien durchgehend), ohne Nummer kollidieren die
    # Folgennummern. Deshalb der Reihe nach: gemeldete Nummer -> Zahl aus dem Staffeltitel -> Position in der Liste.
    iSeason = season.get('seasonInSeries')
    if iSeason:
        return int(iSeason)
    isMatch, sNumber = cParser.parseSingleResult(str(season.get('title') or ''), r'(?:Staffel|Season)\s*(\d+)')
    if isMatch:
        return int(sNumber)
    return iIndex + 1


def _getSeriesEpisodes(sSlug):
    # Liefert alle Episoden einer Serie als flache Liste, sortiert nach Staffel und
    # Folge. Eine Abfrage je Serie — Staffeln und Episoden kommen zusammen zurueck.
    sQuery = ('{allCmsSeries(condition:{slug:"%s"}){nodes{title '
              'cmsSeasonsBySeriesId{nodes{seasonInSeries title '
              'cmsEpisodesBySeasonId{nodes{title episodeInSeason hasVideoSource '
              'videoSource{pmdUrl}}}}}}}}' % sSlug.replace('"', ''))
    data = _graphql(sQuery)
    if not data:
        return []
    try:
        seriesNodes = data['allCmsSeries']['nodes']
    except (KeyError, TypeError):
        return []
    episodes = []
    for series in seriesNodes:
        seasonNodes = (series.get('cmsSeasonsBySeriesId') or {}).get('nodes') or []
        for iIndex, season in enumerate(seasonNodes):
            iSeason = _seasonNumber(season, iIndex)
            for episode in ((season.get('cmsEpisodesBySeasonId') or {}).get('nodes') or []):
                sPmd = ((episode.get('videoSource') or {}).get('pmdUrl') or '').strip()
                if not sPmd:
                    continue  # ohne Stream-Pfad nicht abspielbar -> nicht anzeigen
                episodes.append({
                    'season': int(iSeason) if iSeason else 0,
                    'episode': int(episode.get('episodeInSeason') or 0),
                    'title': str(episode.get('title') or ''),
                    'pmdUrl': sPmd,
                })
    episodes.sort(key=lambda e: (e['season'], e['episode']))
    return episodes


def showSeasons():
    # Staffelauswahl einer Serie. Bei nur einer Staffel wird die Ebene uebersprungen
    # und direkt die Folgenliste gezeigt — die Episoden liegen ohnehin schon vor.
    oGui = cGui()
    params = ParameterHandler()
    sSlug = params.getValue('sSlug')
    if not sSlug:
        oGui.showInfo()
        return
    episodes = _getSeriesEpisodes(sSlug)
    if not episodes:
        oGui.showInfo()
        return
    seasons = sorted(set(e['season'] for e in episodes))
    if len(seasons) == 1:
        _listEpisodes(oGui, episodes, params)
        oGui.setView('episodes')
        oGui.setEndOfDirectory()
        return
    sName = params.getValue('TVShowTitle') or ''
    sThumbnail = params.getValue('sThumbnail') or ''
    total = len(seasons)
    for iSeason in seasons:
        oGuiElement = cGuiElement('%s %d' % (cConfig().getLocalizedString(30512), iSeason),
                                  SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setMediaType('season')
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if sName:
            oGuiElement.setTVShowTitle(sName)
        oGuiElement.setSeason(iSeason)
        p = ParameterHandler()
        p.setParam('sSlug', sSlug)
        p.setParam('season', iSeason)
        if sName:
            p.setParam('TVShowTitle', sName)
        if sThumbnail:
            p.setParam('sThumbnail', sThumbnail)
        oGui.addFolder(oGuiElement, p, True, total)
    oGui.setView('seasons')
    oGui.setEndOfDirectory()


def showEpisodes():
    # Folgen einer einzelnen Staffel.
    oGui = cGui()
    params = ParameterHandler()
    sSlug = params.getValue('sSlug')
    sSeason = params.getValue('season')
    if not sSlug:
        oGui.showInfo()
        return
    episodes = _getSeriesEpisodes(sSlug)
    if sSeason:
        episodes = [e for e in episodes if str(e['season']) == str(sSeason)]
    if not episodes:
        oGui.showInfo()
        return
    _listEpisodes(oGui, episodes, params)
    oGui.setView('episodes')
    oGui.setEndOfDirectory()


def _listEpisodes(oGui, episodes, params):
    # Gemeinsame Ausgabe fuer beide Wege (uebersprungene Staffelebene und Staffelordner).
    sName = params.getValue('TVShowTitle') or ''
    sThumbnail = params.getValue('sThumbnail') or ''
    total = len(episodes)
    for e in episodes:
        # Eine Form auf allen Sites ("S01E01 - <Titel der Seite>", cParser.episodeLabel); Folge 0 heisst
        # unbekannt (episodeInSeason fehlte) — dann bleibt der Titel der Seite allein
        sLabel = cParser.episodeLabel(e['season'], e['episode'], e['title']) if e['episode'] else e['title']
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setMediaType('episode')
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if sName:
            oGuiElement.setTVShowTitle(sName)
        if e['season']:
            oGuiElement.setSeason(e['season'])
        if e['episode']:
            oGuiElement.setEpisode(e['episode'])
        p = ParameterHandler()
        # Stream-Pfad direkt mitgeben: showHosters hat dafuer bereits den entryUrl-Zweig.
        # pmdUrl bringt die Dateiendung mit, Pfade koennen Leerzeichen enthalten -> kodieren,
        # / behalten.
        p.setParam('entryUrl', URL_STREAM + cParser.urlEncode(e['pmdUrl'], safe='/'))
        p.setParam('mediaType', 'episode')
        if sName:
            p.setParam('TVShowTitle', sName)
        oGui.addFolder(oGuiElement, p, False, total)


def showHosters():
    hosters = []
    params = ParameterHandler()
    sSlug = params.getValue('sSlug')
    # Direkter Stream (z.B. aus der Suche) hat Vorrang
    sDirect = params.getValue('entryUrl')
    if sDirect:
        for sUrl in sDirect.split('#'):
            if not sUrl:
                continue
            sName = 'Netzkino' if 'netzkino' in sUrl else 'Youtube'
            hosters.append({'link': sUrl, 'name': sName, 'resolveable': True})
        if hosters:
            hosters.append('getHosterUrl')
        return hosters
    # Sonst: Detailseite per Slug laden und pmdUrl ziehen
    if sSlug:
        oNext = _getNextData(URL_DETAIL % sSlug, caching=False)
        data = _findQuery(oNext, 'MovieDetails') if oNext else None
        if data:
            movie = data.get('movie') or {}
            vs = movie.get('videoSource') or {}
            pmdUrl = vs.get('pmdUrl') or ''
            if pmdUrl:
                # Next.js-pmdUrl enthaelt bereits die Dateiendung -> direkt anhaengen
                # Pfad kann Leerzeichen enthalten (z.B. "OneGate Media/...") -> kodieren, / behalten
                hosters.append({'link': URL_STREAM + cParser.urlEncode(pmdUrl, safe='/'), 'name': 'Netzkino', 'resolveable': True})
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': True}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.netzkino.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30287))
        if not sSearchText:
            return
        win.setProperty('xstream.netzkino.lastSearchText', sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _titleKey(sTitle):
    """Vergleichsschluessel zum Entdoppeln zwischen capi und GraphQL: beide schreiben denselben Film leicht anders
    (Bindestriche, Gross-/Kleinschreibung, Sonderzeichen), deshalb nur Buchstaben und Ziffern.
    """
    return re.sub(r'[^0-9a-z]+', '', (sTitle or '').lower())


# Pause vor jedem Nachholversuch: gibt einem Rate-Limit Luft. Laenger kostet
# nur im Fehlerfall — im Normalfall laeuft keine einzige Pause.
RETRY_PAUSE = 0.6


def _graphqlSearch(sSearchText, iLimit=50):
    """Filme und Serien ueber das GraphQL-Backend suchen, beides in EINER Abfrage: (Filme, Serien). Ergaenzung zur
    capi-Suche, die eigene Katalogtitel und Serien nicht findet. Sucht nur im TITEL, deshalb kommt sie dazu statt zu
    ersetzen (die capi durchsucht auch Beschreibungen).
    """
    if not sSearchText:
        return [], []
    # Der GraphQL-Weg ist eine ERGAENZUNG: faellt er aus — egal wie —, zeigt die capi-Suche trotzdem ihre
    # Treffer; ohne dieses Netz risse eine Exception hier die ganze Suchliste mit.
    try:
        sSafe = str(sSearchText).replace('\\', '').replace('"', '')
        # Serien mit denselben Feldern wie contentSeries in den Listen (_addSeriesFolder): gleiche Adresse
        sQuery = ('{allCmsMovies(filter:{title:{includesInsensitive:"%s"}} first:%d)'
                  '{nodes{title slug productionYear coverImage{masterUrl}}}'
                  ' allCmsSeries(filter:{title:{includesInsensitive:"%s"}} first:%d)'
                  '{nodes{title slug productionYear longSynopsis shortSynopsis coverImage{masterUrl}'
                  ' widescreenImage{masterUrl} headerImage24By9{masterUrl}}}}'
                  % (sSafe, iLimit, sSafe, iLimit))
        jData = _graphql(sQuery)
        if not jData:
            # Bei einem Aussetzer fiele der Arm STILL aus (die Suche zeigte nur die
            # capi-Treffer): einmal mit Pause nachfassen.
            time.sleep(RETRY_PAUSE)
            jData = _graphql(sQuery)
            if not jData:
                logger.info('searchRetry %s: GraphQL-Arm nicht erreichbar, Suche zeigt nur capi-Treffer' % SITE_NAME)
                return [], []
            logger.info('searchRetry %s: GraphQL-Arm nachgeholt' % SITE_NAME)
        return ((jData.get('allCmsMovies') or {}).get('nodes') or [],
                (jData.get('allCmsSeries') or {}).get('nodes') or [])
    except Exception:
        logger.info('[%s] GraphQL-Suche uebersprungen, capi-Treffer bleiben.' % SITE_NAME)
        return [], []


def _search(oGui, sSearchText):
    _showSearchEntries(URL_SEARCH % cParser.quotePlus(sSearchText), oGui, sSearchText)


def _showSearchEntries(entryUrl, sGui=False, sSearchText=False):
    # Suche läuft über die simplecache-API (anderes JSON-Format als die Website).
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    oRequest = cRequestHandler(entryUrl, ignoreErrors=(sGui is not False))
    sResponse = oRequest.request()
    aPosts = []
    if sResponse:
        try:
            jSearch = json.loads(sResponse)
            if isinstance(jSearch, dict):
                aPosts = jSearch.get('posts') or []
        except ValueError:
            aPosts = []

    # Keiner der beiden Wege ist vollstaendig: die capi-Suche liefert eigene Katalogtitel nicht ("Crypto"), findet
    # dafuer in Beschreibungen mehr; das GraphQL-Backend findet die Titel. Deshalb werden BEIDE abgefragt und
    # zusammengefuehrt.
    aExtra, aSeries = _graphqlSearch(sSearchText) if sSearchText else ([], [])
    # Die Titel der Seite tragen beide Formen des Apostrophs, und beide Wege nehmen ihn zeichengenau. Die
    # zweite Form fragt nur der GraphQL-Weg (die capi antwortet auf einen typografischen Apostroph nicht, nur
    # Timeouts); Doppelte faengt der Titelabgleich unten.
    for sForm in (cParser.apostropheForms(sSearchText)[1:] if sSearchText else []):
        aMehrFilme, aMehrSerien = _graphqlSearch(sForm)
        aExtra = aExtra + aMehrFilme
        aSeries = aSeries + aMehrSerien

    if not aPosts and not aExtra and not aSeries:
        if not sGui: oGui.showInfo()
        return

    total = len(aPosts) + len(aExtra) + len(aSeries)
    # Serien als Ordner wie in den Listen (gleiche Adresse, gleicher Haken bis zur Folge), je Slug einmal
    seenSeries = set()
    for series in aSeries:
        sSlug = str(series.get('slug') or '')
        if sSlug and sSlug not in seenSeries:
            seenSeries.add(sSlug)
            _addSeriesFolder(oGui, {'contentSeries': series}, sSearchText, total)
    seen = set()
    # Titeltreffer zuerst und in der Form der Listen (Slug, Cover und Jahr der Datenbank): derselbe Film traegt so in
    # Suche und Liste dieselbe Adresse (Kodi fuehrt den Gesehen-Haken je Adresse). Die capi-Treffer, auch aus
    # Beschreibungen, kommen nur fuer Titel dazu, die der GraphQL-Weg nicht kennt.
    for m in aExtra:
        try:
            sTitle = str(m.get('title') or '')
            sSlug = str(m.get('slug') or '')
            if not sTitle or not sSlug or _titleKey(sTitle) in seen:
                continue
            seen.add(_titleKey(sTitle))
            if sSlug in seenSeries:
                # die Datenbank fuehrt jede Serie auch als Film mit demselben Slug, ohne Stream
                continue
            oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showHosters')
            oGuiElement.setMediaType('movie')
            oCover = m.get('coverImage') or {}
            if oCover.get('masterUrl'):
                oGuiElement.setThumbnail(_artUrl(str(oCover['masterUrl'])))
            if m.get('productionYear'):
                oGuiElement.setYear(str(m['productionYear']))
            oParams = ParameterHandler()
            oParams.setParam('sSlug', sSlug)
            oParams.setParam('mediaType', 'movie')
            oGui.addFolder(oGuiElement, oParams, False, total)
        except Exception:
            continue

    for item in aPosts:
        try:
            sTitle = str(item['title'])
            if _titleKey(sTitle) in seen:
                continue
            cf = item.get('custom_fields') or {}
            sStreaming = ''
            if cf.get('Streaming') and cf['Streaming'][0]:
                sStreaming = cf['Streaming'][0]
            sYoutube = ''
            if cf.get('Youtube_Delivery_Id') and cf['Youtube_Delivery_Id'][0]:
                sYoutube = cf['Youtube_Delivery_Id'][0]
            if not sStreaming and not sYoutube:
                continue
            oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showHosters')
            oGuiElement.setMediaType('movie')
            if item.get('thumbnail'):
                oGuiElement.setThumbnail(_artUrl(str(item['thumbnail'])))
            if item.get('content'):
                oGuiElement.setDescription(str(item['content']))
            if cf.get('featured_img_all') and cf['featured_img_all'][0]:
                oGuiElement.setFanart(_artUrl(str(cf['featured_img_all'][0])))
            if cf.get('Jahr') and cf['Jahr'][0]:
                oGuiElement.setYear(str(cf['Jahr'][0]))
            if cf.get('Adaptives_Streaming') and cf['Adaptives_Streaming'][0]:
                oGuiElement.setQuality(str(cf['Adaptives_Streaming'][0]))
            urls = ''
            if sStreaming:
                # Alte API liefert pmdUrl OHNE .mp4 -> hier anhängen
                # Pfad kann Leerzeichen enthalten -> kodieren, / behalten, .mp4 danach
                urls += URL_STREAM + cParser.urlEncode(sStreaming, safe='/') + '.mp4'
            if sYoutube:
                urls += ('#' if urls else '') + 'plugin://plugin.video.youtube/play/?video_id=%s' % sYoutube
            params.setParam('entryUrl', urls)
            params.setParam('mediaType', 'movie')
            oGui.addFolder(oGuiElement, params, False, total)
            seen.add(_titleKey(sTitle))
        except Exception:
            continue

    if not sGui:
        oGui.setView('movies')
        oGui.setEndOfDirectory()
