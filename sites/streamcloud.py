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
from resources.lib.wrappers.devideosrc import resolveDevideosrcSerial, expandHosterList, buildHosterFromUrl, platformImdbId, platformMovieUrl, packSourceUrls, unpackSourceUrls
from resources.lib.tools import cParser, cUtil
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'streamcloud'
SITE_NAME = 'Streamcloud'
SITE_ICON = 'streamcloud.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'streamcloud.ws')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

# Die Seite ist eine Next.js-App: Adressen ohne Schraegstrich am Ende (alte DLE-Pfade leiten weiter), Karten statt
# DLE-Kurzmeldungen; der Player bettet die Plattform ein (DEVIDEOSRC, Wrapper devideosrc).
URL_MAIN = 'https://' + DOMAIN + '/'
URL_MAINPAGE = URL_MAIN + 'streamcloud'
URL_KINO = URL_MAIN + 'kinofilme'
# Trends: eine Uebersichtsseite wie die Startseite (Kartenliste „Trends heute" und Reihen); in der Navigation der
# Seite heisst der Punkt „Trending".
URL_TRENDS = URL_MAIN + 'trends'
# Charts: Reiter der Seite (Alles, Filme, Serien) mit Rangliste und weiteren Abschnitten (Groesster Sprung).
URL_CHARTS = URL_MAIN + 'top-charts'
# Reihen ohne Karten im HTML (nachgeladen oder breite Karten) liefert /api/riga?i=<Platz der Reihe> als JSON.
URL_ROW_API = URL_MAIN + 'api/riga?i=%d'
# Die Gesamtlisten kommen ueber /discover: dieselben Titel in derselben Reihenfolge wie /filme bzw. /serien, aber
# mit „Seite x von y" — /filme und /serien nennen ihr Ende nicht.
URL_MOVIES = URL_MAIN + 'discover?t=movie&sort=neu'
URL_SERIES = URL_MAIN + 'discover?t=tv&sort=neu'
URL_DISCOVER = URL_MAIN + 'discover'
URL_GENRE = URL_MAIN + 'discover?g=%s&sort=neu'
# Suche zuerst ueber den Textfilter von /discover: Wortfolge am Stueck in Titel und Originaltitel, blaettert —
# deshalb dort kein Titelfilter (er wuerfe die Originaltitel-Treffer weg). Findet /discover nichts (die Wortfolge
# muss zeichengleich stehen), einmal /suche: ODER ueber die Woerter, ohne Folgeseite, mit cParser.searchTitle.
URL_SEARCH = URL_MAIN + 'discover?q=%s'
URL_SEARCH_ANY = URL_MAIN + 'suche?q=%s'
# Jahr: /jahr/<JJJJ> listet die Titel eines Jahres mit „Seite x von y". Eine Uebersicht aller Jahre gibt es nicht
# (/jahr antwortet 404), deshalb die Eingabe wie bei AniWorld und SerienStream.
URL_YEAR = URL_MAIN + 'jahr/%s'


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.streamcloud.lastSearchText')
    xbmcgui.Window(10000).clearProperty('xstream.streamcloud.lastYear')
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAINPAGE)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30881), SITE_IDENTIFIER, 'showRows'), params)  # Startseite
    params = ParameterHandler()
    params.setParam('sUrl', URL_KINO)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30501), SITE_IDENTIFIER, 'showEntries'), params)  # Latest Releases
    params = ParameterHandler()
    params.setParam('sUrl', URL_MOVIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showEntries'), params)  # Movies
    params = ParameterHandler()
    params.setParam('sUrl', URL_CHARTS)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30926), SITE_IDENTIFIER, 'showCharts'), params)  # Charts
    params = ParameterHandler()
    params.setParam('sUrl', URL_TRENDS)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30555), SITE_IDENTIFIER, 'showRows'), params)  # Trends
    params = ParameterHandler()
    params.setParam('sUrl', URL_SERIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showEntries'), params)  # Series
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenre'))  # Categories
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30564), SITE_IDENTIFIER, 'showYearSearch'))  # Year
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Search
    cGui().setEndOfDirectory()


# Karte (Listen, Reihen der Startseite, Entdecken): <a class="cv" href="/filme/<id>-<slug>" title="Name" …> mit
# <div class="cv-art"><img src="…">, <div class="cv-t">Name</div> und <div class="cv-m">Jahr · ★ Wertung</div>.
# Film oder Serie steht in der Adresse (/filme/ bzw. /serie/) — kein Abruf der Detailseite.
_RE_CARD = re.compile(r'<a class="cv" href="([^"]+)" title="([^"]*)"[^>]*>(.*?)</a>', re.S)
_RE_CARD_TYPE = re.compile(r'^(?:https?://[^/]+)?/(filme|serie)/')
_RE_CARD_IMG = re.compile(r'<img[^>]+src="([^"]+)"')
_RE_CARD_META = re.compile(r'class="cv-m">(.*?)</div>', re.S)
# Uebersichtsseiten (Startseite, Trends): jede Reihe eine <section class="rail"> mit <h2 class="rail-title">,
# ueber die Section begrenzt (sonst liefe die letzte Reihe ins Dokumentende); dazu eine Kartenliste
# <div class="grid"> unter <h1 class="sec-t">, sie endet an der ersten Reihe bzw. am Ende von <main>.
_RE_RAIL = re.compile(r'<section class="rail">(.*?)</section>', re.S)
_RE_RAIL_HEAD = re.compile(r'<h2 class="rail-title">(.*?)</h2>', re.S)
_RE_RAIL_MORE = re.compile(r'<a class="rail-more" href="([^"]*)"')
_RE_GRID = re.compile(r'<div class="grid">(.*?)(?=<section\b|</main>)', re.S)
_RE_GRID_HEAD = re.compile(r'<h1 class="sec-t">(.*?)</h1>', re.S)
# Seitenlage und Vorwaerts-Link der Listen: <p class="conta">… · Seite 1 von N</p> und <div class="carica">…<a
# href="/discover?…&amp;page=2">weitere Titel</a></div> — auf der letzten Seite fehlt der Link.
_RE_CONTA = re.compile(r'<p class="conta">(.*?)</p>', re.S)
_RE_PAGES = re.compile(r'Seite\s*(\d+)\s*von\s*(\d+)')
_RE_MORE = re.compile(r'<div class="carica">(.*?)</div>', re.S)
_RE_HREF = re.compile(r'href="([^"]+)"')
# Genres im Filter der Entdecken-Seite (<select name="g">; Name und Kennung von der Seite)
_RE_GENRE_SELECT = re.compile(r'<select[^>]*name="g"[^>]*>(.*?)</select>', re.S)
_RE_OPTION = re.compile(r'<option[^>]*value="([^"]+)"[^>]*>([^<]+)</option>')
# Poster der Detailseite: <img class="sc-poster" src="https://img.<Domain>/t/p/w342/…">
_RE_DETAIL_COVER = re.compile(r'<img[^>]+class="sc-poster"[^>]+src="([^"]+)"')
# Charts: je Reiter <label for="lmv-<k>" class="lmv-lab …">Name<i>Zahl</i></label> und die Ansicht
# <div class="lmv-vista lmv-v-<k>"> mit Abschnitten (h2 lmv-h2); die Rangliste ist der Abschnitt mit dem Podest
# (lmv-podio): Platz 1 bis 3 als <a class="cw"> mit Platz (fi-rang), Szenenbild und Jahr (cw-m), danach Karten.
_RE_CHART_TAB = re.compile(r'<label for="lmv-([a-z]+)" class="lmv-lab[^"]*">(.*?)(?:<i>|</label>)', re.S)
_RE_CHART_SEZ = re.compile(r'<section class="lmv-sez">(.*?)</section>', re.S)
_RE_CHART_HEAD = re.compile(r'<h2 class="lmv-h2">(.*?)</h2>', re.S)
_RE_CHART_DECO = re.compile(r'<span class="lmv-fre">.*?</span>', re.S)
_RE_PODIUM = re.compile(r'<a class="cw" href="([^"]+)" title="([^"]*)"[^>]*>(.*?)</a>', re.S)
_RE_PODIUM_RANK = re.compile(r'class="fi-rang"[^>]*>(\d+)<')
_RE_PODIUM_META = re.compile(r'class="cw-m">(.*?)</span>', re.S)


def _absoluteUrl(sUrl):
    if sUrl.startswith('//'):
        return 'https:' + sUrl
    return sUrl if sUrl.startswith('http') else URL_MAIN.rstrip('/') + '/' + sUrl.lstrip('/')


def _requestUrl(sUrl):
    """Adresse unmittelbar vor dem Abruf kodieren (Leerzeichen, Umlaute) — im Parameter steht sie roh,
    schon kodierte Teile bleiben (`%` ist sicher)."""
    return cParser.urlEncode(sUrl, safe="/:?=&%#")


def _cards(sHtmlContent):
    """Karten in Seitenreihenfolge als [(Adresse, Name, Bild, Jahr, Wertung, Serie?)], je Adresse einmal.
    Karten ohne Namen oder mit einer anderen Adresse als /filme/ bzw. /serie/ fallen weg."""
    aCards, aSeen = [], set()
    for sHref, sTitle, sInner in _RE_CARD.findall(sHtmlContent or ''):
        sHref = cUtil.unescape(sHref)
        mType = _RE_CARD_TYPE.match(sHref)
        sName = cUtil.unescape(sTitle).strip()
        if not mType or not sName:
            continue
        sUrl = _absoluteUrl(sHref)
        if sUrl in aSeen:
            continue
        aSeen.add(sUrl)
        mImg = _RE_CARD_IMG.search(sInner)
        sThumb = _absoluteUrl(cUtil.unescape(mImg.group(1))) if mImg else ''
        mMeta = _RE_CARD_META.search(sInner)
        sMeta = cUtil.removeHtmlTags(mMeta.group(1)) if mMeta else ''
        mYear = re.search(r'\b(\d{4})\b', sMeta)
        mRating = re.search(r'★\s*(\d+(?:[.,]\d+)?)', sMeta)
        aCards.append((sUrl, sName, sThumb, mYear.group(1) if mYear else '',
                       mRating.group(1).replace(',', '.') if mRating else '', mType.group(1) == 'serie'))
    return aCards


def _addCards(oGui, params, aCards):
    """Die Karten als Eintraege: Serie → showSeasons (Ordner), Film → showHosters (abspielbar)."""
    total = len(aCards)
    for sUrl, sName, sThumb, sYear, sRating, isTvshow in aCards:
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setThumbnail(sThumb)
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        if sYear:
            oGuiElement.setYear(sYear)
        if sRating:
            oGuiElement.addItemValue('rating', sRating)
        params.setParam('entryUrl', sUrl)
        params.setParam('sName', sName)
        params.setParam('sThumbnail', sThumb)
        oGui.addFolder(oGuiElement, params, isTvshow, total)


def _rows(sHtmlContent):
    """Reihen einer Uebersichtsseite in Seitenreihenfolge als [(Name, Karten, Platz)], Name und Einteilung aus dem
    Markup. Genre-Reihen (mehr-Link nach /genre/) fallen weg, Genre steht im Menue; eine Reihe ohne Karten im HTML
    (nachgeladen oder mit breiten Karten) steht mit ihrem Platz unter den Reihen, ihre Titel holt _apiRow."""
    sHtmlContent = sHtmlContent or ''
    aBlocks = []
    mGrid = _RE_GRID.search(sHtmlContent)
    mHead = _RE_GRID_HEAD.search(sHtmlContent)
    if mGrid and mHead and mHead.start() < mGrid.start():
        aBlocks.append((mGrid.start(), mHead.group(1), mGrid.group(1), None))
    for iRail, mRail in enumerate(_RE_RAIL.finditer(sHtmlContent)):
        mRailHead = _RE_RAIL_HEAD.search(mRail.group(1))
        mMore = _RE_RAIL_MORE.search(mRail.group(1))
        if mRailHead and not (mMore and mMore.group(1).startswith('/genre/')):
            aBlocks.append((mRail.start(), mRailHead.group(1), mRail.group(1), iRail))
    aRows = []
    for iPos, sHead, sBlock, iRail in sorted(aBlocks, key=lambda b: b[0]):
        sLabel = cUtil.unescape(cUtil.removeHtmlTags(sHead)).strip()
        aCards = _cards(sBlock)
        if sLabel and (aCards or iRail is not None):
            aRows.append((sLabel, aCards, iRail))
    return aRows


def _apiRow(iRail, sLabel):
    """Titel einer Reihe ohne Karten im HTML ueber die Schnittstelle der Seite, als Karten wie _cards; nur wenn die
    Antwort dieselbe Reihe nennt. Das Jahr wie auf der Karte aus deren Zeile (sotto; Serien je nach Seite mit Jahr
    oder „N Staffeln"), sonst truege derselbe Titel hier eine andere Adresse als in den Listen."""
    if iRail is None:
        return []
    aData = cRequestHandler(URL_ROW_API % iRail).requestJson()
    if not isinstance(aData, dict) or str(aData.get('titolo') or '').strip() != sLabel:
        return []
    aCards, aSeen = [], set()
    for item in aData.get('items') or []:
        if not isinstance(item, dict):
            continue
        sHref = str(item.get('href') or '')
        mType = _RE_CARD_TYPE.match(sHref)
        sName = str(item.get('title') or '').strip()
        if not mType or not sName or _absoluteUrl(sHref) in aSeen:
            continue
        aSeen.add(_absoluteUrl(sHref))
        mYear = re.search(r'\b(\d{4})\b', str(item.get('sotto') or ''))
        aCards.append((_absoluteUrl(sHref), sName, str(item.get('poster') or ''), mYear.group(1) if mYear else '',
                       str(item.get('voto') or '').replace(',', '.'), mType.group(1) == 'serie'))
    return aCards


def showRows():
    """Uebersichtsseite (Startseite, Trends): je Reihe der Seite ein Ordner, auch fuer die Reihen ohne Karten im HTML
    (deren Titel holt showRowEntries)."""
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    aRows = _rows(cRequestHandler(_requestUrl(sUrl)).request())
    if not aRows:
        cGui().showInfo()
        return
    for sLabel, aCards, iRail in aRows:
        params = ParameterHandler()
        params.setParam('sUrl', sUrl)
        params.setParam('sRow', sLabel)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showRowEntries')
        if aCards and aCards[0][2]:
            oGuiElement.setThumbnail(aCards[0][2])
        cGui().addFolder(oGuiElement, params)
    cGui().setEndOfDirectory()


def showRowEntries():
    """Die Titel EINER Reihe, so viele wie die Seite zeigt (keine Alle-Links: Filme, Serien und Genre stehen
    ohnehin im Menue). Die Uebersichtsseite kommt aus dem Cache."""
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    sRow = params.getValue('sRow')
    aCards = []
    for sLabel, aRowCards, iRail in _rows(cRequestHandler(_requestUrl(sUrl)).request()):
        if sLabel == sRow:
            aCards = aRowCards or _apiRow(iRail, sLabel)
            break
    if not aCards:
        cGui().showInfo()
        return
    params.setParam('sUrl', '')
    params.setParam('sRow', '')
    _addCards(cGui(), params, aCards)
    cGui().setView('tvshows' if all(c[5] for c in aCards) else 'movies')
    cGui().setEndOfDirectory()


def _chartLists(sHtmlContent):
    """Listen der Charts-Seite in Seitenfolge als [(Reiter, Reitername, Abschnitt, Rangliste?, Block)]: je Reiter
    (Alles, Filme, Serien) seine Abschnitte; die Rangliste ist der Abschnitt mit dem Podest."""
    sHtmlContent = sHtmlContent or ''
    aLists = []
    for sTab, sTabName in _RE_CHART_TAB.findall(sHtmlContent):
        sTabName = cUtil.unescape(cUtil.removeHtmlTags(sTabName)).strip()
        mView = re.search(r'<div class="lmv-vista lmv-v-%s">(.*?)(?=<div class="lmv-vista |</main>)' % re.escape(sTab),
                          sHtmlContent, re.S)
        if not sTabName or not mView:
            continue
        for sBlock in _RE_CHART_SEZ.findall(mView.group(1)):
            mHead = _RE_CHART_HEAD.search(sBlock)
            sSez = cUtil.unescape(cUtil.removeHtmlTags(_RE_CHART_DECO.sub('', mHead.group(1)))).strip() if mHead else ''
            if sSez:
                aLists.append((sTab, sTabName, sSez, 'lmv-podio' in sBlock, sBlock))
    return aLists


def _chartCards(sBlock, dPageCards, bCover=False):
    """Karten eines Charts-Abschnitts in Platzfolge wie _cards: erst das Podest, dann die Karten. Ein Podestplatz nimmt
    die Karte derselben Adresse von der Seite (dPageCards); fehlt sie, mit bCover das Poster der Detailseite (das
    Podest zeigt ein Szenenbild, die Adresse waere eine andere als in den Listen), sonst das Szenenbild."""
    aPodium, aMissing = [], []
    for sHref, sTitle, sInner in _RE_PODIUM.findall(sBlock):
        sHref = cUtil.unescape(sHref)
        mType = _RE_CARD_TYPE.match(sHref)
        sName = cUtil.unescape(sTitle).strip()
        if not mType or not sName:
            continue
        sUrl = _absoluteUrl(sHref)
        mRank = _RE_PODIUM_RANK.search(sInner)
        if sUrl in dPageCards:
            aCard = dPageCards[sUrl]
        else:
            mImg = _RE_CARD_IMG.search(sInner)
            mMeta = _RE_PODIUM_META.search(sInner)
            sMeta = cUtil.removeHtmlTags(mMeta.group(1)) if mMeta else ''
            mYear = re.search(r'\b(\d{4})\b', sMeta)
            aCard = (sUrl, sName, _absoluteUrl(cUtil.unescape(mImg.group(1))) if mImg else '',
                     mYear.group(1) if mYear else '', '', mType.group(1) == 'serie')
            aMissing.append(len(aPodium))
        aPodium.append((int(mRank.group(1)) if mRank else 99, len(aPodium), aCard))
    if bCover and aMissing:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(aMissing)) as oPool:
            aCovers = list(oPool.map(lambda sUrl: _detailCover(cRequestHandler(_requestUrl(sUrl)).request()),
                                     [aPodium[i][2][0] for i in aMissing]))
        for i, sCover in zip(aMissing, aCovers):
            if sCover:
                iRank, iPos, aCard = aPodium[i]
                aPodium[i] = (iRank, iPos, aCard[:2] + (sCover,) + aCard[3:])
    aCards = [c for iRank, iPos, c in sorted(aPodium)]
    aSeen = set(c[0] for c in aCards)
    for aCard in _cards(sBlock):
        if aCard[0] not in aSeen:
            aSeen.add(aCard[0])
            aCards.append(aCard)
    return aCards


def showCharts():
    """Charts: je Reiter der Seite (Alles, Filme, Serien) ein Ordner mit der Rangliste, danach die weiteren
    Abschnitte der Reiter (Groesster Sprung) als Ordner „Abschnitt (Reiter)"."""
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    sHtmlContent = cRequestHandler(_requestUrl(sUrl)).request()
    dPageCards = dict((c[0], c) for c in _cards(sHtmlContent))
    iShown = 0
    for sTab, sTabName, sSez, bRank, sBlock in sorted(_chartLists(sHtmlContent), key=lambda aList: not aList[3]):
        aCards = _chartCards(sBlock, dPageCards)
        if not aCards:
            continue
        params = ParameterHandler()
        params.setParam('sUrl', sUrl)
        params.setParam('sTab', sTab)
        params.setParam('sSez', sSez)
        oGuiElement = cGuiElement(sTabName if bRank else '%s (%s)' % (sSez, sTabName), SITE_IDENTIFIER,
                                  'showChartEntries')
        if aCards[0][2]:
            oGuiElement.setThumbnail(aCards[0][2])
        cGui().addFolder(oGuiElement, params)
        iShown += 1
    if not iShown:
        cGui().showInfo()
        return
    cGui().setEndOfDirectory()


def showChartEntries():
    """Die Titel EINER Liste der Charts-Seite (Reiter und Abschnitt); die Seite kommt aus dem Cache."""
    params = ParameterHandler()
    sHtmlContent = cRequestHandler(_requestUrl(params.getValue('sUrl'))).request()
    aCards = []
    for sTab, sTabName, sSez, bRank, sBlock in _chartLists(sHtmlContent):
        if sTab == params.getValue('sTab') and sSez == params.getValue('sSez'):
            aCards = _chartCards(sBlock, dict((c[0], c) for c in _cards(sHtmlContent)), True)
            break
    if not aCards:
        cGui().showInfo()
        return
    params.setParam('sUrl', '')
    params.setParam('sTab', '')
    params.setParam('sSez', '')
    _addCards(cGui(), params, aCards)
    cGui().setView('tvshows' if all(c[5] for c in aCards) else 'movies')
    cGui().setEndOfDirectory()


def showGenre():
    """Genres aus dem Filter der Entdecken-Seite („Alle Genres" ohne Kennung faellt weg), je Genre die Liste ueber
    /discover — neueste zuerst wie die Genre-Seiten der Seite, aber mit Seitenlage.
    """
    sHtmlContent = cRequestHandler(URL_DISCOVER).request()
    mSelect = _RE_GENRE_SELECT.search(sHtmlContent or '')
    aGenres = _RE_OPTION.findall(mSelect.group(1)) if mSelect else []
    if not aGenres:
        cGui().showInfo()
        return
    for sSlug, sName in aGenres:
        params = ParameterHandler()
        params.setParam('sUrl', URL_GENRE % sSlug)
        cGui().addFolder(cGuiElement(cUtil.unescape(sName).strip(), SITE_IDENTIFIER, 'showEntries'), params)
    cGui().setEndOfDirectory()


def showYearSearch():
    """Jahr eingeben wie bei AniWorld und SerienStream: Zahlenfeld, das Jahr bleibt in einer Fenster-Property, damit
    Kodi beim Zurueck aus einem Titel die Liste ohne neues Zahlenfeld aufbaut (load() leert sie). Die Liste baut
    showEntries — Seitenlage und Weiter wie bei Filme und Serien."""
    win = xbmcgui.Window(10000)
    sYear = win.getProperty('xstream.streamcloud.lastYear')
    if not sYear:
        sYear = str(cGui().showNumpad(numPadTitle=cConfig().getLocalizedString(30563)) or '').strip()
        if not sYear:
            return
        # Die Seite fuehrt Jahresseiten ab 1900 bis zwei Jahre voraus (davor und danach 404), zwei Jahre voraus steht
        # noch nichts: erlaubt bis ein Jahr voraus. Eine verworfene Eingabe wird gemeldet (kein Fehlerfenster).
        if not sYear.isdigit() or len(sYear) != 4 or not 1900 <= int(sYear) <= time.localtime().tm_year + 1:
            cGui().showInfo('xStream', cConfig().getLocalizedString(30563))
            return
        win.setProperty('xstream.streamcloud.lastYear', sYear)
    showEntries(URL_YEAR % sYear)


def _searchUrl(sSearchText, iPage=1):
    """Adresse einer Suchseite, immer aus dem ROHEN Begriff gebaut (Regel: roh im Parameter, kodiert
    am Abruf); die Folgeseiten blaettern ueber `page` wie der Vorwaerts-Link der Seite."""
    sUrl = URL_SEARCH % cParser.quote(sSearchText)
    if iPage > 1:
        sUrl += '&page=%d' % iPage
    return sUrl


def _searchAny(sSearchText, bQuiet):
    """Rueckfall der Suche ueber /suche (ODER, hoechstens 60 Titel, keine Folgeseite): nur Karten, deren
    Titel den Begriff enthaelt (cParser.searchTitle, Interpunktion und Umlaute angeglichen)."""
    sHtmlContent = cRequestHandler(_requestUrl(URL_SEARCH_ANY % cParser.quote(sSearchText)), ignoreErrors=bQuiet).request()
    return [c for c in _cards(sHtmlContent) if cParser.searchTitle(sSearchText, c[1])]


def _pages(sHtmlContent):
    """(aktuelle Seite, letzte Seite) aus „Seite x von y" der Zaehlzeile, sonst (0, 0) — Kinofilme nennt kein Ende."""
    mConta = _RE_CONTA.search(sHtmlContent or '')
    mPages = _RE_PAGES.search(cUtil.removeHtmlTags(mConta.group(1))) if mConta else None
    return (int(mPages.group(1)), int(mPages.group(2))) if mPages else (0, 0)


def _nextUrl(sHtmlContent):
    """Volle Adresse der Folgeseite aus dem Vorwaerts-Link „weitere Titel", sonst ''. Ist die Zahl der Titel ein
    Vielfaches von 60, bietet die Seite den Link auch auf der letzten Seite an (leere Folgeseite) — deshalb gilt er nur,
    solange die Zaehlzeile derselben Antwort eine weitere Seite nennt (ohne Zaehlzeile allein der Link).
    """
    iPage, iLast = _pages(sHtmlContent)
    if iLast and iPage >= iLast:
        return ''
    mMore = _RE_MORE.search(sHtmlContent or '')
    mHref = _RE_HREF.search(mMore.group(1)) if mMore else None
    return _absoluteUrl(cUtil.unescape(mHref.group(1))) if mHref else ''


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not sSearchText:
        # Weiter-Seite der Suche: Kodi ruft die Funktion neu auf, Begriff und Seitenzahl stehen dann
        # nur noch im Parameter
        sSearchText = params.getValue('sSearchText') or False
    iPage = 1
    if sSearchText:
        iPage = int(params.getValue('page') or 1)
        entryUrl = _searchUrl(sSearchText, iPage)
    elif not entryUrl:
        entryUrl = params.getValue('sUrl')
    # Eine Folgeseite der Suche meldet Fehler nicht als Fenster (wie beim Blaettern „Kein Eintrag
    # gefunden"), die globale Suche bleibt still
    oRequest = cRequestHandler(_requestUrl(entryUrl), ignoreErrors=(sGui is not False or iPage > 1))
    sHtmlContent = oRequest.request()
    aCards = _cards(sHtmlContent)
    bAny = False
    if not aCards and sSearchText and iPage == 1 and sHtmlContent and sHtmlContent not in REQUEST_ERRORS:
        # /discover fand die Wortfolge nicht (andere Schreibweise der Seite): einmal /suche, ohne Weiter
        aCards = _searchAny(sSearchText, sGui is not False)
        bAny = True
    if not aCards:
        if not sGui: oGui.showInfo()
        return
    # Listenadresse und Suchstand gehoeren nicht an die Eintraege (die Folgeseite bekommt sie unten neu)
    params.setParam('sUrl', '')
    params.setParam('sSearchText', '')
    params.setParam('page', '')
    _addCards(oGui, params, aCards)
    if sGui:
        return
    # Weiter nur mit dem Vorwaerts-Link der Seite als Beleg; die Suche traegt Begriff und Seitenzahl
    # (eine Seite je Aufruf, die globale Suche nur Seite 1), die Listen die Adresse der Folgeseite
    sNextUrl = '' if bAny else _nextUrl(sHtmlContent)
    if sNextUrl:
        nextParams = ParameterHandler()
        if sSearchText:
            nextParams.setParam('sSearchText', sSearchText)
            nextParams.setParam('page', iPage + 1)
        else:
            nextParams.setParam('sUrl', sNextUrl)
        oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', nextParams, cGui.pageInfo(*_pages(sHtmlContent)))
    oGui.setView('tvshows' if all(c[5] for c in aCards) else 'movies')
    oGui.setEndOfDirectory()


def _detailCover(sHtmlContent):
    """Volle Adresse des Posters aus dem Detail-HTML, sonst ''. Gebraucht, wenn kein Cover mitkommt
    (Aufruf ohne sThumbnail, z.B. alter Favorit) — die Detailseite ist dann ohnehin geladen."""
    mCover = _RE_DETAIL_COVER.search(sHtmlContent or '')
    return _absoluteUrl(cUtil.unescape(mCover.group(1))) if mCover else ''


def showSeasons():
    """Staffel-Ebene: die Serien kommen allein ueber die Plattform-API (resolveDevideosrcSerial; die IMDb-ID liest
    platformImdbId aus dem Plattform-Player der Detailseite). Bei genau einer Staffel direkt in die Episoden, HTML
    und Plattform-Folgen werden durchgereicht (kein zweiter Abruf).
    """
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')
    sName = params.getValue('sName') if params.exist('sName') else ''
    sThumbnail = params.getValue('sThumbnail')
    sHtmlContent = cRequestHandler(_requestUrl(entryUrl)).request()
    if not sThumbnail:
        # Kein Cover mitgekommen (z.B. alter Favorit): Poster der Detailseite, und als Parameter weiter,
        # damit auch der Klick auf eine Staffel es hat
        sThumbnail = _detailCover(sHtmlContent)
        if sThumbnail:
            params.setParam('sThumbnail', sThumbnail)
    aDevideosrc = []
    sImdbId = platformImdbId(sHtmlContent)
    if sImdbId:
        aDevideosrc = resolveDevideosrcSerial(sImdbId, referer=entryUrl, siteHtml=sHtmlContent)
    seasons = sorted(set(ep['season'] for ep in aDevideosrc))
    if not seasons:
        cGui().showInfo()
        return

    # Nur eine Staffel: Ordner-Ebene sparen, direkt in die Episoden.
    if len(seasons) == 1:
        showEpisodes(staffel=seasons[0], htmlContent=sHtmlContent, devideosrcEpisodes=aDevideosrc)
        return

    for iSeason in seasons:
        oGuiElement = cGuiElement(cConfig().getLocalizedString(30512) + ' %d' % iSeason, SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setMediaType('season')
        oGuiElement.setSeason(iSeason)
        if sName: oGuiElement.setTVShowTitle(sName)
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        params.setParam('entryUrl', entryUrl)
        params.setParam('staffel', str(iSeason))
        cGui().addFolder(oGuiElement, params, True)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes(staffel=None, htmlContent=None, devideosrcEpisodes=None):
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')
    sTVShowTitle = params.getValue('sName') if params.exist('sName') else ''
    sThumbnail = params.getValue('sThumbnail')
    # staffel/htmlContent/devideosrcEpisodes reicht showSeasons durch (eine Staffel), sonst kommt die Staffel
    # aus dem Parameter (Klick auf einen Staffel-Ordner = eigener Aufruf, die Plattform wird neu gefragt)
    if staffel is None and params.exist('staffel'):
        staffel = params.getValue('staffel')
    sStaffel = str(staffel) if staffel is not None else None
    sHtmlContent = htmlContent if htmlContent is not None else cRequestHandler(_requestUrl(entryUrl)).request()
    if devideosrcEpisodes is not None:
        aEpisodes = list(devideosrcEpisodes)
    else:
        sImdbId = platformImdbId(sHtmlContent)
        aEpisodes = resolveDevideosrcSerial(sImdbId, referer=entryUrl, siteHtml=sHtmlContent) if sImdbId else []
    if sStaffel is not None:
        aEpisodes = [ep for ep in aEpisodes if str(ep['season']) == sStaffel]
    if not aEpisodes:
        cGui().showInfo()
        return

    # Falls kein Parent-Thumbnail uebergeben (z.B. alter Favorit): Poster der Detailseite
    if not sThumbnail:
        sThumbnail = _detailCover(sHtmlContent)

    total = len(aEpisodes)
    for ep in aEpisodes:
        # Eine Form auf allen Sites ("S01E11 - Titel", cParser.episodeLabel) mit dem Folgentitel der Plattform
        oGuiElement = cGuiElement(cParser.episodeLabel(ep['season'], ep['episode'], ep['title']), SITE_IDENTIFIER, 'showHosters')
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        oGuiElement.setMediaType('episode')
        if sTVShowTitle: oGuiElement.setTVShowTitle(sTVShowTitle)
        oGuiElement.setSeason(ep['season'])
        oGuiElement.setEpisode(ep['episode'])
        params.setParam('entryUrl', entryUrl)
        # alle Quellen der Folge mitgeben (ein Parameter, packSourceUrls), damit showHosters() ohne
        # weiteren Abruf aufloest
        params.setParam('devideosrc_url', packSourceUrls(ep['urls']))
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def showHosters():
    # Endet ohne Hoster OHNE eigene Meldung: hoster.py meldet die leere Liste selbst mit „Stream //
    # Hoster nicht verfuegbar" (30141), eine eigene Meldung waere die zweite fuer denselben Klick.
    hosters = []
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sDevideosrcUrls = params.getValue('devideosrc_url') if params.exist('devideosrc_url') else ''

    # Folge: die Adressen kommen direkt aus showEpisodes (alle Quellen der Folge in einem Parameter,
    # unpackSourceUrls), kein Abruf der Seite noetig
    if sDevideosrcUrls:
        for sDevideosrcUrl in unpackSourceUrls(sDevideosrcUrls):
            _fixedUrl = ('https:' + sDevideosrcUrl) if sDevideosrcUrl.startswith('//') else sDevideosrcUrl
            sName = cParser.urlparse(_fixedUrl).split('.')[0].strip()
            if not cConfig().isBlockedHoster(sName)[0]:
                hosters.append({'link': _fixedUrl, 'name': sName, 'displayedName': sName})
        if hosters:
            hosters.append('getHosterUrl')
        return hosters

    # Film: die Plattform-Adresse der Detailseite (platformMovieUrl im Wrapper, hier das Player-iframe …/movie/<imdb>);
    # Laden und Aufloesen macht resolveDevideosrc() zentral (Token-Seite plus JSON-API der Plattform, ohne Cache)
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), caching=False).request()
    sPlatform = platformMovieUrl(sHtmlContent)
    if sPlatform:
        for sHosterUrl in expandHosterList([sPlatform], referer=URL_MAIN):
            hoster = buildHosterFromUrl(sHosterUrl)
            if hoster:
                hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.streamcloud.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.streamcloud.lastSearchText', sSearchText)
    # Das Verzeichnis schliesst showEntries selbst ab — so wie bei jeder Weiter-Seite der Suche, die
    # Kodi direkt dort aufruft.
    _search(False, sSearchText)


def _search(oGui, sSearchText):
    showEntries(_searchUrl(sSearchText), oGui, sSearchText)
