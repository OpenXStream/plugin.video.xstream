# -*- coding: utf-8 -*-
# Python 3

# Always pay attention to the translations in the menu!

import re

import xbmcgui
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser, cUtil
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui


SITE_IDENTIFIER = 'movie2k'
SITE_NAME = 'Movie2k'
SITE_ICON = 'movie2k.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'movie2k.cx')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN
URL_MOVIES = URL_MAIN + '/movies'
URL_MOVIE_GENRES = URL_MAIN + '/genres'
URL_TV = URL_MAIN + '/tv'
URL_TV_ALL = URL_MAIN + '/tv/all'
URL_TV_GENRES = URL_MAIN + '/tv/genres'
URL_SEARCH = URL_MAIN + '/search?q=%s'

# Ein Listeneintrag: Cover, Link, Titel, Rest der Überschrift (S..E.. und Flagge),
# danach der Beschreibungsblock mit Genre, Bewertung, Jahr und Laufzeit.
# Der Kommentar vor dem <a> steht nur in den Suchergebnissen, deshalb optional.
_RE_ENTRY = (r'<td width="115" valign="top">\s*<img src="([^"]+)"[^>]*>\s*</td>\s*'
             r'<td valign="top">\s*<h2[^>]*>\s*(?:<!--[^>]*-->\s*)?'
             r'<a href="([^"]+)"[^>]*>(.*?)</a>(.*?)</h2>\s*'
             r'<div class="beschreibung"[^>]*>(.*?)</span>')
# Genre-Kachel auf den beiden Genre-Übersichten
_RE_GENRE = (r'<a href="([^"]+)" class="genre-item">\s*<div class="genre-name">([^<]+)</div>')
# Staffel- und Episodenauswahl der Detailseite
_RE_SEASON_BOX = r'<select id="season-select".*?</select>'
_RE_EPISODE_BOX = r'<select id="episode-select".*?</select>'
_RE_SEASON_OPT = r'<option[^>]*>\s*S(\d+)\s*</option>'
_RE_EPISODE_OPT = r'<option value="([^"]+)"[^>]*data-name="([^"]*)"[^>]*data-overview="([^"]*)"[^>]*>\s*E(\d+)'
# Hoster: bei Filmen aus der Hosterauswahl, bei Episoden aus dem Block der Folge
_RE_MOVIE_HOSTER = r'<option value="(http[^"]+)"[^>]*data-quality="[^"]*"[^>]*>([^<]*)<'
# Qualitaet, wie die Seite sie in Klammern ans Ende des Hoster-Labels schreibt: „(HD-1080p)“, „(DVD)“, „(TS-CAM)“
_RE_QUALITY_LABEL = r'\(([^()]+)\)\s*$'
_RE_EPISODE_BLOCK = r'data-episode-id="%s"(.*?)</table>'
_RE_EPISODE_HOSTER = r'''loadMirror\('(http[^']+)'\)"\s*data-host="[^"]+"\s*data-mirror="true"'''
# Kennzeichen einer Serie im Listeneintrag
_RE_SERIES_MARK = r'type=(?:tv|series)'
# Startseite und /tv liefern ihre drei Tabs in EINEM Markup (umgeschaltet per Javascript, keine eigenen
# Adressen): die Tab-Listen schneiden zuerst den Container ihres Tabs aus (_paneContent), sonst greifen die
# Muster auch im Nachbar-Tab und im Desktop-Block.
_PANE_UPDATES = 'tab-updates'  # Startseite: Updates · /tv: Episoden
_PANE_CINEMA = 'tab-cinema'    # Startseite: Kino · /tv: Beliebt
_PANE_POPULAR = 'tab-popular'  # Startseite: Beliebt · /tv: Trending
# Eintrag der Updates-/Episodenliste: Titelzeile mit Link, bei Folgen dahinter S..E.. in einem zweiten font.
# Die "watch on"-Zeilen (eigene Zelle, td height="20px") matchen bewusst nicht: nur derselbe Titel je Hoster.
_RE_UPDATE = (r'<td valign="top" height="100%">\s*<a href="([^"]+)">\s*'
              r'<font[^>]*>\s*<strong>(.*?)</strong>\s*</font>\s*'
              r'(?:<font[^>]*>[^<]+</font>\s*)?</a>')
# Kachel der Beliebt-/Trending-Liste: Poster, danach der Titel-Link in der h2.
# Der Link am Poster selbst ist bei fehlendem Bild nur '#', deshalb zählt
# ausschließlich der Link aus der h2.
_RE_TILE = (r'<img src="([^"]+)"[^>]*>\s*</a>\s*</div>\s*<div[^>]*>\s*'
            r'<h2[^>]*>\s*<a href="([^"]+)">\s*'
            r'<font[^>]*>\s*<strong>(.*?)</strong>\s*</font>\s*'
            r'(?:<font[^>]*>[^<]+</font>\s*)?</a>')
# Poster der Detailseite: das og:image-Meta trägt dasselbe TMDB-Cover wie die
# Listen-Kacheln und existiert genau einmal je Detailseite — Übersichtsseiten
# haben es nicht. Dient als Cover-Quelle für Einstiege ohne Listen-Poster.
_RE_OG_IMAGE = r'<meta property="og:image" content="([^"]+)"'




def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.movie2k.lastSearchText')

    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30500), SITE_IDENTIFIER, 'showNewMenu'))  # Neu auf der Seite
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showMoviesMenu'))  # Filme
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showSeriesMenu'))  # Serien

    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Search
    cGui().setEndOfDirectory()


def showNewMenu():  # Submenü Neu auf der Seite: Filme / Serien
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showUpdates'), params)  # Filme
    params = ParameterHandler()
    params.setParam('sUrl', URL_TV)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showUpdates'), params)  # Serien
    cGui().setEndOfDirectory()


def showMoviesMenu():  # Submenü Filme: Alle Filme / Kinofilme / Beliebt / Genre
    params = ParameterHandler()
    params.setParam('sUrl', URL_MOVIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30542), SITE_IDENTIFIER, 'showEntries'), params)  # Alle Filme
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    params.setParam('sPane', _PANE_CINEMA)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30530), SITE_IDENTIFIER, 'showEntries'), params)  # Kinofilme
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30874), SITE_IDENTIFIER, 'showTiles'), params)  # Beliebt
    params = ParameterHandler()
    params.setParam('sUrl', URL_MOVIE_GENRES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenres'), params)  # Genre
    cGui().setEndOfDirectory()


def showSeriesMenu():  # Submenü Serien: Alle Serien / Beliebt / Im Trend / Genre
    params = ParameterHandler()
    params.setParam('sUrl', URL_TV_ALL)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30518), SITE_IDENTIFIER, 'showEntries'), params)  # Alle Serien
    params = ParameterHandler()
    params.setParam('sUrl', URL_TV)
    params.setParam('sPane', _PANE_CINEMA)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30874), SITE_IDENTIFIER, 'showEntries'), params)  # Beliebt
    params = ParameterHandler()
    params.setParam('sUrl', URL_TV)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30565), SITE_IDENTIFIER, 'showTiles'), params)  # Im Trend
    params = ParameterHandler()
    params.setParam('sUrl', URL_TV_GENRES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenres'), params)  # Genre
    cGui().setEndOfDirectory()


def showGenres():
    # Genres werden aus der Übersicht der Seite gelesen, damit ein neues Genre
    # von selbst im Menü auftaucht.
    params = ParameterHandler()
    oRequest = cRequestHandler(_requestUrl(params.getValue('sUrl')))
    sHtmlContent = oRequest.request()
    isMatch, aResult = cParser.parse(sHtmlContent, _RE_GENRE)
    if not isMatch:
        cGui().showInfo()
        return
    total = len(aResult)
    for sUrl, sName in aResult:
        params = ParameterHandler()
        params.setParam('sUrl', _absoluteUrl(sUrl))
        # Ordner, nicht abspielbar: mit bIsFolder=False setzt gui.py MovieTitle und
        # playMode und Kodi versucht den Menüpunkt direkt zu starten.
        cGui().addFolder(cGuiElement(cUtil.unescape(sName).strip(), SITE_IDENTIFIER, 'showEntries'), params, True, total)
    cGui().setEndOfDirectory()


def _absoluteUrl(sUrl):
    # Macht aus einem Seitenlink eine vollständige Adresse. HTML-Entitäten im Titel ("Don&#x27;t Say Good Luck")
    # werden aufgelöst, sonst antwortet die Seite mit 'Content Not Found'. Nicht kodiert: die Adresse wandert als
    # Parameter weiter, kodiert wird an EINER Stelle unmittelbar vor dem Abruf (_requestUrl).
    sUrl = cUtil.unescape(sUrl)
    if sUrl.startswith('//'):
        sUrl = 'https:' + sUrl
    elif sUrl.startswith('/'):
        sUrl = URL_MAIN + sUrl
    return sUrl


def _slugYear(sUrl):
    # Das Jahr steht im Pfad jedes Titels („name-JJJJ-id", ohne Jahr „name--id"), in jeder Liste gleich; die Karten
    # nennen es nicht ueberall (Kinofilme, Beliebt). So traegt ein Film ueber jede Liste dasselbe Jahr.
    m = re.search(r'-(\d{4})?-[^-/]+$', (sUrl or '').split('?type=')[0])
    return (m.group(1) or '') if m else ''


def _poster(sThumbnail):
    # Dasselbe TMDB-Poster bindet die Seite je Liste in anderer Groesse ein (Kacheln w185, sonst w500)
    return re.sub(r'(image\.tmdb\.org/t/p/)w\d+/', r'\1w500/', sThumbnail or '')


def _requestUrl(sUrl):
    # Kodiert unmittelbar vor dem Abruf (Leerzeichen, Umlaute, '&' in Adressen der Seite), '%' bleibt sicher. Im Slug
    # werden '/', '#' und ein '?' ohne folgendes '=' zum Bindestrich (die Seite routet nur ueber die ID am Ende, ihr
    # eigener Link endet sonst in 404) — erst '?', damit die Slash-/#-Heilung bis zum Ende des Slugs greift.
    if '/stream/' in sUrl:
        sUrl = re.sub(r'\?(?![^?]*=)', '-', sUrl)
    sUrl = re.sub(r'(/stream/)([^?]*)', lambda m: m.group(1) + m.group(2).replace('/', '-').replace('#', '-'), sUrl)
    return cParser.urlEncode(sUrl, safe=':/?&=%#+')


def _nextPageUrl(sHtmlContent, entryUrl):
    # Die aktuelle Seite steht nur in der aufgerufenen URL; weitergeblättert wird nur, wenn die Seite den Folgelink
    # anbietet. Filmlisten verlinken relativ ('?page=2'), Serienlisten mit Pfad ('/tv/all?page=2').
    isMatch, sPage = cParser.parseSingleResult(entryUrl, r'[?&]page=(\d+)')
    iNext = (int(sPage) if isMatch else 1) + 1
    isMatch, sNextUrl = cParser.parseSingleResult(sHtmlContent, r'href="([^"]*[?&]page=%d)"' % iNext)
    if not isMatch:
        return False
    if sNextUrl.startswith('?'):
        sNextUrl = entryUrl.split('?')[0] + sNextUrl
    return _absoluteUrl(sNextUrl)


def _lastPage(sHtmlContent):
    """Letzte Seitenzahl aus der Blaetterleiste: die Seite verlinkt neben den Nachbarseiten auch die letzte, die
    hoechste verlinkte Zahl ist damit das Ende. 0, wenn die Leiste keine Zahlen fuehrt.
    """
    aPages = [int(p) for p in re.findall(r'href="[^"]*[?&]page=(\d+)"', sHtmlContent)]
    return max(aPages) if aPages else 0


def _paneContent(sHtmlContent, sPaneId):
    # Schneidet den Inhalt eines Tab-Containers aus. Gezählt werden öffnende und schließende div, damit
    # verschachtelte Blöcke den Schnitt nicht verfrühen (ein Muster auf den nächsten Tab liefe beim letzten in
    # den Desktop-Block). Kein Treffer ergibt '', der Aufrufer meldet dann über showInfo.
    oMatch = re.search(r'<div[^>]*id="%s"[^>]*>' % sPaneId, sHtmlContent)
    if not oMatch:
        return ''
    iStart = oMatch.end()
    iDepth = 1
    for oTag in re.finditer(r'<div\b|</div>', sHtmlContent[iStart:]):
        iDepth += 1 if oTag.group(0) == '<div' else -1
        if iDepth == 0:
            return sHtmlContent[iStart:iStart + oTag.start()]
    return sHtmlContent[iStart:]


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl: entryUrl = params.getValue('sUrl')
    oRequest = cRequestHandler(_requestUrl(entryUrl), ignoreErrors=(sGui is not False))
    sHtmlContent = oRequest.request()
    # Kinofilme (Startseite) und Beliebt (/tv) sind Tabs ohne eigene Adresse —
    # hier wird nur ihr Container gelesen, damit die Nachbar-Tabs draußen bleiben.
    sPane = params.getValue('sPane')
    if sPane:
        sHtmlContent = _paneContent(sHtmlContent, sPane)
    isMatch, aResult = cParser.parse(sHtmlContent, _RE_ENTRY)
    if not isMatch:
        if not sGui: oGui.showInfo()
        return

    # Startseite und Serienübersicht liefern jeden Eintrag zweimal, einmal für das
    # Desktop- und einmal für das Mobil-Layout. Ohne diesen Abgleich steht dort
    # alles doppelt in der Liste.
    seen = []
    aEntries = []
    for aEntry in aResult:
        if aEntry[1] in seen: continue
        seen.append(aEntry[1])
        aEntries.append(aEntry)

    total = len(aEntries)
    isTvshow = False
    iShown = 0
    for sThumbnail, sUrl, sTitle, sHeadRest, sDesc in aEntries:
        sName = cUtil.unescape(cUtil.removeHtmlTags(sTitle)).replace('[SERIE]', '').strip()
        if not sName: continue
        # Die Suche wirft Filme und Serien gemeinsam aus, erkennbar am type-Parameter
        # des Links; in den Listen steht er ohnehin nur bei Serien.
        isTvshow = bool(cParser.search(_RE_SERIES_MARK, sUrl))

        # Die Seite sucht im Beschreibungstext mit (viele Treffer ohne den Begriff im Titel): verglichen wird
        # normalisiert (cParser.searchTitle), Interpunktion spielt keine Rolle, der Begriff ist kein Regex-Muster.
        if sSearchText and not cParser.searchTitle(sSearchText, sName):
            continue

        # Jahr eines Films aus seinem Pfad, sonst von der Karte (dort auch ohne Laufzeit dahinter: „| 2026 <a …>Info")
        sYear = '' if isTvshow else _slugYear(sUrl)
        if not sYear:
            isYear, sYear = cParser.parseSingleResult(sDesc, r'\|\s*(\d{4})\s*(?:&nbsp;)?(?:\||<|$)')
            sYear = sYear if isYear else ''
        isYear = bool(sYear)
        sThumbnail = _poster(sThumbnail)
        isRating, sRating = cParser.parseSingleResult(sDesc, r'Bewertung:\s*([\d.,]+)')
        isDuration, sDuration = cParser.parseSingleResult(sDesc, r'\|\s*(\d+)\s*Min')

        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        oGuiElement.setThumbnail(sThumbnail)
        if isYear: oGuiElement.setYear(sYear)
        if isRating: oGuiElement.addItemValue('rating', sRating.replace(',', '.'))
        if isDuration: oGuiElement.addItemValue('duration', sDuration)

        params.setParam('entryUrl', _absoluteUrl(sUrl))
        params.setParam('sName', sName)
        params.setParam('sThumbnail', sThumbnail)
        # je Eintrag setzen: sonst bliebe das Jahr des Eintrags davor in der Adresse (leer faellt es dort weg)
        params.setParam('sYear', sYear)
        oGui.addFolder(oGuiElement, params, isTvshow, total)
        iShown += 1
    # Kamen Treffer an, wurden aber ALLE vom Titelfilter verworfen: Hinweis statt leerem Verzeichnis.
    # BEWUSST VOR dem Pagination-Block, dessen Bedingung die Suche ausschliesst.
    if not sGui and not iShown:
        oGui.showInfo()

    if not sGui:
        sNextUrl = _nextPageUrl(sHtmlContent, entryUrl)
        if sNextUrl:
            params.setParam('sUrl', sNextUrl)
            # Seitenlage am Weiter-Eintrag, sofern die Leiste die letzte Seite nennt
            isMatch, sPageActive = cParser.parseSingleResult(entryUrl, r'[?&]page=(\d+)')
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', params,
                             cGui.pageInfo(sPageActive if isMatch else 1, _lastPage(sHtmlContent)))
        oGui.setView('tvshows' if isTvshow else 'movies')
        if not sSearchText:
            oGui.setEndOfDirectory()


def showUpdates():
    # Die Updates- bzw. Episodenliste: eine Textliste ohne Cover und Beschreibung (gui.py legt das Site-Logo auf die
    # Einträge). Folgen verlinken mit type=tv&season=N auf die Serienseite und führen in die Staffelauswahl; die
    # S..E..-Angabe steht in einem eigenen font und bleibt bewusst draußen (der Klick zeigt ohnehin alle Staffeln).
    params = ParameterHandler()
    oRequest = cRequestHandler(_requestUrl(params.getValue('sUrl')))
    sHtmlContent = _paneContent(oRequest.request(), _PANE_UPDATES)
    isMatch, aResult = cParser.parse(sHtmlContent, _RE_UPDATE)
    if not isMatch:
        cGui().showInfo()
        return
    # Abgeglichen wird der Pfad ohne Staffel-Parameter: dieselbe Serie kann mit MEHREREN Staffeln im Feed stehen —
    # ohne Episodenangabe wären das Doppelzeilen mit gleichem Klickziel. Es bleibt der oberste (neueste) Eintrag.
    seen = []
    aEntries = []
    for aEntry in aResult:
        sKey = aEntry[0].split('?')[0]
        if sKey in seen: continue
        seen.append(sKey)
        aEntries.append(aEntry)
    total = len(aEntries)
    isTvshow = False
    for sUrl, sTitle in aEntries:
        sName = cUtil.unescape(cUtil.removeHtmlTags(sTitle)).strip()
        if not sName: continue
        isTvshow = bool(cParser.search(_RE_SERIES_MARK, sUrl))
        # Jahr eines Films aus seinem Pfad wie in den anderen Listen (ein Bild fuehrt diese Liste nicht)
        sYear = '' if isTvshow else _slugYear(sUrl)
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        if sYear: oGuiElement.setYear(sYear)
        params.setParam('entryUrl', _absoluteUrl(sUrl))
        params.setParam('sName', sName)
        params.setParam('sYear', sYear)
        cGui().addFolder(oGuiElement, params, isTvshow, total)
    cGui().setView('tvshows' if isTvshow else 'movies')
    cGui().setEndOfDirectory()


def showTiles():
    # Beliebt (Startseite) und Trending (/tv) teilen sich denselben Container-
    # Slot und dasselbe Kachel-Markup; welche Liste kommt, entscheidet allein
    # die übergebene Adresse.
    params = ParameterHandler()
    oRequest = cRequestHandler(_requestUrl(params.getValue('sUrl')))
    sHtmlContent = _paneContent(oRequest.request(), _PANE_POPULAR)
    isMatch, aResult = cParser.parse(sHtmlContent, _RE_TILE)
    if not isMatch:
        cGui().showInfo()
        return
    # Abgleich wie in showUpdates über den Pfad ohne Staffel-Parameter —
    # auch Trending kann dieselbe Serie mit mehreren Staffeln führen.
    seen = []
    aEntries = []
    for aEntry in aResult:
        sKey = aEntry[1].split('?')[0]
        if sKey in seen: continue
        seen.append(sKey)
        aEntries.append(aEntry)
    total = len(aEntries)
    isTvshow = False
    for sThumbnail, sUrl, sTitle in aEntries:
        sName = cUtil.unescape(cUtil.removeHtmlTags(sTitle)).strip()
        if not sName: continue
        isTvshow = bool(cParser.search(_RE_SERIES_MARK, sUrl))
        # Ohne Poster liefert die Seite eine "No Poster"-Grafik vom
        # Platzhalterdienst — die bleibt draußen, gui.py legt dann wie bei den
        # Updates das Site-Logo auf den Eintrag.
        sThumbnail = '' if 'placehold' in sThumbnail else _poster(sThumbnail)
        sYear = '' if isTvshow else _slugYear(sUrl)
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if sYear: oGuiElement.setYear(sYear)
        # Bedingungslos und in der Folge von showEntries setzen: ohne Poster erbte eine Kachel sonst das der vorigen,
        # und ein Film ist selbst der abspielbare Eintrag (Kodi fuehrt den Haken an der Adresse, wie sie gebaut ist).
        params.setParam('entryUrl', _absoluteUrl(sUrl))
        params.setParam('sName', sName)
        params.setParam('sThumbnail', sThumbnail)
        params.setParam('sYear', sYear)
        cGui().addFolder(oGuiElement, params, isTvshow, total)
    cGui().setView('tvshows' if isTvshow else 'movies')
    cGui().setEndOfDirectory()


def showSeasons():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sName = params.getValue('sName')
    sThumbnail = params.getValue('sThumbnail')
    sYear = params.getValue('sYear') or ''
    oRequest = cRequestHandler(_requestUrl(sUrl))
    sHtmlContent = oRequest.request()
    # Die Staffelliste kommt aus der Auswahlbox der Seite. Eine Staffelnummer zu
    # raten geht schief: eine zu hohe Nummer liefert kommentarlos wieder Staffel 1.
    isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, _RE_SEASON_BOX)
    if isMatch:
        isMatch, aResult = cParser.parse(sContainer, _RE_SEASON_OPT)
    if not isMatch:
        cGui().showInfo()
        return
    isDesc, sDesc = cParser.parseSingleResult(sHtmlContent, r'<div class="beschreibung"[^>]*>(.*?)</div>')
    # Staffeln und Folgen tragen das Cover der geladenen Detailseite (og:image), nicht das der Liste: die Listen
    # liefern je Art ein anderes, und an der Adresse der Folge führt Kodi Gesehen-Haken und Fortsetzen (sonst
    # je Liste ein eigener Haken). Ohne Cover der Detailseite bleibt das Bild der Liste, ohne beides das Site-Logo.
    isPoster, sPoster = cParser.parseSingleResult(sHtmlContent, _RE_OG_IMAGE)
    if isPoster and 'placehold' not in sPoster:
        sThumbnail = sPoster
        params.setParam('sThumbnail', sThumbnail)
    total = len(aResult)
    for sSeason in aResult:
        oGuiElement = cGuiElement(cConfig().getLocalizedString(30512) + ' ' + str(sSeason), SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setTVShowTitle(sName)
        oGuiElement.setSeason(sSeason)
        oGuiElement.setMediaType('season')
        oGuiElement.setThumbnail(sThumbnail)
        if sYear: oGuiElement.addItemValue('year', sYear)
        if isDesc: oGuiElement.setDescription(cUtil.unescape(cUtil.removeHtmlTags(sDesc)).strip())
        params.setParam('entryUrl', '%s?season=%s' % (sUrl.split('?')[0], sSeason))
        cGui().addFolder(oGuiElement, params, True, total)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sName = params.getValue('sName')
    sThumbnail = params.getValue('sThumbnail')
    sSeason = params.getValue('season')
    sShowName = params.getValue('TVShowTitle') or sName
    oRequest = cRequestHandler(_requestUrl(sUrl))
    sHtmlContent = oRequest.request()
    # Titel und Beschreibung der Folge liefert die Auswahlbox gleich mit, ein
    # zusätzlicher Abruf je Folge ist dadurch nicht nötig.
    isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, _RE_EPISODE_BOX)
    if isMatch:
        isMatch, aResult = cParser.parse(sContainer, _RE_EPISODE_OPT)
    if not isMatch:
        cGui().showInfo()
        return
    # Das Jahr der Liste geht nicht mit in die Folge: bei Serien nennt nur die Suche eins — sonst trüge dieselbe Folge
    # über die Suche eine andere Adresse und einen eigenen Gesehen-Haken. Unterhalb der Staffel liest es niemand.
    params.setParam('sYear', '')
    total = len(aResult)
    for sEpisodeId, sEpisodeName, sEpisodeDesc, sEpisode in aResult:
        # Eine Form auf allen Sites ("S01E05 - Titel", cParser.episodeLabel)
        sTitle = cParser.episodeLabel(sSeason, sEpisode, cUtil.unescape(cUtil.removeHtmlTags(sEpisodeName)))
        oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setTVShowTitle(sShowName)
        oGuiElement.setSeason(sSeason)
        oGuiElement.setEpisode(sEpisode)
        oGuiElement.setMediaType('episode')
        oGuiElement.setThumbnail(sThumbnail)
        if sEpisodeDesc.strip():
            oGuiElement.setDescription(cUtil.unescape(cUtil.removeHtmlTags(sEpisodeDesc)).strip())
        params.setParam('entryUrl', sUrl)
        params.setParam('episodeId', sEpisodeId)
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def showHosters():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sEpisodeId = params.getValue('episodeId')
    hosters = []
    # getValue liefert bei fehlendem Parameter False, nicht einen leeren String —
    # ohne diese Prüfung landet das False im Requesthandler und der Aufruf bricht
    # mit einem TypeError ab statt still leer zu bleiben.
    if not sUrl:
        return hosters
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), caching=False).request()
    if sEpisodeId:
        # Bei Serien liegen alle Folgen der Staffel samt ihrer Hoster im Markup;
        # es wird nur der Block der gewählten Folge ausgewertet.
        isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, _RE_EPISODE_BLOCK % cParser.escape(sEpisodeId))
        if not isMatch: return hosters
        isMatch, aResult = cParser.parse(sContainer, _RE_EPISODE_HOSTER)
        if not isMatch: return hosters
        for sHosterUrl in aResult:
            hosters = _addHoster(hosters, sHosterUrl, '')
    else:
        isMatch, aResult = cParser.parse(sHtmlContent, _RE_MOVIE_HOSTER)
        if not isMatch: return hosters
        for sHosterUrl, sText in aResult:
            mLabel = re.search(_RE_QUALITY_LABEL, sText)
            hosters = _addHoster(hosters, sHosterUrl, mLabel.group(1).strip() if mLabel else '')
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def _addHoster(hosters, sHosterUrl, sQuality):
    # Die Seite schreibt vereinzelt Mirror-Adressen mit nur einem Schraegstrich hinter 'https:' — ohne Reparatur
    # haelt der Blocked-Check sie fuer einen unbekannten Hoster und die Folge erscheint ohne Quelle.
    sHosterUrl = re.sub(r'^(https?:)/+', r'\1//', sHosterUrl)
    # Der Blocked-Check bekommt die volle URL und liefert den Hostnamen zurueck.
    # Das Label der Seite taugt dafuer nicht: es ist freier Text der Seite (bei Filmen mit der Qualitaet in
    # Klammern) — nur die URL ist in beiden Wegen verlaesslich.
    isBlocked, sHosterName = cConfig().isBlockedHoster(sHosterUrl)  # Hoster aus settings.xml oder deaktivierten Resolver ausschließen
    if isBlocked: return hosters
    hoster = {'link': sHosterUrl, 'name': sHosterName, 'displayedName': sHosterName, 'languageCode': ''}
    if sQuality:
        hoster.update({'displayedName': '%s [I][%s][/I]' % (sHosterName, sQuality), 'quality': sQuality})
    hosters.append(hoster)
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.movie2k.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.movie2k.lastSearchText', sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _search(oGui, sSearchText):
    # Ohne Suchbegriff liefert die Seite eine beliebige Vorschlagsliste statt
    # eines leeren Ergebnisses, deshalb wird hier abgebrochen.
    if not sSearchText or not sSearchText.strip():
        return
    showEntries(URL_SEARCH % cParser.quote(sSearchText), oGui, sSearchText)
