# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!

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


SITE_IDENTIFIER = 'megakino'
SITE_NAME = 'Megakino'
SITE_ICON = 'megakino.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'megakino32.com')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN + '/'
URL_KINO = URL_MAIN + 'kinofilme/'
URL_MOVIES = URL_MAIN + 'films/'
URL_SERIES = URL_MAIN + 'serials/'
URL_LATEST = URL_MAIN + 'lastnews/'    # die zuletzt hinzugefuegten Titel, Karten wie in den Kategorien


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.megakino.lastSearchText')
    params = ParameterHandler()
    params.setParam('sUrl', URL_KINO)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30501), SITE_IDENTIFIER, 'showEntries'), params)  # Aktuelle Releases
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30500), SITE_IDENTIFIER, 'showLatest'))  # Neu auf der Seite (die Seite „lastnews")
    params.setParam('sUrl', URL_MOVIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showEntries'), params)  # Filme
    params.setParam('sUrl', URL_SERIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showEntries'), params)  # Serien
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenre'))  # Genre
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30543), SITE_IDENTIFIER, 'showCollection'))  # Kollektionen (Sidebar „Sammlung" der Seite)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Suche
    cGui().setEndOfDirectory()


def getHtmlContent(url, bIgnoreErrors=False):
    """HTML mit yg_token-Cookie: der erste Abruf liefert ein JS-Stub, das einen Token-Endpunkt ruft, mit dem
    Cookie kommt das echte HTML. Das Cookie haengt am UA, der requestHandler schickt immer denselben.
    bIgnoreErrors=True fuer Folgeseiten der Suche: kein Fehlerfenster, der Aufrufer zeigt seine Leer-Meldung.
    """
    oRequest = cRequestHandler(url, ignoreErrors=bIgnoreErrors)
    oRequest.cacheTime = 0
    oRequest.addHeaderEntry('Referer', URL_MAIN)
    sHtmlContent = oRequest.request()

    # Token-Stub erkannt -> Token holen + Original-URL retry
    if sHtmlContent and 'yg=token' in sHtmlContent and len(sHtmlContent) < 1000:
        logger.info('[megakino] Token-Stub erkannt, hole Token...')
        oTokenRequest = cRequestHandler(URL_MAIN + 'index.php?yg=token')
        oTokenRequest.cacheTime = 0
        oTokenRequest.addHeaderEntry('Accept', '*/*')
        oTokenRequest.addHeaderEntry('Referer', url)
        oTokenRequest.addHeaderEntry('X-Requested-With', 'XMLHttpRequest')
        oTokenRequest.request()

        # Original-URL nochmal abrufen mit Cookie
        oRequest2 = cRequestHandler(url, ignoreErrors=bIgnoreErrors)
        oRequest2.cacheTime = 0
        oRequest2.addHeaderEntry('Referer', URL_MAIN)
        sHtmlContent = oRequest2.request()

    return sHtmlContent if sHtmlContent and len(sHtmlContent) > 1000 else None


def showGenre():
    params = ParameterHandler()
    sHtmlContent = getHtmlContent(URL_MAIN)
    if not sHtmlContent:
        cGui().showInfo()
        return

    # Sidebar: <div class="side-block__title">Genres</div>...<ul class="side-block__content side-block__menu">...</ul>
    pattern = r'<div class="side-block__title">Genres</div>.*?<ul class="side-block__content side-block__menu"(.*?)</ul>'
    isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, pattern)
    if not isMatch:
        cGui().showInfo()
        return

    pattern = r'href="([^"]+)">([^<]+)</a>'
    isMatch, aResult = cParser.parse(sContainer, pattern)
    if not isMatch:
        cGui().showInfo()
        return

    for sUrl, sName in aResult:
        if sUrl.startswith('/'):
            sUrl = URL_MAIN.rstrip('/') + sUrl
        params.setParam('sUrl', sUrl)
        cGui().addFolder(cGuiElement(sName.strip(), SITE_IDENTIFIER, 'showEntries'), params)
    cGui().setEndOfDirectory()


def showCollection():
    params = ParameterHandler()
    sHtmlContent = getHtmlContent(URL_MAIN)
    if not sHtmlContent:
        cGui().showInfo()
        return

    # Sammlung-Sidebar mit collection-scroll
    pattern = r'<div class="side-block__title">Sammlung</div>.*?<div class="side-block__content collection-scroll">(.*?)</div>\s*</div>'
    isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, pattern)
    if not isMatch:
        cGui().showInfo()
        return

    pattern = r'href="([^"]+)"[^>]*>.*?<div class="custom-collection-title">([^<]+)</div>'
    isMatch, aResult = cParser.parse(sContainer, pattern)
    if not isMatch:
        cGui().showInfo()
        return

    for sUrl, sName in aResult:
        if sUrl.startswith('/'):
            sUrl = URL_MAIN.rstrip('/') + sUrl
        params.setParam('sUrl', sUrl)
        cGui().addFolder(cGuiElement(sName.strip(), SITE_IDENTIFIER, 'showEntries'), params)
    cGui().setEndOfDirectory()


def showLatest():
    """„Neu auf der Seite" aus der Seite „lastnews" (Karten wie die Kategorien, mit Cover und Inhaltstext): derselbe
    Film traegt so dieselbe Adresse wie unter Filme oder in der Suche — Kodi fuehrt Gesehen-Haken und
    Fortsetzen-Punkt je Adresse.
    """
    showEntries(URL_LATEST)


def _isSeriesBadge(sBadge):
    """Serien-Badge der Karte: "Komplett" oder ein Folgenzaehler wie "+6 Episode"."""
    sBadge = (sBadge or '').strip()
    return sBadge == 'Komplett' or 'Episode' in sBadge


def _parsePage(sHtmlContent):
    """Parst eine Seite mit dem Full-Poster-Pattern, Rueckgabe (isMatch, aResult). Quality-Badge (poster__label) und
    Jahr („Land, Jahr" unter dem Titel) sind OPTIONAL: nicht jede Karte traegt sie, als Pflichtfeld liefe der
    Match ueber die Kartengrenze und der Nachbar bekaeme die Adresse der Karte.
    """
    pattern = r'<a class="poster grid-item[^>]*href="([^"]+)"[^>]*>.*?<img[^>]*data-src="([^"]+)"[^>]*alt="([^"]+)"[^>]*>.*?(?:<div class="poster__label">([^<]*)</div>.*?)?<h3 class="poster__title[^>]*>([^<]*)</h3>\s*(?:<ul class="poster__subtitle[^>]*>\s*<li>[^<]*?(\d{4})\s*</li>)?.*?<div class="poster__text[^>]*>([^<]*)</div>'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    return isMatch, aResult if isMatch else []


def _getNextPageUrl(sHtmlContent):
    """Extrahiert die Next-Page-URL aus pagination__btn-loader oder gibt False zurueck."""
    pattern = r'<div class="pagination__btn-loader[^>]*>\s*<a href="([^"]+)"'
    isMatch, sNextUrl = cParser.parseSingleResult(sHtmlContent, pattern)
    if isMatch:
        if sNextUrl.startswith('/'):
            sNextUrl = URL_MAIN.rstrip('/') + sNextUrl
        return sNextUrl
    return False


def _searchUrl(sSearchText, iPage=1, bFull=False):
    """Adresse einer Suchseite: Seite 1 ist die DLE-Suchadresse, Folgeseiten ueber search_start/result_from wie das
    list_submit-JS der Seite. titleonly=3 sucht in den Titeln (die Volltextsuche liefert nach Datum sortierte
    Beschreibungstreffer), bFull=True ist der Rueckfall; quotePlus, weil der Begriff roh von der Tastatur kommt.
    """
    sUrl = URL_MAIN + '?do=search&subaction=search&story=' + cParser.quotePlus(sSearchText)
    if not bFull:
        sUrl += '&titleonly=3'
    if iPage > 1:
        sUrl += '&search_start=%d&result_from=%d' % (iPage, (iPage - 1) * 20 + 1)
    return sUrl


def _searchPages(sHtmlContent, iPage):
    """Seitenlage der Suche aus der Blaetterleiste: (hat Folgeseite, letzte Seite). Die Leiste fuehrt jede andere
    Seite als list_submit(N), auch hinter der Auslassung; die hoechste Zahl ist die letzte Seite, ohne Leiste gibt
    es nur diese eine.
    """
    aPages = set(int(x) for x in re.findall(r'list_submit\((\d+)\)', sHtmlContent))
    iLast = max(aPages | {iPage})
    return iLast > iPage, iLast


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not sSearchText:
        # Weiter-Seite der Suche: Kodi ruft die Funktion neu auf, Begriff und
        # Seitenzahl stehen dann nur noch im Parameter. Ohne den Begriff liefe die
        # Folgeseite ungefiltert und zeigte die Beschreibungstreffer der Seite.
        sSearchText = params.getValue('sSearchText') or False
    iPage = 1
    bFull = False
    bNext, iLast = False, 1
    if sSearchText:
        iPage = int(params.getValue('page') or 1)
        bFull = params.getValue('full') == '1'
    elif not entryUrl:
        entryUrl = params.getValue('sUrl')

    while True:
        if sSearchText:
            entryUrl = _searchUrl(sSearchText, iPage, bFull)
        # Folgeseiten der Suche melden Fehler nicht als Fenster: dort gilt wie beim Blaettern „Kein Eintrag gefunden".
        sHtmlContent = getHtmlContent(entryUrl, bIgnoreErrors=(sGui is not False or iPage > 1))
        isMatch, aResult = _parsePage(sHtmlContent) if sHtmlContent else (False, [])
        if not sSearchText:
            break
        if not isMatch and iPage == 1 and not bFull and sHtmlContent:
            # Die Titelsuche kennt den Begriff nicht: einmal die Volltextsuche fragen (Umlaut-Schreibweisen,
            # Begriffe nur in der Beschreibung). Nur nach einer echten Antwort (getHtmlContent liefert bei Fehlern
            # None), sonst kaeme das Fenster zweimal.
            bFull = True
            continue
        if not isMatch:
            break
        # Titelfilter wie an allen Filterstellen (cParser.searchTitle, normalisiert);
        # der Name ist der Kartentitel, ersatzweise das alt-Attribut des Covers
        aResult = [row for row in aResult if cParser.searchTitle(sSearchText, row[4] if row[4] else row[2])]
        bNext, iLast = _searchPages(sHtmlContent, iPage)
        if aResult or sGui or not bNext:
            break
        # Seite nach dem Titelfilter leer, aber die Leiste fuehrt eine Folgeseite: gleich weiterblaettern statt
        # leere Seiten zu zeigen. Nur in der Einzelsuche, die globale Suche bleibt bei Seite 1.
        iPage += 1
    if not isMatch:
        if not sGui:
            oGui.showInfo()
        return

    total = len(aResult)
    isTvshow = True if 'serials' in entryUrl else False  # default basierend auf URL
    iShown = 0
    for sUrl, sThumb, sAlt, sQuality, sTitle, sYear, sDesc in aResult:
        sName = sTitle if sTitle else sAlt
        # Serien-Erkennung: /serials/ in der Adresse, „Staffel" im Titel oder das Serien-Badge der Karte
        # (poster__label: bei Filmen die Qualitaet, bei Serien der Folgenstand wie „Komplett"). Das Badge faengt
        # Serien, die die Seite als Film fuehrt (sonst Hoster-Ebene ins Leere) — ohne Detailabruf je Karte.
        isTvshow = True if 'serials' in sUrl or 'Staffel' in sName or _isSeriesBadge(sQuality) else False
        if sUrl.startswith('/'):
            sUrl = URL_MAIN.rstrip('/') + sUrl
        if sThumb.startswith('/'):
            sThumb = URL_MAIN.rstrip('/') + sThumb
        sName = sName.replace('&amp;', '&').replace('&#039;', "'").replace('&quot;', '"').strip()
        sDesc = sDesc.replace('&amp;', '&').replace('&#039;', "'").replace('&quot;', '"').strip()

        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showEpisodes' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        oGuiElement.setThumbnail(sThumb)
        if sQuality and not isTvshow:
            # nur bei Filmen ist die Plakette eine Qualitaet, bei Serien steht dort der Folgenstand
            oGuiElement.setQuality(sQuality)
        if sDesc:
            oGuiElement.setDescription(sDesc[:500])
        # Das Jahr der Karte: hinter dem Titel, fuer die Zuordnung der TMDB-Infos und als sYear fuer die Folgenliste.
        if sYear:
            oGuiElement.setYear(sYear)
        params.setParam('entryUrl', sUrl)
        params.setParam('sThumbnail', sThumb)
        params.setParam('sName', sName)
        params.setParam('sDesc', sDesc)
        params.setParam('sYear', sYear)
        oGui.addFolder(oGuiElement, params, isTvshow, total)
        iShown += 1

    if not sGui:
        if sSearchText:
            # Suche: eine Seite je Aufruf, die Folgeseite ueber den Weiter-Eintrag mit Begriff, Seitenzahl und
            # Rueckfall-Marker — gebaut wird immer aus dem rohen Begriff. Ohne Treffer und ohne Folgeseite kommt
            # „Kein Eintrag gefunden".
            if not iShown:
                oGui.showInfo()
            if bNext:
                nextParams = ParameterHandler()
                nextParams.setParam('sSearchText', sSearchText)
                nextParams.setParam('page', iPage + 1)
                if bFull:
                    nextParams.setParam('full', 1)
                oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', nextParams, cGui.pageInfo(iPage, iLast))
        else:
            # Seitenlage fuer den Weiter-Eintrag: die hoechste Zahl der Leiste ist das Listenende (bei langen Listen
            # hinter der „…"-Auslassung), die aktive Seite steht als <span> in derselben Leiste.
            sPageInfo = ''
            isMatchNav, sNav = cParser.parseSingleResult(sHtmlContent, r'class=\"pagination__pages[^\"]*\"[^>]*>(.*?)</div>')
            if isMatchNav:
                isMatchCur, sCurrent = cParser.parseSingleResult(sNav, r'<span[^>]*>(\d+)</span>')
                aPages = [int(x) for x in re.findall(r'>(\d{1,6})<', sNav)]
                if isMatchCur and aPages:
                    sPageInfo = cGui.pageInfo(sCurrent, max(aPages))
            sNextUrl = _getNextPageUrl(sHtmlContent)
            if sNextUrl:
                params.setParam('sUrl', sNextUrl)
                oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', params, sPageInfo)
        oGui.setView('tvshows' if isTvshow else 'movies')
        oGui.setEndOfDirectory()


def showEpisodes():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sName = params.getValue('sName')
    # Serienname ohne den Staffel-Zusatz der Seite ("Name - 2 Staffel" / "Name - Staffel 3")
    sShowName = re.sub(r'\s*-\s*(?:\d+\s*Staffel|Staffel\s*\d+).*$', '', sName or '').strip()
    # Staffelnummer aus demselben Zusatz — fuer Label und Staffel-Info; ohne Zusatz bleibt das Label der Seite ("Episode 5")
    mSeason = re.search(r'\s*-\s*(?:(\d+)\s*Staffel|Staffel\s*(\d+))', sName or '')
    sSeason = (mSeason.group(1) or mSeason.group(2)) if mSeason else ''
    sThumb = params.getValue('sThumbnail') if params.exist('sThumbnail') else ''
    sDesc = params.getValue('sDesc') if params.exist('sDesc') else ''
    # sYear kommt aus der Karte der Liste (showEntries, das Jahr im Untertitel; leer, wenn die Karte keins traegt)
    sYear = params.getValue('sYear') if params.exist('sYear') else ''
    sHtmlContent = getHtmlContent(sUrl)
    if not sHtmlContent:
        cGui().showInfo()
        return

    # Beschreibung: der volle Text steht auf dieser Seite, die Liste traegt nur einen Anriss (mitten im Satz
    # abgeschnitten). Der Anriss bleibt der Rueckfall.
    isFull, sFull = cParser.parseSingleResult(sHtmlContent, r'<div class="page__text full-text[^"]*"[^>]*>(.{0,8000}?)</div>')
    if isFull and sFull.strip():
        sDesc = re.sub(r'(?:\s*<(?:/?p|br)\b[^>]*>\s*)+', ' ', sFull).strip()
    # Pattern: <option value="epN">Episode-Name</option>
    pattern = r'<option\s+value="ep(\d+)"[^>]*>([^<]+)</option>'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    if not isMatch:
        cGui().showInfo()
        return

    # Falls kein Parent-Thumbnail uebergeben (eine Karte ohne Cover, eine alte Adresse): aus Movie-Detail-Page extrahieren
    if not sThumb:
        isMatchOg, sOgImage = cParser.parseSingleResult(sHtmlContent, r'<meta property="og:image" content="([^"]+)"')
        if isMatchOg and sOgImage:
            sThumb = sOgImage
            if sThumb.startswith('/'):
                sThumb = URL_MAIN.rstrip('/') + sThumb

    total = len(aResult)
    for sEpisode, sEpName in aResult:
        # Eine Form auf allen Sites ("S02E05", cParser.episodeLabel); der Text der Seite ist dort ein Platzhalter
        oGuiElement = cGuiElement(cParser.episodeLabel(sSeason, sEpisode, sEpName, sEpName.strip()), SITE_IDENTIFIER, 'showEpisodeHosters')
        oGuiElement.setMediaType('episode')
        oGuiElement.setEpisode(sEpisode)
        if sSeason:
            oGuiElement.setSeason(sSeason)   # Staffel-Info fuer Kodi und Trakt wie auf den anderen Sites
        if sShowName: oGuiElement.setTVShowTitle(sShowName)
        if sThumb:
            oGuiElement.setThumbnail(sThumb)
        if sDesc:
            oGuiElement.setDescription(sDesc)
        if sYear:
            # Jahr nur als Info (Info-Ansicht, Trakt), nicht ans Label: setYear haengt es an den Titel
            # ("S01E05 (JJJJ)") — die anderen Sites geben das Jahr ebenso per addItemValue mit.
            oGuiElement.addItemValue('year', sYear)
        params.setParam('episodeId', sEpisode)
        params.setParam('entryUrl', sUrl)
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def showHosters():
    """Movie-Hoster: <iframe data-src OR src="HOSTER_URL">"""
    hosters = []
    sUrl = ParameterHandler().getValue('entryUrl')
    sHtmlContent = getHtmlContent(sUrl)
    if not sHtmlContent:
        return hosters

    # data-src (lazy-load) UND src matchen — Megakino nutzt beide Varianten
    pattern = r'<iframe[^>]*(?:data-src|src)="(https?://[^"]+)"'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    if isMatch:
        for sHosterUrl in aResult:
            if 'youtube' in sHosterUrl:
                continue  # YouTube-Trailer skippen
            sName = cParser.urlparse(sHosterUrl).split('.')[0].replace('https://', '').replace('http://', '').strip()
            if cConfig().isBlockedHoster(sName)[0]:
                continue
            hoster = {'link': sHosterUrl, 'name': sName, 'displayedName': sName}
            hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def showEpisodeHosters():
    """Episode-Hoster: <select id="epN">...<option value="HOSTER_URL">Name</option>...</select>"""
    hosters = []
    sUrl = ParameterHandler().getValue('entryUrl')
    sEpisodeId = 'ep' + ParameterHandler().getValue('episodeId')
    sHtmlContent = getHtmlContent(sUrl)
    if not sHtmlContent:
        return hosters

    pattern = r'<select[^>]*id="%s"[^>]*>(.*?)</select>' % sEpisodeId
    isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, pattern)
    if not isMatch:
        return hosters

    pattern = r'<option[^>]*value="(https?://[^"]+)"[^>]*>([^<]+)</option>'
    isMatch, aResult = cParser.parse(sContainer, pattern)
    if not isMatch:
        # Fallback: nur value=
        isMatch, urls = cParser.parse(sContainer, r'value="(https?://[^"]+)"')
        if isMatch:
            aResult = [(u, '') for u in urls]

    if isMatch:
        for sHosterUrl, sHosterName in aResult:
            if 'youtube' in sHosterUrl:
                continue
            sName = sHosterName.strip() if sHosterName.strip() else cParser.urlparse(sHosterUrl).split('.')[0]
            sName = sName.replace('https://', '').replace('http://', '').strip()
            if cConfig().isBlockedHoster(sName)[0]:
                continue
            hoster = {'link': sHosterUrl, 'name': sName, 'displayedName': sName}
            hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.megakino.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText:
            return
        win.setProperty('xstream.megakino.lastSearchText', sSearchText)
    # Das Verzeichnis schliesst showEntries selbst ab — so wie bei jeder
    # Weiter-Seite der Suche, die Kodi direkt dort aufruft.
    _search(False, sSearchText)


def _search(oGui, sSearchText):
    showEntries(False, oGui, sSearchText)
