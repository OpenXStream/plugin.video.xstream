# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!
# Seite vollständig mit JSON erstellt


import json
import re
import xbmcgui
import time
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'moflix-stream'
SITE_NAME = 'Moflix-Stream'
SITE_ICON = 'moflix-stream.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'moflix-stream.xyz')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN + '/'
# Suche: zuerst die Suchseite (Treffer serverseitig als JSON in `window.bootstrapData`, Loader `searchPage`, Deckel 20),
# ergaenzt um die Kanal-Abfrage; die Such-Endpunkte der API und zeitweise auch die Suchseite liegen hinter einer
# Cloudflare-Pruefung, die Listen-Endpunkte nicht — dann sucht die Kanal-Abfrage allein (_mergeTitleSearch)
URL_SEARCH = URL_MAIN + 'search/%s'
_RE_BOOTSTRAP = re.compile(r'bootstrapData\s*=\s*(\{.*?\})\s*;?\s*</script>', re.S)
# paginate=lengthAware statt simple: dann nennt die Antwort `total` (mit simple null), daraus wird die Seitenlage
# am Weiter-Eintrag — bei gleicher Antwortzeit und gleichem Inhalt.
URL_VALUE = URL_MAIN + 'api/v1/channel/%s?channelType=channel&restriction=&paginate=lengthAware'
# Die Kanal-API liefert hoechstens 100 Seiten (ab Seite 101 wieder Seite 100, mit next_page 101)
MAX_PAGES = 100
# Kanaele der Startseite, die das Menue selbst fuehrt (load) — Genre und Kollektionen lassen sie aus
MENU_CHANNELS = ('now-playing', 'movies', 'top-rated-movies', 'top-10-movies-serien', 'trending-tv', 'series')
URL_HOSTER = URL_MAIN + 'api/v1/titles/%s?load=images,genres,productionCountries,keywords,videos,primaryVideo,seasons,compactCredits'


def load():
    logger.info("Load %s" % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.moflix-stream.lastSearchText')
    params = ParameterHandler()
    params.setParam('page', (1))
    params.setParam('sUrl', URL_VALUE % 'now-playing')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30500), SITE_IDENTIFIER, 'showEntries'), params)  # Neu auf der Seite
    # Menue nach filmpalast-Vorbild: Filme und Serien als Untermenues, dazwischen die gemischte
    # Rangliste „Top 10" (Kanal top-10-movies-serien), Suche zuletzt.
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showMoviesMenu'))  # Filme (Untermenue)
    params.setParam('sUrl', URL_VALUE % 'top-10-movies-serien')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30883), SITE_IDENTIFIER, 'showEntries'), params)  # Top 10
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showSeriesMenu'))  # Serien (Untermenue)
    # Die Genre-Reihen tragen Filme und Serien, deshalb im Hauptmenue; Kollektionen sind Filmreihen im Filme-Untermenue
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenres'))  # Genre
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'), params)  # Search
    cGui().setEndOfDirectory()


def showMoviesMenu():
    """Untermenue Filme: Alle Filme (Kanal movies), Top Filme (top-rated-movies) und die
    Kollektionen (Filmreihen der Seite und reine Film-Reihen der Startseite)."""
    params = ParameterHandler()
    params.setParam('page', 1)
    params.setParam('sUrl', URL_VALUE % 'movies')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30542), SITE_IDENTIFIER, 'showEntries'), params)  # Alle Filme
    params.setParam('sUrl', URL_VALUE % 'top-rated-movies')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30509), SITE_IDENTIFIER, 'showEntries'), params)  # Top Filme
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30543), SITE_IDENTIFIER, 'showCollections'), params)  # Kollektionen
    cGui().setEndOfDirectory()


def showSeriesMenu():
    """Untermenue Serien: Neue Serien (trending-tv, „Freshly added series“ der Seite —
    zuletzt eingestellte Serien) und Alle Serien (Kanal series)."""
    params = ParameterHandler()
    params.setParam('page', 1)
    # Neuzugang zuerst, dann die Gesamtliste (neue Serien oben, wie Neu vor Filme im Hauptmenue)
    params.setParam('sUrl', URL_VALUE % 'trending-tv')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30884), SITE_IDENTIFIER, 'showEntries'), params)  # Neue Serien
    params.setParam('sUrl', URL_VALUE % 'series')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30518), SITE_IDENTIFIER, 'showEntries'), params)  # Alle Serien
    cGui().setEndOfDirectory()


def _homeChannels():
    """Reihen der Startseite (API-Kanal homepage) als (Name, Slug, contentModel) in Seitenreihenfolge: Grid-Kanaele ohne
    News, ohne die Auto-Methoden der Seite (Top 10, Releasing soon) und ohne die Kanaele des Menues (MENU_CHANNELS).
    Namen sind die der Seite — eine feste Liste veraltet.
    """
    oRequest = cRequestHandler(URL_VALUE % 'homepage')
    oRequest.addHeaderEntry('Referer', URL_MAIN)
    jHome = oRequest.requestJson()
    aChannels = ((jHome or {}).get('channel') or {}).get('content', {}).get('data') or []
    aRows = []
    for jChannel in aChannels:
        jConfig = jChannel.get('config') or {}
        if jConfig.get('layout') != 'grid' or jConfig.get('contentModel') == 'newsArticle':
            continue
        if jConfig.get('autoUpdateMethod') in ('moflixTop10', 'upcoming') or jChannel.get('slug') in MENU_CHANNELS:
            continue
        sName = (jChannel.get('name') or '').strip()
        sSlug = jChannel.get('slug') or ''
        if sName and sSlug:
            aRows.append((sName, sSlug, jConfig.get('contentModel') or ''))
    return aRows


def _addChannels(oGui, aChannels):
    """Je Kanal (Name, Slug) ein Ordner auf seine Liste"""
    params = ParameterHandler()
    params.setParam('page', 1)
    for sName, sSlug in aChannels:
        params.setParam('sUrl', URL_VALUE % sSlug)
        oGui.addFolder(cGuiElement(sName, SITE_IDENTIFIER, 'showEntries'), params)
    oGui.setEndOfDirectory()


def showGenres():
    """Genre: die Reihen der Startseite mit Filmen und Serien (contentModel title) in der Reihenfolge der Seite —
    reine Film-Reihen stehen unter Kollektionen."""
    oGui = cGui()
    aGenres = [(sName, sSlug) for sName, sSlug, sModel in _homeChannels() if sModel != 'movie']
    if not aGenres:
        oGui.showInfo()
        return
    _addChannels(oGui, aGenres)


def showCollections():
    """Kollektionen: die Filmreihen der Seite (API-Kanal kollektionen, auf der Seite /kollektionen) und die reinen
    Film-Reihen der Startseite (contentModel movie), A-Z."""
    oGui = cGui()
    oRequest = cRequestHandler(URL_VALUE % 'kollektionen')
    oRequest.addHeaderEntry('Referer', URL_MAIN)
    jColl = oRequest.requestJson()
    aCollections = [((jChannel.get('name') or '').strip(), jChannel.get('slug') or '')
                    for jChannel in ((jColl or {}).get('channel') or {}).get('content', {}).get('data') or []]
    aCollections += [(sName, sSlug) for sName, sSlug, sModel in _homeChannels() if sModel == 'movie']
    aSeen, aUnique = set(), []
    for sName, sSlug in aCollections:
        if sName and sSlug and sSlug not in aSeen:
            aSeen.add(sSlug)
            aUnique.append((sName, sSlug))
    if not aUnique:
        oGui.showInfo()
        return
    _addChannels(oGui, sorted(aUnique, key=lambda x: x[0].lower()))


def _handlerWasSilent(oRequest):
    """Hat der requestHandler zu diesem Fehlfall selbst schon etwas gesagt (Timeout, Cloudflare/DDoS, URL-Fehler,
    4xx/5xx, Transportfehler ohne Status)? Dann keine zweite Meldung. Stumm bleibt er nur, wenn die Antwort technisch
    in Ordnung war (2xx/3xx), aber kein brauchbares JSON trug (Fehlerseite als HTTP 200) — dann meldet der Aufrufer.
    """
    try:
        iStatus = int(oRequest.getStatus())
    except (TypeError, ValueError):
        return False
    return 200 <= iStatus < 400


def showEntries(entryUrl=False, sGui=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl:
        entryUrl = params.getValue('sUrl')
    iPage = int(params.getValue('page'))
    oRequest = cRequestHandler(entryUrl + '&page=' + str(iPage) if iPage > 0 else entryUrl, ignoreErrors=(sGui is not False))
    oRequest.addHeaderEntry('Referer', params.getValue('sUrl'))
    jSearch = oRequest.requestJson()
    if not jSearch:
        if not sGui and _handlerWasSilent(oRequest): oGui.showInfo()
        return
    # Die Kanal-API deckelt bei Seite 100: hoehere Seiten liefern Seite 100 erneut mit next_page 101 (endloser
    # Weiter-Eintrag). Erkennbar nur daran, dass die Antwort eine kleinere Seite nennt als angefragt — dann ist das
    # Ende erreicht, Meldung wie bei jeder Site hinter der letzten Seite.
    jClamp = ((jSearch.get('channel') or {}).get('content') or {}) if isinstance(jSearch, dict) else {}
    if iPage > 0 and jClamp.get('current_page') and int(jClamp['current_page']) < iPage:
        if not sGui:
            oGui.showInfo()
        return
    aResults = jSearch['channel']['content']['data']
    # NICHT sortieren: die Liste kommt seitenweise mit der Ordnung der Seite (config.contentOrder); je Seite
    # alphabetisch zerstoert sie und ist doch nur seitenweise sortiert. Die Suche sortiert (showSearchEntries), dort
    # liegt die ganze Trefferliste auf einmal vor.
    total = len(aResults)
    if len(aResults) == 0:
        if not sGui: oGui.showInfo()
        return
    for i in aResults:
        sId = str(i['id'])
        sName = str(i['name'])
        sYear = str((i.get('release_date') or '').split('-')[0].strip())   # release_date fehlt mitunter oder ist None
        if 'is_series' in i: isTvshow = i['is_series']
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        if sYear:
            oGuiElement.setYear(sYear)
        if 'description' in i and i['description'] != '': 
            oGuiElement.setDescription(str(i['description']))
        if 'poster' in i and i['poster'] != '': 
            oGuiElement.setThumbnail(str(i['poster']))
        if 'backdrop' in i and i['backdrop'] != '': 
            oGuiElement.setFanart(str(i['backdrop']))
        if 'runtime' in i and i['runtime'] != None: 
            oGuiElement.addItemValue('duration', str(i['runtime']))
        if 'rating' in i and i['rating'] != None: 
            oGuiElement.addItemValue('rating', str(i['rating']))
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        params.setParam('entryUrl', URL_HOSTER % sId)
        params.setParam('sThumbnail', i['poster'])
        params.setParam('sName', sName)
        # Jahr an showSeasons weitergeben; ohne Jahr leer (faellt aus der Adresse), sonst bliebe das des Eintrags davor
        params.setParam('sYear', sYear)
        oGui.addFolder(oGuiElement, params, isTvshow, total)
    if not sGui:
        # Weiter-Eintrag nur, wenn die Seite eine Folgeseite meldet (next_page in derselben Antwort, kein Zusatzabruf) und
        # der Deckel der API nicht erreicht ist; sonst landet der Nutzer am Listenende auf „Es wurde kein Eintrag gefunden".
        jContent = jSearch['channel']['content']
        if jContent.get('next_page') and iPage < MAX_PAGES:
            oParams = ParameterHandler()   # frisch: die Werte der Eintraege gehoeren nicht an den Weiter-Eintrag
            oParams.setParam('page', 2 if iPage == 0 else iPage + 1)
            # Seitenlage aus derselben Antwort (current_page, per_page, total), hoechstens MAX_PAGES; fehlt total, bleibt
            # der Eintrag wie immer
            sPageInfo = ''
            try:
                if jContent.get('total') and jContent.get('per_page'):
                    iLast = min(-(-int(jContent['total']) // int(jContent['per_page'])), MAX_PAGES)
                    sPageInfo = cGui.pageInfo(jContent.get('current_page'), iLast)
            except (TypeError, ValueError):
                sPageInfo = ''
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', oParams, sPageInfo)
        oGui.setView('tvshows' if isTvshow else 'movies')
        oGui.setEndOfDirectory()


# Pause vor jedem Nachholversuch: gibt einem Rate-Limit Luft. Laenger kostet
# nur im Fehlerfall — im Normalfall laeuft keine einzige Pause.
RETRY_PAUSE = 0.6


def showSeasons(sGui=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    # Form: api/v1/titles/<id>?load=images,genres,productionCountries,keywords,videos,primaryVideo,seasons,compactCredits
    entryUrl = params.getValue('entryUrl')
    sThumbnail = params.getValue('sThumbnail')
    sTmdbID = params.getValue('tmdbID') or ''
    sName = params.getValue('sName') or ''
    sYear = params.getValue('sYear') or ''  # Year aus Listen-Ebene uebernehmen
    # Immer beim ersten Block anfangen (ohne &page); die Schleife unten holt den Rest.
    oRequest = cRequestHandler(entryUrl)
    oRequest.addHeaderEntry('Referer', entryUrl)
    jSearch = oRequest.requestJson()
    if not jSearch:
        if not sGui and _handlerWasSilent(oRequest): oGui.showInfo()
        return
    sDesc = jSearch['title']['description']
    aResults = jSearch['seasons']['data']
    # Die Seite liefert Staffeln in 8er-Bloecken, die Reihenfolge wechselt (mal absteigend, mal aufsteigend): wer nur
    # den ersten Block nimmt, zeigt je nach Lage spaete Staffeln zuerst oder versteckt die letzten hinter "Naechste
    # Seite". Deshalb ALLE Bloecke holen und aufsteigend ausgeben (Zusatzabruf nur ab 9 Staffeln).
    iNext = jSearch['seasons'].get('next_page')
    while iNext:
        oRequestNext = cRequestHandler(entryUrl + '&page=' + str(iNext))
        oRequestNext.addHeaderEntry('Referer', entryUrl)
        jNext = oRequestNext.requestJson()
        if not jNext or not jNext.get('seasons'):
            # Ein gescheiterter Block beendete die Sammlung sonst STILL (Staffeln fehlten
            # ohne Meldung): einmal mit Pause nachfassen (Referer bleibt gesetzt, ohne ihn
            # antwortet die API mit 401); bleibt der Block weg, wird der Abbruch geloggt.
            time.sleep(RETRY_PAUSE)
            oRequestNext = cRequestHandler(entryUrl + '&page=' + str(iNext))
            oRequestNext.addHeaderEntry('Referer', entryUrl)
            jNext = oRequestNext.requestJson()
            if not jNext or not jNext.get('seasons'):
                logger.info('fetchRetry %s: Staffel-Block %s weiterhin nicht erreichbar, restliche Staffeln fehlen' % (SITE_NAME, iNext))
                break
            logger.info('fetchRetry %s: Staffel-Block %s nachgeholt' % (SITE_NAME, iNext))
        aResults += jNext['seasons']['data']
        iNext = jNext['seasons'].get('next_page')
    aResults = sorted(aResults, key=lambda k: k['number'])
    total = len(aResults)
    if len(aResults) == 0:
        if not sGui: oGui.showInfo()
        return
    for i in aResults:
        sId = str(i['title_id']) # ID ändert sich !!!
        sSeasonNr = str(i['number'])
        oGuiElement = cGuiElement(cConfig().getLocalizedString(30512) + ' ' + sSeasonNr, SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setMediaType('season')
        oGuiElement.setSeason(sSeasonNr)
        if sName:
            oGuiElement.setTVShowTitle(sName)
        if sTmdbID:
            oGuiElement.addItemValue('tmdb_id', sTmdbID)
        if sYear:
            oGuiElement.addItemValue('year', sYear)  # Year auf Staffel setzen
        oGuiElement.setThumbnail(sThumbnail)
        if sDesc != '': 
            oGuiElement.setDescription(str(sDesc))
        params.setParam('sSeasonNr', sSeasonNr)
        params.setParam('sId', sId)
        cGui().addFolder(oGuiElement, params, True, total)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes(sGui=False):
    oGui = cGui()
    params = ParameterHandler()
    sId = params.getValue('sId')
    sSeasonNr = params.getValue('sSeasonNr')
    sTVShowTitle = params.getValue('sName') or ''
    sUrl = URL_MAIN + 'api/v1/titles/%s/seasons/%s/episodes?perPage=100&query=&page=1' % (sId, sSeasonNr)  # Hep: Abfrage für einzelne Episoden per query force auf 100 erhöht
    oRequest = cRequestHandler(sUrl)
    oRequest.addHeaderEntry('Referer', sUrl)
    jSearch = oRequest.requestJson()
    if not jSearch:
        if not sGui and _handlerWasSilent(oRequest): oGui.showInfo()
        return
    aResults = jSearch['pagination']['data']
    total = len(aResults)
    if len(aResults) == 0:
        if not sGui: oGui.showInfo()
        return
    iAdded = 0
    for i in aResults:
        if 'primary_video' in i and i['primary_video'] == None: continue # no video available (skip this entry)
        sName = str(i['name'] or '')   # ohne Namen kein Trenner im Label (sonst stuende "None" da)
        sEpisodeNr = str(i['episode_number'])
        sThumbnail = str(i['poster'])
        # Eine Form auf allen Sites ("S01E05 - Titel", cParser.episodeLabel)
        oGuiElement = cGuiElement(cParser.episodeLabel(sSeasonNr, sEpisodeNr, sName), SITE_IDENTIFIER, 'showHosters')
        if 'description' in i and i['description'] != '': oGuiElement.setDescription(i['description'])
        oGuiElement.setEpisode(sEpisodeNr)
        oGuiElement.setSeason(sSeasonNr)
        oGuiElement.setMediaType('episode')
        if sTVShowTitle: oGuiElement.setTVShowTitle(sTVShowTitle)
        oGuiElement.setThumbnail(sThumbnail)
        if 'runtime' in i and i['runtime'] != None: 
            oGuiElement.addItemValue('duration', str(i['runtime']))
        if 'rating' in i and i['rating'] != None: 
            oGuiElement.addItemValue('rating', str(i['rating']))
        params.setParam('entryUrl', URL_MAIN + 'api/v1/titles/%s/seasons/%s/episodes/%s?load=videos,compactCredits,primaryVideo' % (sId, sSeasonNr, sEpisodeNr))
        oGui.addFolder(oGuiElement, params, False, total)
        iAdded += 1
    if iAdded == 0:
        # Die API kann eine Staffel liefern, deren Episoden alle noch ohne Video sind (primary_video
        # null): dann der Hinweis statt eines leeren Verzeichnisses.
        if not sGui: oGui.showInfo()
        return
    oGui.setView('episodes')
    oGui.setEndOfDirectory()


def _query(sSearchText):
    """Suchbegriff, wie er an die Seite geht: ohne Fragezeichen, denn jede Abfrage mit „?" im Begriff beantwortet sie mit
    403. Es geht das laengste Stueck zwischen den Fragezeichen; es steht im Titel, die Abfrage sucht Teilstrings."""
    return max((s.strip() for s in sSearchText.split('?')), key=len) if '?' in sSearchText else sSearchText


def _mergeTitleSearch(aResults, sSearchText):
    """Treffer der Kanal-Abfrage (`query=`, Teilstring in Titel und Originaltitel) ergaenzen, entdoppelt ueber die id: die
    Suchseite deckelt bei 20 Treffern nach Relevanz (exakte Titel mit haeufigem Anfangswort fallen heraus), die Kanal-
    Abfrage liefert weniger; liefert die Suchseite nichts (Cloudflare-Pruefung), traegt die Kanal-Abfrage sie allein."""
    sQuery = _query(sSearchText or '')
    if not sQuery:
        return aResults
    aExtra = []
    # Die Kanal-Abfrage nimmt den Apostroph zeichengenau, die Titel tragen beide Formen; die Suche kommt mit dem geraden
    # (plainApostrophe), gefragt werden beide
    for sForm in cParser.apostropheForms(sQuery):
        for sChannel in ('movies', 'series'):
            oRequest = cRequestHandler(URL_VALUE % sChannel + '&query=' + cParser.quotePlus(sForm), ignoreErrors=True)
            oRequest.addHeaderEntry('Referer', URL_MAIN)
            jChannel = oRequest.requestJson()
            if not isinstance(jChannel, dict):
                continue
            aData = ((jChannel.get('channel') or {}).get('content') or {}).get('data')
            if isinstance(aData, list):
                aExtra.extend(aData)
    if not aExtra:
        return aResults
    # Die Kanal-Abfrage sucht auch im Originaltitel (findet „Krieg der Sterne" fuer „star wars"), der Titelfilter
    # wuerfe genau diese Treffer weg: alles, was die Kanal-Abfrage kennt, wird markiert und ueberspringt den Filter.
    aTitleIds = set(str(x.get('id')) for x in aExtra if isinstance(x, dict) and x.get('name'))
    for x in aResults:
        if isinstance(x, dict) and str(x.get('id')) in aTitleIds:
            x['_titleHit'] = True
    aSeen = set(str(x.get('id')) for x in aResults if isinstance(x, dict))
    for x in aExtra:
        if not isinstance(x, dict) or not x.get('name'):
            continue
        if str(x.get('id')) in aSeen:
            continue
        aSeen.add(str(x.get('id')))
        x['_titleHit'] = True
        aResults.append(x)
    return aResults


def _searchPageResults(sHtmlContent):
    """Die Treffer aus dem HTML der Suchseite (JSON in `window.bootstrapData` unter loaders.searchPage.results) —
    None, wenn die Antwort keine Suchseite war (Fehler-Sentinel, Fehlerseite, Begriff ohne Loader).
    """
    oMatch = _RE_BOOTSTRAP.search(sHtmlContent or '')
    if not oMatch:
        return None
    try:
        jBoot = json.loads(oMatch.group(1))
    except ValueError:
        return None
    if not isinstance(jBoot, dict):
        return None
    jPage = (jBoot.get('loaders') or {}).get('searchPage')
    aResults = jPage.get('results') if isinstance(jPage, dict) else None
    return aResults if isinstance(aResults, list) else None


def showSearchEntries(entryUrl=False, sGui=False, sSearchText=''):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl: entryUrl = params.getValue('sUrl')
    # Ohne Meldung: steht die Suchseite hinter der Cloudflare-Pruefung, liefert die Kanal-Abfrage die Treffer
    oRequest = cRequestHandler(entryUrl, ignoreErrors=True)
    oRequest.addHeaderEntry('Referer', URL_MAIN)
    aResults = _mergeTitleSearch(_searchPageResults(oRequest.request()) or [], sSearchText)
    aResults = sorted(aResults, key=lambda x: x['name'].lower())
    total = len(aResults)
    if len(aResults) == 0:
        if not sGui: oGui.showInfo()
        return
    isTvshow = False
    iShown = 0
    for i in aResults:
        if 'person' in i['model_type']: continue # Personen in der Suche ausblenden
        sId = str(i['id'])
        sName = str(i['name'])
        # release_date fehlt bei manchen Eintraegen bzw. ist None: ohne Absicherung wirft der
        # Zugriff und bricht die GANZE Suchliste ab. Personen faengt die Zeile darueber schon ab.
        sYear = str((i.get('release_date') or '').split('-')[0].strip())
        if sSearchText.lower() and not i.get('_titleHit') and not cParser.searchTitle(sSearchText, sName.lower()): continue
        if 'is_series' in i: isTvshow = i['is_series']
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        if sYear != '': 
            oGuiElement.setYear(sYear)
        if 'description' in i and i['description'] != '': 
            oGuiElement.setDescription(str(i['description']))
        if 'poster' in i and i['poster'] != '': 
            oGuiElement.setThumbnail(str(i['poster']))
        if 'backdrop' in i and i['backdrop'] != '': 
            oGuiElement.setFanart(str(i['backdrop']))
        if 'runtime' in i and i['runtime'] != None: 
            oGuiElement.addItemValue('duration', str(i['runtime']))
        if 'rating' in i and i['rating'] != None: 
            oGuiElement.addItemValue('rating', str(i['rating']))
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        params.setParam('entryUrl', URL_HOSTER % sId)
        params.setParam('sThumbnail', i['poster'])
        params.setParam('sName', sName)
        params.setParam('sYear', sYear)   # wie die Listen: derselbe Titel traegt auf beiden Wegen dieselbe Adresse
        oGui.addFolder(oGuiElement, params, isTvshow, total)
        iShown += 1
    if not sGui:
        oGui.setView('tvshows' if isTvshow else 'movies')
        # Kamen Treffer an, wurden aber ALLE vom Titelfilter verworfen: die normale Kein-Inhalt-Meldung
        # statt einer stummen leeren Liste.
        if not iShown:
            oGui.showInfo()
        oGui.setEndOfDirectory()


def showHosters():
    hosters = []
    sUrl = ParameterHandler().getValue('entryUrl')
    oRequest = cRequestHandler(sUrl, caching=False)
    oRequest.addHeaderEntry('Referer', sUrl)
    jSearch = oRequest.requestJson()
    if not jSearch: return
    if ParameterHandler().getValue('mediaType') == 'movie':
        aResults = jSearch['title']['videos']
    else:
        aResults = jSearch['episode']['videos']
    if len(aResults) == 0:
        # Ohne eigene Meldung: hoster.py meldet die leere Hosterliste selbst (30141), eine Meldung hier
        # waere die zweite Einblendung fuer denselben Klick (wie beim Sprach-Hinweis, cGui.showLanguage).
        return
    for i in aResults:
        sQuality = str(i['quality'])
        if 'None' in sQuality: 
            sQuality = ''
        sUrl = str(i['src'])
        if 'Mirror' in i['name']: # Wenn Mirror als sName hole realen Name aus der URL
            sName = cParser.urlparse(sUrl)
        else:
            sName = str(i['name'].split('-')[0].strip())
        if cConfig().isBlockedHoster(sUrl)[0]: continue  # Hoster aus settings.xml oder deaktivierten Resolver ausschließen
        if 'youtube' in sUrl: continue # Trailer ausblenden
        hoster = {'link': sUrl, 'name': sName, 'displayedName': '%s [I][%s][/I]' % (sName, sQuality) if sQuality else sName}
        if sQuality: hoster['quality'] = sQuality
        hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.moflix-stream.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.moflix-stream.lastSearchText', sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _search(oGui, sSearchText):
    # Form: search/Super%20Mario — der Begriff steht im Pfad mit quote (ohne Fragezeichen, _query)
    showSearchEntries(URL_SEARCH % cParser.quote(_query(sSearchText)), oGui, sSearchText)
