# -*- coding: utf-8 -*-
# Python 3

# Always pay attention to the translations in the menu!
# Sprachauswahl für Hoster enthalten.
# Heptamer - Suchfunktion überarbeitet

import ast
import re
import xbmcgui
from html import unescape
from urllib.parse import quote_plus, urljoin

from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'aniworld'
SITE_NAME = 'AniWorld'
SITE_ICON = 'aniworld.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'aniworld.to')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN
URL_POPULAR = URL_MAIN + '/beliebte-animes'
URL_NEW_EPISODES = URL_MAIN + '/neue-episoden'
URL_COLLECTIONS = URL_MAIN + '/sammlungen'
# Die Buchstabenleiste steht auf jeder Katalogseite; /animes fuehrt sie auch, laedt aber den ganzen Katalog
URL_CATALOG = URL_MAIN + '/katalog/A'
# Die erweiterte Suche fuehrt alle Genres als Chips, auch die ohne Reihe auf der Beliebt-Seite (Ger, Ecchi …)
URL_GENRES = URL_MAIN + '/suche'

# Sprachen der Hoster-Buttons (data-language-id): 1 Deutsch, 2 Japanisch mit englischen, 3 mit deutschen Untertiteln
LANG_LABELS = {'1': '(DE)', '2': '(JPN) Sub: (EN)', '3': '(JPN) Sub: (DE)'}
# Flaggen der Tabelle „Neue Episoden": die erste ist der Ton, eine zweite der Untertitel
FLAG_CODES = {'german': 'DE', 'japanese': 'JP', 'english': 'EN'}
# Reihenfolge der Sprachen im Label einer Folge: deutscher Ton zuerst, dann die Untertitel-Fassungen
LANG_ORDER = {'DE': 0, 'JP-DE': 1, 'JP-EN': 2}

_RE_CARD = re.compile(r'<a\b[^>]*\bhref="(/anime/[^"?#]+)"[^>]*>(.*?)</a>', re.S)
_RE_IMG = re.compile(r'<img\b[^>]*>')
_RE_NEXT = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*rel="next"')


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _titel(sName):
    """Titel aus dem Markup der Seite mit aufgeloesten Zeichenverweisen (&quot;, &lt;). Doppelte spitze
    Klammern werden zu « »: cGuiElement.setTitle streicht alles zwischen < und > als HTML-Tag, von
    „<<Titel>>" bliebe sonst nur „>".
    """
    return unescape(sName.replace('&lt;&lt;', '«').replace('&gt;&gt;', '»'))


def _text(sHtml):
    """Text eines Markup-Stuecks: Tags raus, Zeichenverweise aufgeloest, Leerraum zusammengefasst."""
    return ' '.join(_titel(re.sub(r'<[^>]+>', ' ', sHtml or '')).split())


def _siteUrl(sUrl):
    """Adresse der Seite mit der eingestellten Domain: die Seite verlinkt relativ, in der Blaetterleiste aber mit dem
    Host des Abrufs."""
    if not sUrl:
        return ''
    sPath = re.sub(r'^https?://[^/]+', '', unescape(sUrl))
    return URL_MAIN + (sPath if sPath.startswith('/') else '/' + sPath)


def _requestUrl(sUrl):
    # Kodiert unmittelbar vor dem Abruf, nie im Parameter; '%' bleibt sicher, damit kodierte Adressen nicht doppelt
    # kodiert werden.
    return cParser.urlEncode(sUrl, safe=':/?&=%#+')


def _cards(sBlock):
    """Titelkarten eines Abschnitts in Seitenreihenfolge: [(Adresse der Serie, Titel, Bild)]. Der Titel steht im alt
    des Bildes, in einem title-Attribut, im Titelelement der Karte (…__title) oder im Link der Ueberschrift; Links
    derselben Serie (auch auf eine Staffel) werden zusammengefuehrt."""
    aOrder, dCards = [], {}
    for sHref, sInner in _RE_CARD.findall(sBlock or ''):
        sUrl = re.sub(r'/staffel-\d+.*$', '', sHref)
        sTitle, sThumb = '', ''
        mImg = _RE_IMG.search(sInner)
        if mImg:
            for sAttr in ('data-src', 'src'):
                m = re.search(r'\s%s="([^"]+)"' % sAttr, mImg.group(0))
                if m and not m.group(1).startswith('data:'):
                    # Vorschaubild (channel/thumb) in der Groesse der Serienseite (channel/desktop), dieselbe Datei
                    sThumb = _siteUrl(m.group(1).replace('/channel/thumb/', '/channel/desktop/'))
                    break
            m = re.search(r'\salt="([^"]+)"', mImg.group(0))
            sTitle = m.group(1) if m else ''
        if not sTitle:
            m = re.search(r'\stitle="([^"]+)"', sInner) or re.search(r'class="[^"]*__title"[^>]*>(.*?)</span>', sInner, re.S)
            sTitle = re.sub(r'<[^>]+>', ' ', m.group(1) if m else sInner)
        sTitle = ' '.join(_titel(sTitle).split())
        if sUrl not in dCards:
            aOrder.append(sUrl)
            dCards[sUrl] = [sTitle, sThumb]
        else:
            dCards[sUrl] = [dCards[sUrl][0] or sTitle, dCards[sUrl][1] or sThumb]
    return [(_siteUrl(u), dCards[u][0], dCards[u][1]) for u in aOrder if dCards[u][0]]


def _addSeries(oGui, sUrl, sTitle, sThumb='', iTotal=0, sLabel=''):
    """Eintrag einer Serie (Klick: Staffeln). In die Adresse gehen nur Serienadresse und Name, das Bild der Liste
    nicht: die Staffeln nehmen das Poster der Serienseite, so traegt eine Folge auf jedem Weg dieselbe Adresse."""
    oGuiElement = cGuiElement(sLabel or sTitle, SITE_IDENTIFIER, 'showSeasons')
    oGuiElement.setMediaType('tvshow')
    oGuiElement.setTVShowTitle(sTitle)
    if sThumb:
        oGuiElement.setThumbnail(sThumb)
    params = ParameterHandler()
    params.setParam('sUrl', sUrl)
    params.setParam('sName', sTitle)
    oGui.addFolder(oGuiElement, params, True, iTotal)


def _sections(sHtmlContent):
    """Reihen einer Uebersichtsseite in Seitenreihenfolge: [(Name, Inhalt bis zur naechsten Ueberschrift)]. Der Name
    kommt von der Seite, ohne das Emoji davor."""
    aHeads = list(re.finditer(r'<(h[23])\b[^>]*>(.*?)</\1>', sHtmlContent or '', re.S))
    aOut = []
    for i, m in enumerate(aHeads):
        iEnd = aHeads[i + 1].start() if i + 1 < len(aHeads) else len(sHtmlContent)
        sName = re.sub(r'^\W+', '', _text(m.group(2)))
        if sName:
            aOut.append((sName, sHtmlContent[m.end():iEnd]))
    return aOut


def _pagerInfo(sHtmlContent):
    """Seitenlage fuer den Weiter-Eintrag: die Blaetterleiste (nav.pager) fuehrt die aktive Seite und die letzte als
    Link; einseitige Listen haben keine Leiste."""
    m = re.search(r'<nav class="pager"[^>]*>(.*?)</nav>', sHtmlContent or '', re.S)
    if not m:
        return ''
    mCurrent = re.search(r'is-current"[^>]*>(\d+)<', m.group(1))
    aPages = [int(x) for x in re.findall(r'[?&;]page=(\d+)', m.group(1))]
    if not mCurrent or not aPages:
        return ''
    return cGui.pageInfo(int(mCurrent.group(1)), max(aPages))


# ---------------------------------------------------------------------------
# Menue und Listen
# ---------------------------------------------------------------------------

def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.aniworld.lastSearchText')
    xbmcgui.Window(10000).clearProperty('xstream.aniworld.lastYear')
    # Menue wie serienstream. Neues (Animes, Staffeln, Episoden)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30554), SITE_IDENTIFIER, 'showNeues'), ParameterHandler())
    # Trends (Ranglisten der Startseite und der Beliebt-Seite)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30555), SITE_IDENTIFIER, 'showTrends'), ParameterHandler())
    # Genre
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenres'), ParameterHandler())
    # Jahr (Eingabe, /jahr/JJJJ)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30564), SITE_IDENTIFIER, 'showYearSearch'), ParameterHandler())
    # Kollektionen (die Seite nennt sie Sammlungen; 30543, damit der Block auf allen Seiten gleich heisst)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30543), SITE_IDENTIFIER, 'showCollectionsMenu'), ParameterHandler())
    # A-Z
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30814), SITE_IDENTIFIER, 'showGenericMenu'), ParameterHandler())
    # Suche
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'), ParameterHandler())
    cGui().setEndOfDirectory()


def showNeues():
    """Untermenue Neues: neue Animes der Startseite, neue Staffeln der Woche und neue Episoden."""
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30561), SITE_IDENTIFIER, 'showNewAnimes'), ParameterHandler())  # Animes
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30556), SITE_IDENTIFIER, 'showNewSeasons'), ParameterHandler())  # Staffeln
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30557), SITE_IDENTIFIER, 'showNewEpisodes'), ParameterHandler())  # Episoden
    cGui().setEndOfDirectory()


def _showCards(aCards):
    """Serienliste aus Karten (ohne Karten der Hinweis statt eines leeren Verzeichnisses)."""
    oGui = cGui()
    if not aCards:
        oGui.showInfo()
        return
    for sUrl, sTitle, sThumb in aCards:
        _addSeries(oGui, sUrl, sTitle, sThumb, len(aCards))
    oGui.setView('tvshows')
    oGui.setEndOfDirectory()


def _popularRow(sKey):
    """Karten der ersten Reihe der Beliebt-Seite, deren Name sKey enthaelt (Neue Staffeln, Meistgesehen)."""
    for sName, sBlock in _sections(cRequestHandler(URL_POPULAR).request()):
        if sKey in sName.lower():
            return _cards(sBlock)
    return []


def showNewSeasons():
    """Neue Staffeln diese Woche (Reihe der Beliebt-Seite; die Karte verlinkt die Staffel, der Klick fuehrt zur Serie)."""
    _showCards(_popularRow('staffel'))


def showMostWatched():
    """Meistgesehen gerade (Reihe der Beliebt-Seite)."""
    _showCards(_popularRow('meistgesehen'))


def _rankTabs(sHtml):
    """Reiter der Rangliste „Angesagt" der Startseite: [(Reiter-id, Name, Liste)], der Name ist das aria-label der
    Liste („Angesagt – Aktuell")."""
    aStarts = [(m.end(), m.group(1)) for m in re.finditer(r'<div\b[^>]*class="tab-pane[^"]*"[^>]*\sid="([^"]+)"', sHtml or '')]
    aOut = []
    for i, (iStart, sId) in enumerate(aStarts):
        iEnd = aStarts[i + 1][0] if i + 1 < len(aStarts) else len(sHtml)
        m = re.search(r'data-shelf-track\s+aria-label="([^"]+)"\s*>(.*?)</ul>', sHtml[iStart:iEnd], re.S)
        if m:
            aOut.append((sId, _text(m.group(1)), m.group(2)))
    return aOut


def _listCards(sHtml):
    """Bloecke von „Entdecken" der Startseite: [(Name, Liste)], je Block eine Ueberschrift und eine Liste."""
    return [(_text(sName), sList) for sName, sList in
            re.findall(r'class="v2-listcard__title"[^>]*>(.*?)</h3>\s*<ol\b[^>]*>(.*?)</ol>', sHtml or '', re.S)]


def showTrends():
    """Untermenue Trends wie bei serienstream: die Reiter von „Angesagt" und die Bloecke von „Entdecken" der Startseite
    (Namen von der Seite), dazu Meistgesehen und die Genre-Reihen der Beliebt-Seite."""
    oGui = cGui()
    sHtmlContent = cRequestHandler(URL_MAIN).request() or ''
    aRows = [('tab:' + sId, sName, sList) for sId, sName, sList in _rankTabs(sHtmlContent)]
    aRows += [('liste:' + sName, sName, sList) for sName, sList in _listCards(sHtmlContent)]
    for sSection, sName, sList in aRows:
        if not _cards(sList):
            continue
        params = ParameterHandler()
        params.setParam('sSection', sSection)
        oGui.addFolder(cGuiElement(sName, SITE_IDENTIFIER, 'showTrendSection'), params)
    oGui.addFolder(cGuiElement(cConfig().getLocalizedString(30560), SITE_IDENTIFIER, 'showMostWatched'), ParameterHandler())
    oGui.addFolder(cGuiElement(cConfig().getLocalizedString(30817), SITE_IDENTIFIER, 'showBeliebte'), ParameterHandler())
    oGui.setEndOfDirectory()


def showTrendSection():
    """Eine Liste von „Angesagt" (sSection tab:<Reiter-id>) oder „Entdecken" (liste:<Name>), Startseite aus dem Cache."""
    sSection = ParameterHandler().getValue('sSection') or ''
    sHtmlContent = cRequestHandler(URL_MAIN).request() or ''
    aCards = []
    if sSection.startswith('tab:'):
        aCards = next((_cards(sList) for sId, sName, sList in _rankTabs(sHtmlContent) if sId == sSection[4:]), [])
    elif sSection.startswith('liste:'):
        aCards = next((_cards(sList) for sName, sList in _listCards(sHtmlContent) if sName == sSection[6:]), [])
    _showCards(aCards)


def showNewAnimes():
    """Die Kacheln „Neu auf AniWorld" der Startseite (Reihe v2-shelf, Titel im v2-poster__title)."""
    oGui = cGui()
    sHtmlContent = cRequestHandler(URL_MAIN).request()
    m = re.search(r'>\s*Neu auf [^<]*</h2>(.*?)</ul>', sHtmlContent or '', re.S)
    aCards = _cards(m.group(1)) if m else []
    if not aCards:
        oGui.showInfo()
        return
    for sUrl, sTitle, sThumb in aCards:
        _addSeries(oGui, sUrl, sTitle, sThumb, len(aCards))
    oGui.setView('tvshows')
    oGui.setEndOfDirectory()


def showNewEpisodes():
    """Neue Episoden aus der Tabelle /neue-episoden: Serie mit Staffel/Folge und Sprache, der Klick fuehrt zu ihren
    Staffeln. Die Tabelle fuehrt je Sprache eine Zeile und keine Bilder (es bleibt das Logo der Seite)."""
    oGui = cGui()
    sHtmlContent = cRequestHandler(URL_NEW_EPISODES).request()
    # Eine Folge wird ein Eintrag mit allen Sprachen: die Zeilen fuehren zur selben Serie.
    aOrder, dRows = [], {}
    for sRow in re.findall(r'<tr\b[^>]*>(.*?)</tr>', sHtmlContent or '', re.S):
        m = re.search(r'href="((/anime/[^"/]+)/staffel-\d+/episode-\d+)"[^>]*>([^<]+)</a>', sRow)
        if not m:
            continue
        sTitle = _text(m.group(3))
        if not sTitle:
            continue
        # Badges (Staffel, Folge) und Flaggen (Ton, Untertitel) der Zeile; fehlt eines, faellt der Teil im Label weg
        sSE = ''.join(x.strip() for x in re.findall(r'bg-secondary">([^<]+)</span>', sRow)[:2])
        sLang = '-'.join(FLAG_CODES.get(x, x.upper()) for x in re.findall(r'icon-flag-([\w-]+)', sRow)[:2])
        if m.group(1) not in dRows:
            aOrder.append(m.group(1))
            dRows[m.group(1)] = (_siteUrl(m.group(2)), sTitle, sSE, [])
        if sLang and sLang not in dRows[m.group(1)][3]:
            dRows[m.group(1)][3].append(sLang)
    if not aOrder:
        oGui.showInfo()
        return
    for sKey in aOrder:
        sUrl, sTitle, sSE, aLang = dRows[sKey]
        aLang.sort(key=lambda x: LANG_ORDER.get(x, len(LANG_ORDER)))
        sLabel = sTitle + (' (%s)' % sSE if sSE else '') + (' [%s]' % ', '.join(aLang) if aLang else '')
        _addSeries(oGui, sUrl, sTitle, iTotal=len(aOrder), sLabel=sLabel)
    oGui.setView('tvshows')
    oGui.setEndOfDirectory()


def showBeliebte():
    """Beliebte Genres: die Genre-Reihen der Seite /beliebte-animes (Top-Animes je Genre, Namen von der Seite); Neue
    Staffeln und Meistgesehen stehen unter Neues und Trends."""
    oGui = cGui()
    sHtmlContent = cRequestHandler(URL_POPULAR).request()
    iShown = 0
    for sName, sBlock in _sections(sHtmlContent):
        if 'href="/genre/' not in sBlock or not _cards(sBlock):
            continue
        params = ParameterHandler()
        params.setParam('sSection', sName)
        oGui.addFolder(cGuiElement(sName, SITE_IDENTIFIER, 'showSection'), params)
        iShown += 1
    if not iShown:
        oGui.showInfo()
    oGui.setEndOfDirectory()


def showSection():
    """Animes einer Reihe der Beliebt-Seite (die Seite kommt aus dem HTML-Cache, die Reihe ueber ihren Namen)."""
    sSection = ParameterHandler().getValue('sSection')
    sHtmlContent = cRequestHandler(URL_POPULAR).request()
    aCards = []
    for sName, sBlock in _sections(sHtmlContent):
        if sName == sSection:
            aCards = _cards(sBlock)
            break
    _showCards(aCards)


def showGenres():
    """Alle Genres der Seite aus den Chips der erweiterten Suche (Name und Link auf die Genre-Seite), in Seitenreihenfolge.
    Eine Genre-Seite listet alle Animes des Genres (showCatalog)."""
    oGui = cGui()
    sHtmlContent = cRequestHandler(URL_GENRES).request()
    seen = set()
    for sAttrs, sName in re.findall(r'<a\b([^>]*\bclass="[^"]*\bsearch-chip\b[^"]*"[^>]*)>(.*?)</a>', sHtmlContent or '', re.S):
        m = re.search(r'href="(/genre/[^"?#]+)"', sAttrs)
        sName = _text(sName)
        if not m or not sName or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        params = ParameterHandler()
        params.setParam('sUrl', _siteUrl(m.group(1)))
        params.setParam('sName', sName)
        oGui.addFolder(cGuiElement(sName, SITE_IDENTIFIER, 'showCatalog'), params)
    if not seen:
        oGui.showInfo()
    oGui.setEndOfDirectory()


def showYearSearch():
    """Jahr-Suche: der Nutzer gibt ein Jahr ein, die Seite listet unter /jahr/JJJJ (eine Uebersicht aller Jahre
    fuehrt sie nicht). Die Jahresseite hat den Aufbau des Katalogs."""
    win = xbmcgui.Window(10000)
    sYear = win.getProperty('xstream.aniworld.lastYear')
    if not sYear:
        # Zahlenfeld statt Freitext; eine verworfene Eingabe wird gemeldet statt stumm abzubrechen.
        sYear = str(cGui().showNumpad(numPadTitle=cConfig().getLocalizedString(30563)) or '').strip()
        if not sYear:
            return
        # Kuenftige und leere Jahre liefert die Seite als leere Liste (Hinweis), keine Fehlerseite
        if not sYear.isdigit() or len(sYear) != 4 or int(sYear) < 1900:
            cGui().showInfo('xStream', cConfig().getLocalizedString(30563))
            return
        win.setProperty('xstream.aniworld.lastYear', sYear)
    showCatalog(URL_MAIN + '/jahr/' + sYear)


def showCatalog(entryUrl=False):
    """Animeliste einer Katalogseite: Genre (/genre/<slug>), Jahr (/jahr/JJJJ) und A-Z (/katalog/<Buchstabe>) — alle
    mit demselben Aufbau (Karten im Raster row g-3, Blaetterleiste nav.pager mit rel=next)."""
    oGui = cGui()
    params = ParameterHandler()
    sUrl = entryUrl if entryUrl else (params.getValue('sUrl') or '')
    if not sUrl:
        oGui.showInfo()
        return
    # Folgeseiten ohne Fehlerfenster: scheitert eine, kommt unten der Hinweis
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), ignoreErrors=bool(re.search(r'[?&]page=', sUrl))).request()
    m = re.search(r'class="row g-3">(.*?)(?:<nav class="pager"|<footer)', sHtmlContent or '', re.S)
    aCards = _cards(m.group(1)) if m else []
    for sSeriesUrl, sTitle, sThumb in aCards:
        _addSeries(oGui, sSeriesUrl, sTitle, sThumb, len(aCards))
    mNext = _RE_NEXT.search(sHtmlContent or '')
    if mNext and aCards:
        params = ParameterHandler()
        params.setParam('sUrl', _siteUrl(mNext.group(1)))
        oGui.addNextPage(SITE_IDENTIFIER, 'showCatalog', params, _pagerInfo(sHtmlContent))
    # Ohne Eintraege der Hinweis statt eines leeren Verzeichnisses (leere Jahre, Seite umgebaut)
    if not aCards:
        oGui.showInfo()
    oGui.setView('tvshows')
    oGui.setEndOfDirectory()


def showGenericMenu():
    """A-Z: die Buchstaben der Leiste einer Katalogseite, jeder auf seine Katalogseite (showCatalog)."""
    oGui = cGui()
    sHtmlContent = cRequestHandler(URL_CATALOG).request()
    m = re.search(r'class="alphabet-bar[^"]*"[^>]*>(.*?)</nav>', sHtmlContent or '', re.S)
    aLetters = re.findall(r'href="(/katalog/[^"]+)"[^>]*>\s*([^<]+?)\s*</a>', m.group(1)) if m else []
    for sLetterUrl, sLetter in aLetters:
        params = ParameterHandler()
        params.setParam('sUrl', _siteUrl(sLetterUrl))
        params.setParam('sName', sLetter)
        oGui.addFolder(cGuiElement(sLetter, SITE_IDENTIFIER, 'showCatalog'), params)
    if not aLetters:
        oGui.showInfo()
    oGui.setEndOfDirectory()


def showCollectionsMenu():
    """Untermenue Kollektionen: die Sammlungen der Seite in ihren vier Sortierungen."""
    oGui = cGui()
    for sLabel, sSort in [
        (cConfig().getLocalizedString(30562), 'content_updated_at'),
        ('Meiste Einträge', 'items'),
        ('Meiste Follower', 'followers'),
        ('A-Z', 'name'),
    ]:
        params = ParameterHandler()
        params.setParam('sUrl', URL_COLLECTIONS + '?sort=' + sSort)
        oGui.addFolder(cGuiElement(sLabel, SITE_IDENTIFIER, 'showCollections'), params)
    oGui.setEndOfDirectory()


def showCollections():
    """Sammlungen von /sammlungen: je Kachel (article.collection-tile) Name, Zahl der Eintraege und Bild."""
    oGui = cGui()
    params = ParameterHandler()
    sUrl = params.getValue('sUrl') or URL_COLLECTIONS
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), ignoreErrors=bool(re.search(r'[?&]page=', sUrl))).request()
    seen = set()
    for sTile in re.findall(r'<article class="collection-tile\b[^"]*"[^>]*>(.*?)</article>', sHtmlContent or '', re.S):
        m = re.search(r'href="(/sammlung/[^"]+)"[^>]*>([^<]+)</a>', sTile)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        sTitle = _text(m.group(2))
        # "5 Einträge · 2 Follower" -> "5 Einträge"
        mInfo = re.search(r'collection-tile__stats">([^<]*)', sTile)
        sInfo = _text(mInfo.group(1)) if mInfo else ''
        mImg = re.search(r'collection-tile__poster.*?<img\b[^>]*\sdata-src="([^"]+)"', sTile, re.S)
        oGuiElement = cGuiElement('%s (%s)' % (sTitle, sInfo) if sInfo else sTitle, SITE_IDENTIFIER, 'showCollectionEntries')
        if mImg:
            oGuiElement.setThumbnail(_siteUrl(mImg.group(1)))
        p = ParameterHandler()
        p.setParam('sUrl', _siteUrl(m.group(1)))
        p.setParam('sName', sTitle)
        oGui.addFolder(oGuiElement, p)
    mNext = _RE_NEXT.search(sHtmlContent or '')
    if mNext and seen:
        p = ParameterHandler()
        p.setParam('sUrl', _siteUrl(mNext.group(1)))
        # Seitenlage: die Uebersicht nennt ihre Gesamtzahl ("2 Sammlungen"), und solange es eine Folgeseite gibt, ist
        # die aktuelle Seite voll — daraus die Seitengroesse.
        mTotal = re.search(r'(\d[\d.]*)\s*Sammlungen', sHtmlContent)
        isMatch, sPage = cParser.parseSingleResult(sUrl, r'[?&]page=(\d+)')
        oGui.addNextPage(SITE_IDENTIFIER, 'showCollections', p,
                         cGui.pageInfo(int(sPage) if isMatch else 1,
                                       -(-int(mTotal.group(1).replace('.', '')) // len(seen)) if mTotal else 0))
    if not seen:
        oGui.showInfo()
    oGui.setEndOfDirectory()


def showCollectionEntries():
    """Die Animes einer Sammlung (Karten collection-items__item, Titel in der Ueberschrift unter dem Bild)."""
    oGui = cGui()
    params = ParameterHandler()
    sUrl = params.getValue('sUrl') or ''
    if not sUrl:
        oGui.showInfo()
        return
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), ignoreErrors=bool(re.search(r'[?&]page=', sUrl))).request() or ''
    i = sHtmlContent.find('collection-items__item')
    j = sHtmlContent.find('<footer', i)
    aCards = _cards(sHtmlContent[i:j if j > i else len(sHtmlContent)]) if i >= 0 else []
    for sSeriesUrl, sTitle, sThumb in aCards:
        _addSeries(oGui, sSeriesUrl, sTitle, sThumb, len(aCards))
    mNext = _RE_NEXT.search(sHtmlContent)
    if mNext and aCards:
        p = ParameterHandler()
        p.setParam('sUrl', _siteUrl(mNext.group(1)))
        # Seitenlage: die Sammlung nennt ihre Gesamtzahl ("5 Einträge"), die volle Seite die Seitengroesse
        mTotal = re.search(r'(\d[\d.]*)\s*Einträge', sHtmlContent)
        isMatch, sPage = cParser.parseSingleResult(sUrl, r'[?&]page=(\d+)')
        oGui.addNextPage(SITE_IDENTIFIER, 'showCollectionEntries', p,
                         cGui.pageInfo(int(sPage) if isMatch else 1,
                                       -(-int(mTotal.group(1).replace('.', '')) // len(aCards)) if mTotal else 0))
    if not aCards:
        oGui.showInfo()
    oGui.setView('tvshows')
    oGui.setEndOfDirectory()


# ---------------------------------------------------------------------------
# Serie, Staffeln, Folgen, Hoster
# ---------------------------------------------------------------------------

def _seriesInfo(sHtmlContent):
    """Name, Poster und Beschreibung von einer Serien- oder Staffelseite (beide tragen denselben Kopf)."""
    m = re.search(r'<h1 class="series-hero__title[^"]*"[^>]*>(.*?)</h1>', sHtmlContent, re.S) \
        or re.search(r'<title>(.*?)\s+Staffel', sHtmlContent)
    sName = _text(m.group(1)) if m else ''
    m = re.search(r'class="series-hero__poster".*?<img\b[^>]*\sdata-src="([^"]+)"', sHtmlContent, re.S)
    sThumbnail = _siteUrl(m.group(1)) if m else ''
    m = re.search(r'<p class="series-desc"[^>]*>\s*<span data-desc-body>(.*?)</span>', sHtmlContent, re.S)
    sDesc = _text(m.group(1)) if m else ''
    return sName, sThumbnail, sDesc


def showSeasons():
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    sTmdbID = params.getValue('tmdbID') or ''
    oGui = cGui()
    sHtmlContent = cRequestHandler(_requestUrl(sUrl)).request()
    if not sHtmlContent:
        oGui.showInfo()
        return
    sName, sThumbnail, sDesc = _seriesInfo(sHtmlContent)
    sName = sName or params.getValue('sName') or ''
    # Startjahr der Serie: der erste Jahres-Link im Kopf der Seite
    mYear = re.search(r'href="/jahr/(\d{4})"', sHtmlContent)
    sYear = mYear.group(1) if mYear else ''

    # Staffeln nur dieser Serie (die Seite verlinkt auch andere Serien); Staffel 0 = Filme
    mSlug = re.search(r'/anime/(?:stream/)?([^/?#]+)', sUrl)
    dSeasons = {}
    if mSlug:
        for sSeasonUrl, sNr in re.findall(r'href="(/anime/%s/staffel-(\d+))"' % re.escape(mSlug.group(1)), sHtmlContent):
            dSeasons.setdefault(sNr, sSeasonUrl)
    for sNr in sorted(dSeasons, key=int):
        isMovie = sNr == '0'
        sLabel = cConfig().getLocalizedString(30559) if isMovie else '%s %s' % (cConfig().getLocalizedString(30512), sNr)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showEpisodes')
        # Auch der Filme-Ordner ist eine Staffel der Serie (Staffel 0), kein Film: Serienname fuer InfoTag und
        # Weitere Quellen, kein Trailer-Eintrag und kein TMDB-Lookup auf das Wort „Filme"
        oGuiElement.setMediaType('season')
        oGuiElement.setTVShowTitle(sName)
        oGuiElement.setSeason(int(sNr))
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if sDesc:
            oGuiElement.setDescription(sDesc)
        if not isMovie and sTmdbID:
            oGuiElement.addItemValue('tmdb_id', sTmdbID)
        if sYear:
            oGuiElement.addItemValue('year', sYear)
        p = ParameterHandler()
        p.setParam('sUrl', _siteUrl(dSeasons[sNr]))
        p.setParam('sName', sName)
        oGui.addFolder(oGuiElement, p, True, len(dSeasons))
    if not dSeasons:
        oGui.showInfo()
    oGui.setView('seasons')
    oGui.setEndOfDirectory()


def _episodeTitle(sTitle):
    """Folgentitel bereinigt: Trennstrich am Rand weg und die Zusaetze der Seite „[Movie]" und „[Episode 1180]"
    (auch „[Episode 1150.5]"), wo sie stehen — nach ihnen kann noch ein Hinweis folgen („[Final Episode | …]")."""
    sTitle = _titel(sTitle or '').strip().strip('|').strip()
    return ' '.join(re.sub(r'\s*\[(?:Movie|Episode\s*\d+(?:[.,]\d+)?)\]', ' ', sTitle).split())


def showEpisodes():
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    oGui = cGui()
    # Die Folgenliste kommt wie jede Liste aus dem HTML-Cache; frisch bleiben nur die Hosterliste und das Gate
    sHtmlContent = cRequestHandler(_requestUrl(sUrl)).request()
    if not sHtmlContent:
        oGui.showInfo()
        return
    sName, sThumbnail, sDesc = _seriesInfo(sHtmlContent)
    sName = sName or params.getValue('TVShowTitle') or params.getValue('sName') or ''
    mSeason = re.search(r'/staffel-(\d+)', sUrl)
    sSeason = mSeason.group(1) if mSeason else ''
    isMovieList = sSeason == '0'

    # Eine Zeile je Folge (episode-row, Link im onclick); Zeilen ohne Hoster-Icons (watch-link) bleiben weg
    aEpisodes = []
    for sTr, sRow in re.findall(r'(<tr[^>]*class="episode-row[^"]*"[^>]*>)(.*?)</tr>', sHtmlContent, re.S):
        if 'watch-link' not in sRow:
            continue
        mNr = re.search(r'episode-number-cell">\s*(\d+)\s*<', sRow)
        mLink = re.search(r"onclick=\"window\.location='([^']+)'\"", sTr)
        if not mNr or not mLink:
            continue
        mGer = re.search(r'episode-title-ger"[^>]*title="([^"]+)"', sRow)
        mEng = re.search(r'episode-title-eng"[^>]*title="([^"]+)"', sRow)
        aEpisodes.append((mNr.group(1), mLink.group(1), _episodeTitle(mGer.group(1) if mGer else ''),
                          _episodeTitle(mEng.group(1) if mEng else '')))
    if not aEpisodes:
        # Keine Folge mit Hoster-Icons: der Hinweis statt einer leeren Liste
        oGui.showInfo()
        return

    for sNr, sEpUrl, sGer, sEng in aEpisodes:
        if isMovieList:
            # Filme-Ordner: Nummer, deutscher und englischer Titel (die Filme sind Specials); Trenner nur mit Inhalt
            aParts = [str(int(sNr))] + [x for x in (sGer, sEng if sEng != sGer else '') if x]
            sLabel = ' - '.join(aParts)
        else:
            # eine Form auf allen Sites ("S01E05 - Titel"); fehlt der deutsche Titel oder steht dort nur der
            # Platzhalter „Folge N", nimmt der Helfer den englischen
            sLabel = cParser.episodeLabel(sSeason, sNr, sGer, altTitle=sEng)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setMediaType('movie' if isMovieList else 'episode')
        if isMovieList:
            # Filmtitel ohne Nummer fuer Trailer, TMDB-Info und Weitere Quellen; der englische trifft eher
            sCleanTitle = sEng or sGer
            if sCleanTitle:
                oGuiElement.addItemValue('originaltitle', sCleanTitle)
        else:
            oGuiElement.setTVShowTitle(sName)
            oGuiElement.setSeason(sSeason)
            oGuiElement.setEpisode(int(sNr))
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        if sDesc:
            oGuiElement.setDescription(sDesc)
        p = ParameterHandler()
        p.setParam('sUrl', _siteUrl(sEpUrl))
        oGui.addFolder(oGuiElement, p, False, len(aEpisodes))
    oGui.setView('movies' if isMovieList else 'episodes')
    oGui.setEndOfDirectory()


def showHosters():
    hosters = []
    sUrl = ParameterHandler().getValue('sUrl')
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), caching=False).request()
    if not sHtmlContent:
        return []
    sLanguage = cConfig().getSetting('prefLanguage')
    for sButton in re.findall(r'<button[^>]*class="[^"]*link-box[^"]*"[^>]*>', sHtmlContent):
        mUrl = re.search(r'data-play-url="([^"]+)"', sButton)
        mName = re.search(r'data-provider-name="([^"]+)"', sButton)
        mLang = re.search(r'data-language-id="([^"]+)"', sButton)
        if not (mUrl and mName and mLang):
            continue
        sName, sLang = mName.group(1), mLang.group(1)
        if cConfig().isBlockedHoster(sName)[0]:
            continue  # Hoster aus settings.xml oder deaktivierten Resolver ausschließen
        # Deutsch: nur deutscher Ton; Englisch: gibt es hier nicht (der Hinweis kommt unten); Japanisch: japanischer
        # Ton mit deutschen oder englischen Untertiteln; eine unbekannte Sprache nur unter Alle, mit dem Label der Seite
        if sLanguage == '1':
            bShow = sLang == '1'
        elif sLanguage == '2':
            bShow = False
        elif sLanguage == '3':
            bShow = sLang in ('2', '3')
        else:
            bShow = True
        if not bShow:
            continue
        mLabel = re.search(r'data-language-label="([^"]+)"', sButton)
        sLangLabel = LANG_LABELS.get(sLang) or ('(%s)' % _text(mLabel.group(1)) if mLabel else sLang)
        hosters.append({'link': [mUrl.group(1), sName], 'name': sName,
                        'displayedName': '%s [I]%s[/I]' % (sName, sLangLabel) if sLangLabel else sName,
                        'languageCode': sLangLabel})  # languageCode fuer die Sprach-Prio in hoster.py
    if hosters:
        hosters.append('getHosterUrl')
    if not hosters:
        cGui().showLanguage()
    return hosters


def _isRedirectGate(sUrl):
    # Die Seite schickt je nach Besucher ein Captcha vor den Player: /r liefert dann keine Weiterleitung, sondern eine
    # Seite, die per postMessage ein frisches Token schickt ("frameBridge") — erkennbar an der Endadresse auf der
    # eigenen Domain.
    return bool(sUrl) and DOMAIN in sUrl


def _passRedirectGate(sPlayPath, sGateHtml=''):
    """Loest das Captcha-Gate vor dem Player, Rueckgabe die Hoster-Adresse oder ''. Wie im Browser: Token `t` der
    Gate-Seite, CSRF-Token und Turnstile-Sitekey der Episodenseite, mit dem geloesten Turnstile (harte Stufe: dazu
    Altcha) als POST an /r -> 302 auf den Hoster. Kopfsatz wie beim Formular der Seite: ohne Referer, Origin "null".
    """
    from resources.lib.captcha.captcha_helper import captcha_ready, solve_turnstile
    from resources.lib.tools import infoDialog

    # Erst fragen, ob geloest werden darf: ohne Schalter oder Schluessel waeren der Abruf der Gate-Seite, der Abruf
    # der Episodenseite und der Dialog „Captcha wird geloest" umsonst.
    if not captcha_ready():
        return ''

    sEntryUrl = ParameterHandler().getValue('entryUrl') or ParameterHandler().getValue('sUrl')
    if not sEntryUrl:
        logger.error('AniWorld: Captcha-Gate ohne Episodenadresse, kein Durchlauf moeglich')
        return ''

    if not sGateHtml:
        sGateHtml = cRequestHandler(URL_MAIN + sPlayPath, caching=False).request()

    isToken, sToken = cParser.parseSingleResult(sGateHtml, r'var t = "([^"]+)"')
    if not isToken:
        logger.error('AniWorld: Captcha-Gate ohne Token, Seitenaufbau geaendert?')
        return ''

    sPageHtml = cRequestHandler(_requestUrl(sEntryUrl), caching=False).request()
    isCsrf, sCsrf = cParser.parseSingleResult(sPageHtml, r'name="csrf-token" content="([^"]+)"')
    isKey, sSiteKey = cParser.parseSingleResult(sPageHtml, r'data-turnstile-sitekey="([^"]+)"')
    if not (isCsrf and isKey):
        logger.error('AniWorld: Captcha-Gate ohne CSRF-Token oder Sitekey')
        return ''

    # Die Seite stuft ihre Pruefung je Besucher (`turnstile` oder `turnstile_altcha`); in der harten Stufe schickt das
    # Gate-Skript die Antwort eines Altcha-Widgets als viertes Feld mit (Proof-of-Work, lokal gerechnet in
    # captcha/local/altcha.py). Die Stufe steht im Log.
    isTier, sTier = cParser.parseSingleResult(sPageHtml, r'data-redirect-gate-tier="([^"]+)"')
    isAltchaUrl, sAltchaUrl = cParser.parseSingleResult(sPageHtml, r'data-altcha-challenge-url="([^"]+)"')
    sTier = sTier if isTier else 'unbekannt'
    logger.info('AniWorld: Captcha-Gate Stufe %s' % sTier)

    infoDialog(cConfig().getLocalizedString(30825), icon='INFO', time=10000)
    # Der Sitekey gilt nur fuer die Hauptdomain, die die Seite im JSON-LD nennt — mit der Adresse einer Zweitdomain
    # kann der Captcha-Dienst ihn nicht loesen.
    isHome, sHome = cParser.parseSingleResult(sPageHtml, r'"@type":\s*"WebSite"[^{}]*?"url":\s*"(https?://[^"/]+)')
    sCaptcha = solve_turnstile(sSiteKey, re.sub(r'^https?://[^/]+', sHome, sEntryUrl) if isHome else sEntryUrl)
    if not sCaptcha:
        # Gemeldet hat schon solve_turnstile (Grund bzw. „Captcha nicht geloest")
        logger.error('AniWorld: Captcha-Gate nicht geloest')
        return ''

    aData = {'_token': sCsrf, 't': sToken, 'cf-turnstile-response': sCaptcha}
    if 'altcha' in sTier and isAltchaUrl:
        from resources.lib.captcha.local import solve_altcha
        # urljoin: eine relative Challenge-Adresse wuerfe sonst NACH dem bezahlten Turnstile einen ValueError
        sAltcha = solve_altcha(urljoin(URL_MAIN + '/', sAltchaUrl))
        if sAltcha:
            aData['altcha'] = sAltcha
        else:
            # Ohne das Feld weiter: ob die Seite es verlangt, entscheidet sie am POST — dann kommt unten die gewohnte
            # Meldung, und im Log steht, dass Altcha der Grund war.
            logger.error('AniWorld: Altcha nicht geloest, POST ohne das Feld')

    # Die Antwort auf den POST ist NUR der Location-Header, die Zielseite wird hier bewusst nicht geladen (wie beim
    # DoodStream-Weg) — das macht ResolveURL.
    Request = cRequestHandler(URL_MAIN + '/r', caching=False, method='POST', data=aData)
    Request.addHeaderEntry('Origin', 'null')  # Formular-POST unter no-referrer (Docstring)
    sUrl = Request.getRedirectUrl()
    if _isRedirectGate(sUrl):
        logger.error('AniWorld: Captcha-Gate hat das Token nicht angenommen')
        infoDialog(cConfig().getLocalizedString(30826), icon='ERROR', time=10000)
        return ''
    return sUrl


def getHosterUrl(hUrl):
    if type(hUrl) == str: hUrl = ast.literal_eval(hUrl)

    # /r ohne Referer, wie der Browser den Player-iframe laedt: die Episodenseite setzt <meta name="referrer"
    # content="no-referrer">.

    # DoodStream: haengt hinter Cloudflare. Die Embed-Seite selbst zu laden loest den CF-Block aus (Meldung 30829
    # "CloudFlare-Schutz aktiv"). Wir reichen daher nur das Redirect-Ziel an ResolveURL weiter.
    if 'dood' in hUrl[1].lower():
        sUrl = cRequestHandler(URL_MAIN + hUrl[0], caching=False).getRedirectUrl()
        if _isRedirectGate(sUrl):
            sUrl = _passRedirectGate(hUrl[0])
        return [{'streamUrl': sUrl, 'resolved': False}]

    Request = cRequestHandler(URL_MAIN + hUrl[0], caching=False)
    sHtmlContent = Request.request()
    sUrl = Request.getRealUrl()
    if not sUrl:
        # Abruf der Weiterleitung gescheitert (Timeout als Einblendung des requestHandlers, sonst Logzeile; hoster.py
        # meldet den fehlenden Link). Sonst pruefte der VOE-Zweig unten eine LEERE Adresse, und aus
        # ''.replace('', 'voe.sx') wuerde die Phantasie-Adresse 'voe.sx'.
        return [{'streamUrl': '', 'resolved': False}]

    if _isRedirectGate(sUrl):
        # Das Gate steht: die Endadresse ist noch die eigene Domain. Ohne den Durchlauf baute der VOE-Zweig daraus
        # eine Phantasie-Adresse (voe.sx/r?t=...), weil er die Domain blind ersetzt.
        sUrl = _passRedirectGate(hUrl[0], sHtmlContent)
        return [{'streamUrl': sUrl, 'resolved': False}]

    if 'voe' in hUrl[1].lower():
        isBlocked, sDomain = cConfig().isBlockedHoster(sUrl)
        if isBlocked:  # Voe Pseudo sDomain nicht bekannt in resolveUrl
            sUrl = sUrl.replace(sDomain, 'voe.sx')
            return [{'streamUrl': sUrl, 'resolved': False}]

    return [{'streamUrl': sUrl, 'resolved': False}]


# ---------------------------------------------------------------------------
# Suche
# ---------------------------------------------------------------------------

def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.aniworld.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.aniworld.lastSearchText', sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _search(oGui, sSearchText):
    SSsearch(oGui, sSearchText)


def SSsearch(sGui=False, sSearchText=False, iPage=1):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not sSearchText:
        sSearchText = params.getValue('sSearchText')
    if params.getValue('iPage'):
        iPage = params.getValue('iPage')
    if not sSearchText:
        return

    # Die Suche nimmt den Apostroph zeichengenau, und die Titel tragen beide Formen: gefragt wird mit beiden, die
    # Treffer kommen zusammen (_cards haelt jede Serie einmal). Folgeseiten, die zweite Form und die globale Suche
    # melden Fehler nicht als Fenster.
    aForms = cParser.apostropheForms(sSearchText)
    sHtmlContent = ''
    for iForm, sForm in enumerate(aForms):
        sUrl = '%s/suche?term=%s&type=shows&page=%s' % (URL_MAIN, quote_plus(str(sForm)), iPage)
        oRequest = cRequestHandler(_requestUrl(sUrl), ignoreErrors=(sGui is not False or int(iPage) > 1 or iForm > 0))
        sHtmlContent += ' ' + (oRequest.request() or '')

    # Trefferkarten (cover-card) bis zur Blaetterleiste bzw. zum Seitenende, je Antwort
    aCards = _cards(''.join(re.findall(r'class="card cover-card(.*?)(?:<nav class="pager"|<footer)', sHtmlContent, re.S)))
    for sSeriesUrl, sTitle, sThumb in aCards:
        _addSeries(oGui, sSeriesUrl, sTitle, sThumb, len(aCards))

    # Weiter-Eintrag nur mit Beleg (rel=next); die Adresse baut SSsearch aus Suchtext und Seitenzahl selbst. Die
    # Seitenlage nur bei einer Form — mit zwei Formen gaebe es zwei Leisten.
    if not sGui and _RE_NEXT.search(sHtmlContent):
        p = ParameterHandler()
        p.setParam('sSearchText', sSearchText)
        p.setParam('iPage', str(int(iPage) + 1))
        oGui.addNextPage(SITE_IDENTIFIER, 'SSsearch', p, _pagerInfo(sHtmlContent) if len(aForms) == 1 else '')

    if not sGui:
        # Ohne Treffer der Hinweis statt eines leeren Verzeichnisses; in der globalen Suche unterbleibt er, das prueft
        # showInfo anhand des Sammel-Flags selbst.
        if not aCards:
            oGui.showInfo()
        oGui.setView('tvshows')
        oGui.setEndOfDirectory()
