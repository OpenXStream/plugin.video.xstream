# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!

import concurrent.futures
import re
import time
import xbmcgui
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler, REQUEST_ERRORS
from resources.lib.logger import logger
from resources.lib.wrappers.devideosrc import resolveDevideosrcSerial, expandHosterList, buildHosterFromUrl, buildMergedHosters, platformImdbId, packSourceUrls
from resources.lib.tools import cParser, cUtil
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'hdfilme'
SITE_NAME = 'HD Filme'
SITE_ICON = 'hdfilme.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'hdfilme-tv.co')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN + '/'
URL_NEW = URL_MAIN + 'kinofilme-online/'
URL_KINO = URL_MAIN + 'aktuelle-kinofilme-im-kino/'
URL_SERIES = URL_MAIN + 'serienstream-deutsch/'
# Listenmuster (Listen, Suche, Reihen der Startseite): Kopf mit Bild und Qualitaet, Titel-Link im h3, Rest bis </li>
_ENTRY_PATTERN = '<div class="box-product(.*?)<h3.*?href="([^"]+).*?">([^<]+).*?(.*?)</li>'
# Startseite: Reihen unter <h2 class="new-home-title"> bis zur naechsten oder zur Seitenleiste (<aside); dort je
# Widget (title-text) Reiter <a data-toggle="tab" href="#id">Name</a>, Liste im Bereich id="id", Titel „Name (Jahr)".
_RE_ROW_HEAD = re.compile(r'<h2 class="new-home-title">(.*?)</h2>', re.S)
_RE_WIDGET = re.compile(r'<section class="widget-sidebar[^"]*">(.*?)</section>', re.S)
_RE_WIDGET_HEAD = re.compile(r'<span class="span title-text">(.*?)</span>', re.S)
_RE_WIDGET_TAB = re.compile(r'<a\s+data-toggle="tab"\s+href="#([^"]+)"[^>]*>(.*?)</a>', re.S)
_WIDGET_ITEM_PATTERN = r'<div class="box-product clearfix">(.*?)<div class="title-product">\s*<a href="([^"]+)"[^>]*>([^<]+)</a>'

def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.hdfilme.lastSearchText')
    params = ParameterHandler()
    # Startseite: je Reihe der Seite ein Ordner (showRows); „Filme" ist die Filmliste /kinofilme-online/
    # (Navigation: „Kinofilme").
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30881), SITE_IDENTIFIER, 'showRows'), params)  # Startseite
    params.setParam('sUrl', URL_KINO)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30501), SITE_IDENTIFIER, 'showEntries'), params)  # Aktuelle Releases
    params.setParam('sUrl', URL_NEW)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showEntries'), params)  # Filme
    params.setParam('sUrl', URL_SERIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showEntries'), params)  # Series
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenre'), params)  # Genre
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'), params)# Search
    cGui().setEndOfDirectory()


def showGenre(entryUrl=False):
    params = ParameterHandler()
    if not entryUrl: entryUrl = params.getValue('sUrl')
    oRequest = cRequestHandler(entryUrl)
    sHtmlContent = oRequest.request()
    # Genre-Liste: das Dropdown „KATEGORIE" der Kopfleiste (Anker ist der Linktext), die Liste ist das <ul> dahinter.
    pattern = r'KATEGORIE\s*</a>\s*<ul[^>]*>(.*?)</ul>'
    isMatch, sHtmlContainer = cParser.parseSingleResult(sHtmlContent, pattern)
    if isMatch:
        isMatch, aResult = cParser.parse(sHtmlContainer, 'href="([^"]+)"[^>]*>([^<]+)</a>')
    if not isMatch:
        cGui().showInfo()
        return

    # Navigations-Einträge filtern (sind auch im Hauptmenü schon drin)
    nav_slugs = ['kinofilme-online', 'serienstream-deutsch', 'aktuelle-kinofilme-im-kino', 'demnachst',
                 'erotik', 'erotikfilme']
    for sUrl, sName in aResult:
        if sUrl.startswith('/'):
            sUrl = URL_MAIN + sUrl.lstrip('/')
        if any(nav in sUrl for nav in nav_slugs):
            continue
        params.setParam('sUrl', sUrl)
        cGui().addFolder(cGuiElement(sName.strip(), SITE_IDENTIFIER, 'showEntries'), params)
    cGui().setEndOfDirectory()


def _searchRequest(sSearchText, iPage=1, bFull=False, bIgnoreErrors=False):
    """Suchseite ueber das Formular der Seite (Rumpf an die Startseite wie im Browser) — die Suchadresse
    index.php?do=search liegt hinter einer Cloudflare-Pruefung. titleonly=3 sucht in den Titeln (die Volltextsuche
    deckelt nach Datum bei 50 Treffern), bFull=True ist der Rueckfall; Blaettern wie das list_submit-JS der Seite.
    """
    oRequest = cRequestHandler(URL_MAIN, ignoreErrors=bIgnoreErrors)
    oRequest.addParameters('do', 'search')
    oRequest.addParameters('subaction', 'search')
    oRequest.addParameters('story', sSearchText)
    if not bFull:
        oRequest.addParameters('titleonly', '3')
    if iPage > 1:
        oRequest.addParameters('search_start', str(iPage))
        oRequest.addParameters('result_from', str((iPage - 1) * 10 + 1))
    return oRequest


def _searchPages(sHtmlContent, iPage):
    """Seitenlage der Suche aus der Blaetterleiste: (hat Folgeseite, letzte Seite). Die Leiste fuehrt jede andere Seite
    als list_submit(N), die hoechste Zahl ist die letzte Seite; ohne Leiste gibt es nur diese eine. Der Vorwaerts-Link
    der Seite taugt nicht: er verschwindet ab Seite 5, obwohl es weitergeht.
    """
    aPages = set(int(x) for x in re.findall(r'list_submit\((\d+)\)', sHtmlContent))
    iLast = max(aPages | {iPage})
    return iLast > iPage, iLast


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    isTvshow = False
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
            # Suche ueber das Formular der Seite (_searchRequest). Folgeseiten melden Fehler nicht als Fenster,
            # dort gilt wie beim Blaettern „Kein Eintrag gefunden".
            oRequest = _searchRequest(sSearchText, iPage, bFull, sGui is not False or iPage > 1)
        else:
            # Adressen mit Leerzeichen oder Umlaut kommen aus dem Parameter-Durchlauf
            # unkodiert zurueck -> direkt vor dem Request kodieren (deckt auch die
            # Naechste-Seite-URL ab). Pfadstruktur bleibt erhalten.
            sRequestUrl = cParser.urlEncode(entryUrl, safe="/:?=&%#")
            # Eine Folgeseite (/page/N/) meldet Fehler nicht als Fenster: die Leiste der Seite zaehlt
            # manchmal eine Seite zu viel (404), dann gilt „Kein Eintrag gefunden" wie in der Suche
            bFolgeseite = bool(re.search(r'/page/\d+/?$', entryUrl))
            oRequest = cRequestHandler(sRequestUrl, ignoreErrors=(sGui is not False or bFolgeseite))
        sHtmlContent = oRequest.request()
        # Nur der Hauptteil wie in showRows: eine Karte der Seitenleiste (<aside) hat kein h3, das Muster liefe dort
        # bis zum naechsten h3 und ergaebe einen leeren Eintrag mit der Adresse „/"
        iAside = (sHtmlContent or '').find('<aside')
        isMatch, aResult = cParser.parse(sHtmlContent[:iAside] if iAside >= 0 else sHtmlContent, _ENTRY_PATTERN)
        if not sSearchText:
            break
        if not isMatch and iPage == 1 and not bFull and sHtmlContent and sHtmlContent not in REQUEST_ERRORS:
            # Die Titelsuche kennt den Begriff nicht: einmal die Volltextsuche fragen (Umlaut-Schreibweisen,
            # Begriffe nur in der Beschreibung). Nur nach einer echten Antwort — nach einem Fehler kaeme das
            # Fenster sonst zweimal.
            bFull = True
            continue
        if not isMatch:
            break
        # Titelfilter wie an allen Filterstellen (cParser.searchTitle, normalisiert)
        aResult = [row for row in aResult if cParser.searchTitle(sSearchText, row[2])]
        bNext, iLast = _searchPages(sHtmlContent, iPage)
        if aResult or sGui or not bNext:
            break
        # Seite nach dem Titelfilter leer, aber die Leiste fuehrt eine Folgeseite: gleich weiterblaettern statt
        # leere Seiten zu zeigen. Nur in der Einzelsuche, die globale Suche bleibt bei Seite 1.
        iPage += 1
    if not isMatch:
        if not sGui: oGui.showInfo()
        return

    iShown, isTvshow = _addEntries(oGui, params, [_entry(*aMatch) for aMatch in aResult])
    if sGui:
        return
    if sSearchText:
        # Suche: eine Seite je Aufruf, die Folgeseite ueber den Weiter-Eintrag mit Begriff, Seitenzahl und
        # Rueckfall-Marker — gebaut wird immer aus dem rohen Begriff, nie aus einer fertigen Adresse.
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
        isMatchNextPage, sNextUrl = cParser.parseSingleResult(sHtmlContent, 'href="([^"]+)">›</a></div>')
        # Seitenlage fuer den Weiter-Eintrag: die hoechste Zahl der Leiste ist das Listenende (bei langen Listen
        # hinter der „…"-Auslassung), die aktive Seite steht als <span>. \s* zwischen den schliessenden div: die
        # Leiste kommt mit CRLF — ohne lief das Muster in den naechsten Block und nahm die Sternwertung mit.
        sPageInfo = ''
        isMatchSiteSearch, sHtmlContainer = cParser.parseSingleResult(sHtmlContent, r'class="pagination(.*?)</div>\s*</div>')
        if isMatchSiteSearch:
            isMatchCur, sCurrent = cParser.parseSingleResult(sHtmlContainer, r'<span[^>]*>(\d+)</span>')
            aPages = [int(x) for x in re.findall(r'>(\d{1,6})<', sHtmlContainer)]
            if isMatchCur and aPages:
                sPageInfo = cGui.pageInfo(sCurrent, max(aPages))
                # Auf der letzten Seite fuehrt die Seite den Vorwaerts-Pfeil auf eine Seite, die es nicht gibt (404):
                # weiter nur, solange die aktive Seite unter der hoechsten Zahl der Leiste liegt
                if int(sCurrent) >= max(aPages):
                    isMatchNextPage = False
        if isMatchNextPage:
            params.setParam('sUrl', sNextUrl)
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', params, sPageInfo)
    oGui.setView('tvshows' if isTvshow else 'movies')
    oGui.setEndOfDirectory()


def _entry(sInfo, sUrl, sName, sDummy):
    """Ein Treffer des Listenmusters als (Adresse, Name, Bild, Jahr, Qualitaet). Der Name ohne den Leerraum des
    Markups: die Seitenleiste fuehrt ihn ohne, und Kodi fuehrt Gesehen-Haken je Adresse."""
    isThumbnail, sThumbnail = cParser.parseSingleResult(sInfo, 'data-src="([^"]+)')
    # Jahr im movie-meta-Block hinter dem Kalender-Symbol, Qualitaet als Plakette im Cover (movie-quality).
    isYear, sYear = cParser.parseSingleResult(sDummy, r'fa-calendar-o[^>]*></i>\s*(\d{4})\s*<')
    isQuality, sQuality = cParser.parseSingleResult(sInfo, r'movie-quality">\s*([^<]+?)\s*<')
    return (sUrl, sName.strip(), _thumbnail(sThumbnail) if isThumbnail else '', sYear if isYear else '',
            sQuality if isQuality else '')


def _thumbnail(sThumbnail):
    """data-src ist ein Pfad mit fuehrendem Schraegstrich, URL_MAIN endet auf einen — ohne lstrip entstand
    ".../" + "/uploads/…" (doppelter Schraegstrich in jedem Cover)."""
    return sThumbnail if sThumbnail.startswith('http') else URL_MAIN + sThumbnail.lstrip('/')


def _addEntries(oGui, params, aEntries):
    """Eintraege (Adresse, Name, Bild, Jahr, Qualitaet) in die Liste; liefert (Zahl, letzter Eintrag Serie?)."""
    total = len(aEntries)
    iShown = 0
    isTvshow = False
    # Keine Sprachlogik: die Seite ist deutsch, englische Fassungen tragen „English*" im Titel, und je Hoster
    # nennt die Seite keine Sprache (Sprachlogik nur, wo das Label der Seite sie hergibt).
    for sUrl, sName, sThumbnail, sYear, sQuality in aEntries:
        isTvshow = True if 'taffel' in sName else False
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if sYear:
            oGuiElement.setYear(sYear)
        if sQuality:
            oGuiElement.setQuality(sQuality)
        params.setParam('entryUrl', sUrl)
        params.setParam('sName', sName)
        params.setParam('sThumbnail', sThumbnail)
        oGui.addFolder(oGuiElement, params, isTvshow, total)
        iShown += 1
    return iShown, isTvshow


def _rows(sHtmlContent):
    """Reihen der Startseite in Seitenfolge als [(Name, Eintraege wie _entry)]: die Reihen unter den Ueberschriften,
    dann die Listen der Seitenleiste (Reiter mit gleicher Liste ein Ordner, Titel aus den Reihen wie dort). Der
    Slider oben (die Titel der Kino-Reihe) und die Kategorien fallen weg."""
    sHtmlContent = sHtmlContent or ''
    iAside = sHtmlContent.find('<aside')
    sMain, sAside = (sHtmlContent[:iAside], sHtmlContent[iAside:]) if iAside >= 0 else (sHtmlContent, '')
    aHeads = list(_RE_ROW_HEAD.finditer(sMain))
    aRows = []
    for i, mHead in enumerate(aHeads):
        sBlock = sMain[mHead.end():aHeads[i + 1].start() if i + 1 < len(aHeads) else len(sMain)]
        isMatch, aResult = cParser.parse(sBlock, _ENTRY_PATTERN)
        sLabel = cUtil.unescape(cUtil.removeHtmlTags(mHead.group(1))).strip()
        if sLabel and isMatch:
            aRows.append((sLabel, [_entry(*aMatch) for aMatch in aResult]))
    dKnown = dict((aEntry[0], aEntry) for sLabel, aEntries in aRows for aEntry in aEntries)
    for sWidget in _RE_WIDGET.findall(sAside):
        mHead = _RE_WIDGET_HEAD.search(sWidget)
        sLabel = cUtil.unescape(cUtil.removeHtmlTags(mHead.group(1))).strip() if mHead else ''
        aTabs = [(cUtil.unescape(cUtil.removeHtmlTags(sTab)).strip(), sWidget.find('id="%s"' % sId))
                 for sId, sTab in _RE_WIDGET_TAB.findall(sWidget)]
        aTabs = sorted((t for t in aTabs if t[1] >= 0), key=lambda t: t[1]) or [('', 0)]
        aLists = []
        for i, (sTab, iPos) in enumerate(aTabs):
            isMatch, aResult = cParser.parse(sWidget[iPos:aTabs[i + 1][1] if i + 1 < len(aTabs) else len(sWidget)],
                                             _WIDGET_ITEM_PATTERN)
            aEntries = []
            for sInfo, sUrl, sTitle in aResult if isMatch else []:
                mTitle = re.match(r'(.*?)\s*\((\d{4})\)$', sTitle.strip())
                isThumbnail, sThumbnail = cParser.parseSingleResult(sInfo, 'data-src="([^"]+)')
                aEntries.append(dKnown.get(sUrl) or (sUrl, mTitle.group(1) if mTitle else sTitle.strip(),
                                                     _thumbnail(sThumbnail) if isThumbnail else '',
                                                     mTitle.group(2) if mTitle else '', ''))
            if aEntries:
                aLists.append((sTab, aEntries))
        if sLabel and aLists and all(aList[1] == aLists[0][1] for aList in aLists):
            aRows.append((sLabel, aLists[0][1]))
        elif sLabel:
            aRows.extend(('%s (%s)' % (sLabel, sTab) if sTab else sLabel, aEntries) for sTab, aEntries in aLists)
    return aRows


def showRows():
    """Startseite: je Reihe der Seite ein Ordner (Name aus dem Markup), mit dem Bild ihres ersten Titels."""
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    aRows = _rows(cRequestHandler(sUrl).request())
    if not aRows:
        cGui().showInfo()
        return
    for sLabel, aEntries in aRows:
        params = ParameterHandler()
        params.setParam('sUrl', sUrl)
        params.setParam('sRow', sLabel)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showRowEntries')
        if aEntries[0][2]:
            oGuiElement.setThumbnail(aEntries[0][2])
        cGui().addFolder(oGuiElement, params)
    cGui().setEndOfDirectory()


def showRowEntries():
    """Die Titel EINER Reihe der Startseite (keine Alle-Links: Kino, Filme und Serien stehen im Menue); die Seite
    kommt aus dem Cache."""
    params = ParameterHandler()
    aEntries = []
    for sLabel, aRowEntries in _rows(cRequestHandler(params.getValue('sUrl')).request()):
        if sLabel == params.getValue('sRow'):
            aEntries = aRowEntries
            break
    if not aEntries:
        cGui().showInfo()
        return
    _addEntries(cGui(), params, aEntries)
    cGui().setView('tvshows' if all('taffel' in aEntry[1] for aEntry in aEntries) else 'movies')
    cGui().setEndOfDirectory()


def showSeasons():
    """Staffel-Ebene: die Seite legt je Staffel eine eigene Seite an (intern immer "serie-1_N", echte Staffel im
    Titel), devideosrc liefert die ganze Serie. Hat devideosrc mehr Staffeln, ist es das Rueckgrat und die nativen
    Hoster kommen in die passende Staffel (showEpisodes).
    """
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')
    sName = params.getValue('sName') if params.exist('sName') else ''
    sThumbnail = params.getValue('sThumbnail') if params.exist('sThumbnail') else ''
    # Serienname ohne " - Staffel N" (die Seite fuehrt je Staffel einen eigenen Eintrag)
    sShowName = re.sub(r'\s*-\s*Staffel\s+\d+.*$', '', sName or '').strip()
    sHtmlContent = cRequestHandler(entryUrl).request()

    _, aNativeInternal = cParser.parse(sHtmlContent, r'<li id="serie-(\d+)_\d+">')
    nativeInternal = sorted(set(aNativeInternal), key=int) if aNativeInternal else []

    sImdbId = platformImdbId(sHtmlContent)
    aDevideosrc = resolveDevideosrcSerial(sImdbId, referer=entryUrl, siteHtml=sHtmlContent) if sImdbId else []
    devideosrcSeasons = sorted(set(ep['season'] for ep in aDevideosrc))

    if devideosrcSeasons and len(devideosrcSeasons) > len(nativeInternal):
        seasons = [str(s) for s in devideosrcSeasons]
    elif nativeInternal:
        isTitleSeason, sTitleSeason = cParser.parseSingleResult(sName, r'[Ss]taffel\s*(\d+)')
        if len(nativeInternal) == 1 and isTitleSeason:
            seasons = [sTitleSeason]
        else:
            seasons = nativeInternal
    elif devideosrcSeasons:
        seasons = [str(s) for s in devideosrcSeasons]
    else:
        seasons = []

    if not seasons:
        cGui().showInfo()
        return

    if len(seasons) == 1:
        showEpisodes(staffel=seasons[0], htmlContent=sHtmlContent, devideosrcEpisodes=aDevideosrc)
        return

    for sStaffel in seasons:
        oGuiElement = cGuiElement(cConfig().getLocalizedString(30512) + ' %s' % sStaffel, SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setMediaType('season')
        oGuiElement.setSeason(sStaffel)
        if sShowName: oGuiElement.setTVShowTitle(sShowName)
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        params.setParam('entryUrl', entryUrl)
        params.setParam('sName', sName)
        params.setParam('staffel', sStaffel)
        cGui().addFolder(oGuiElement, params, True)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes(staffel=None, htmlContent=None, devideosrcEpisodes=None):
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')
    sName = params.getValue('sName') if params.exist('sName') else ''
    sShowName = re.sub(r'\s*-\s*Staffel\s+\d+.*$', '', sName or '').strip()   # Serienname ohne " - Staffel N"
    sThumbnail = params.getValue('sThumbnail') if params.exist('sThumbnail') else ''
    sStaffel = staffel if staffel is not None else params.getValue('staffel')
    if htmlContent is not None:
        sHtmlContent = htmlContent
    else:
        sHtmlContent = cRequestHandler(entryUrl).request()

    # Native Episoden-Map {episode:int -> (linktext, hosterBlock)} (serie-INTERN_N).
    nativeMap = {}
    _, aInternal = cParser.parse(sHtmlContent, r'<li id="serie-(\d+)_\d+">')
    internalSeasons = sorted(set(aInternal), key=int) if aInternal else []
    isTitleSeason, sTitleSeason = cParser.parseSingleResult(sName, r'[Ss]taffel\s*(\d+)')
    sInternalForThis = None
    if len(internalSeasons) == 1:
        sRealOfPage = sTitleSeason if isTitleSeason else internalSeasons[0]
        if str(sRealOfPage) == str(sStaffel):
            sInternalForThis = internalSeasons[0]
    elif str(sStaffel) in internalSeasons:
        sInternalForThis = str(sStaffel)
    if sInternalForThis is not None:
        pattern = r'<li id="serie-' + re.escape(sInternalForThis) + r'_(\d+)"><a href="#">([^<]+)</a>\s*<ul[^>]*>(.*?)</ul>\s*</li>'
        isNat, aNat = cParser.parse(sHtmlContent, pattern)
        if isNat:
            for sEp, sTxt, sBlock in aNat:
                nativeMap[int(sEp)] = (sTxt.strip(), sBlock)

    # devideosrc-Folgen dieser Staffel: von showSeasons durchgereicht (auch eine LEERE Liste — sonst fragt ein
    # Klick die Plattform zweimal und zahlt bei einem Ausfall zweimal den Timeout), beim Staffel-Ordner selbst laden.
    if devideosrcEpisodes is not None:
        aDevideosrc = list(devideosrcEpisodes)
    else:
        sImdbId = platformImdbId(sHtmlContent)
        aDevideosrc = resolveDevideosrcSerial(sImdbId, referer=entryUrl, siteHtml=sHtmlContent) if sImdbId else []
    devideosrcMap = {ep['episode']: ep for ep in aDevideosrc if str(ep['season']) == str(sStaffel)}

    if not nativeMap and not devideosrcMap:
        cGui().showInfo()
        return

    # Beschreibung: der volle Text aus dem Seitenkoerper. Das Kurzfeld im Seitenkopf schneidet ab und haengt bei
    # kurzem Text Anfang, Bildpfad, Jahr oder Namen an — es bleibt der Rueckfall, dann ohne den Bildpfad-Anhang.
    isDesc, sDesc = cParser.parseSingleResult(sHtmlContent, r'<p class="fs-story">(.{0,8000}?)</p>\s*(?:</p>\s*)?<div')
    if isDesc:
        sDesc = re.sub(r'(?:\s*<(?:/?p|br)\b[^>]*>\s*)+', ' ', sDesc).strip()
    if not isDesc or not sDesc:
        isDesc, sDesc = cParser.parseSingleResult(sHtmlContent, '"description"[^>]content="([^"]+)')
        if isDesc:
            sDesc = re.split(r'\s+/uploads/\S+', sDesc)[0].strip()
    allEps = sorted(set(devideosrcMap.keys()) | set(nativeMap.keys()))
    total = len(allEps)
    for iEp in allEps:
        devideosrcEp = devideosrcMap.get(iEp)
        sTxt, sBlock = nativeMap.get(iEp, ('', ''))
        # Eine Form auf allen Sites ("S01E05 - Titel", cParser.episodeLabel): der Titel kommt von der Plattform,
        # sonst der Linktext der Seite — der ist ein Platzhalter ("Episoden 5") und faellt dort weg
        sLabel = cParser.episodeLabel(sStaffel, iEp, devideosrcEp['title'] if devideosrcEp else sTxt)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showHosters')
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if isDesc:
            oGuiElement.setDescription(sDesc)
        oGuiElement.setMediaType('episode')
        oGuiElement.setSeason(str(sStaffel))
        oGuiElement.setEpisode(str(iEp))
        if sShowName: oGuiElement.setTVShowTitle(sShowName)
        params.setParam('entryUrl', entryUrl)
        params.setParam('hosterBlock', sBlock)
        params.setParam('devideosrc_url', packSourceUrls(devideosrcEp['urls']) if devideosrcEp else '')
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def showHosters():
    hosters = []
    params = ParameterHandler()
    # Serie: showEpisodes hat hosterBlock (nativ) und/oder devideosrc_url gesetzt.
    # Movie: keiner der beiden -> Movie-Page laden.
    sHosterBlock = params.getValue('hosterBlock') if params.exist('hosterBlock') else ''
    sDevideosrcUrls = params.getValue('devideosrc_url') if params.exist('devideosrc_url') else ''

    if sHosterBlock or sDevideosrcUrls:
        # Merge-Pfad: native data-link Hoster + devideosrc-Adressen (alle Quellen der
        # Folge, gepackter Parameter) zusammenlegen.
        aNativeRaw = []
        if sHosterBlock:
            isMatch, aNativeRaw = cParser.parse(sHosterBlock, r'data-link="([^"]+)"')
            if not isMatch:
                aNativeRaw = []
        hosters = buildMergedHosters(aNativeRaw, sDevideosrcUrls, referer=URL_MAIN)
        if hosters:
            hosters.append('getHosterUrl')
        return hosters

    # Movie-Pfad: Hoster direkt von der Movie-Page.
    sHtmlContent = cRequestHandler(params.getValue('entryUrl'), caching=False).request()
    isMatch, aResult = cParser.parse(sHtmlContent, 'link="([^"]+)')
    if isMatch:
        aResult = expandHosterList(aResult, referer=URL_MAIN)
        for sUrl in aResult:
            hoster = buildHosterFromUrl(sUrl)
            if hoster:
                hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.hdfilme.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.hdfilme.lastSearchText', sSearchText)
    # Das Verzeichnis schliesst showEntries selbst ab — so wie bei jeder
    # Weiter-Seite der Suche, die Kodi direkt dort aufruft.
    _search(False, sSearchText)


def _search(oGui, sSearchText):
    showEntries(False, oGui, sSearchText)
