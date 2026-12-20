# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!
# Flixitv: Filme und Serien in einem Katalog. Die Seite fuehrt jeden Film wie eine Serie mit einer Staffel und einer
# Folge; hier ist er ein Film, dessen Folge erst beim Abspielen gelesen wird.

import re
import xbmcgui
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser, cUtil
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'flixitv'
SITE_NAME = 'Flixitv'
SITE_ICON = 'flixitv.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'flixitv-stream.eu')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN + '/'
URL_ALL = URL_MAIN + 'serie/'            # alle Filme und Serien auf einer Seite; die Suche geht per POST hierher
URL_TITLE = URL_ALL + '?v=%s'            # Titelseite, die Staffel dazu mit &s=<Staffel>
URL_WATCH = URL_MAIN + 'watch/?v=%s'     # Folge: der Player der Seite im iframe

# Titelkarte in Startseite, Katalog und Suche: Token in der Adresse, der Titel im alt des Bildes, am Ende die Art
# („Film“, „· Film“, „139 Folgen · Serie“, „· 364 Folgen“); manche Reihen tragen nur <h5>Film</p> ohne Titel.
_RE_CARD = re.compile(r'<a href="/serie/?\?v=([A-Za-z0-9]+)" class="(card-link|text-decoration-none)">(.*?)</a>', re.S)
_RE_CARD_IMAGE = re.compile(r'<img[^>]*\bsrc="([^"]+)"[^>]*\balt="([^"]*)"')
_RE_YEAR = re.compile(r'\s*\((\d{4})(?:\s*-\s*\d{2,4})?\)\s*$')     # „(1995)“, „(1985-1992)“, „(2005 - 2007)“
# Reihe der Startseite: <section class="mb-5"><h2>Name</h2> … </section>
_RE_ROW = re.compile(r'<section class="mb-5">\s*(?:<hr>\s*)?<h2[^>]*>(.*?)</h2>(.*?)</section>', re.S)
# Kopf der Titel- und Staffelseite: Poster, Titel mit Jahr, darunter die Folgenzahl und der Text
_RE_POSTER = re.compile(r'<img src="([^"]+)" alt="[^"]*" class="img-fluid rounded">')
_RE_HEAD_TITLE = re.compile(r'<h2 style="color:var\(--accent\)">(.*?)</h2>', re.S)
_RE_HEAD_TEXT = re.compile(r'<ul class="list-unstyled[^"]*">.*?</ul>\s*<p>(.*?)</p>', re.S)
_RE_SEASON = re.compile(r'href="\?v=[A-Za-z0-9]+(?:&amp;|&)s=(\d+)" class="card-link"')
# Zeile der Folgentabelle: Nummer und Titel verlinken beide die Watch-Seite der Folge
_RE_EPISODE = re.compile(r'<a href="/watch/?\?v=([A-Za-z0-9]+)" class="link-light">\s*(\d+)\s*</a>\s*</td>\s*<td>\s*'
                         r'<a href="/watch/?\?v=\1" class="link-light">(.*?)</a>', re.S)
# Player der Seite (Embed mit Hash und Dateiname); daneben steht ein Werbe-iframe
_RE_PLAYER = re.compile(r'<iframe[^>]+src="(https?://[^"/]+/video/embed/[0-9a-f]{32}/[^"]+)"')
_RE_QUALITY = re.compile(r'[._-](2160|1080|720|480)p[._-]', re.I)
_RE_SOURCE = re.compile(r'<source[^>]+src="(https?://[^"]+)"[^>]*type="video/mp4"')


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.flixitv.lastSearchText')
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30881), SITE_IDENTIFIER, 'showRows'), params)  # Startseite
    params = ParameterHandler()
    params.setParam('sUrl', URL_ALL)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30928), SITE_IDENTIFIER, 'showEntries'), params)  # Alle Inhalte
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Suche
    cGui().setEndOfDirectory()


def _cards(sHtml, sClass=None):
    """Titelkarten als [(Token, Name, Jahr, Bild, Serie?)] in Seitenfolge; sClass: nur Karten dieser Klasse."""
    aCards = []
    for sToken, sCardClass, sInner in _RE_CARD.findall(sHtml or ''):
        oImage = _RE_CARD_IMAGE.search(sInner)
        if not oImage or (sClass and sCardClass != sClass):
            continue
        sName = cUtil.unescape(oImage.group(2)).strip()
        oYear = _RE_YEAR.search(sName)
        sYear = oYear.group(1) if oYear else ''
        if oYear:
            sName = sName[:oYear.start()].strip()
        aText = [s.strip() for s in re.split(r'<[^>]+>', sInner) if s.strip()]
        isSeries = bool(aText) and ('Folge' in aText[-1] or 'Serie' in aText[-1])
        sThumbnail = URL_MAIN + oImage.group(1).lstrip('/') if oImage.group(1).startswith('/') else oImage.group(1)
        if sName:
            aCards.append((sToken, sName, sYear, sThumbnail, isSeries))
    return aCards


def _addTitles(oGui, aCards):
    """Filme und Serien tragen auf jedem Weg dieselben Werte: Adresse der Titelseite und Name, Bild und Jahr der Karte."""
    params = ParameterHandler()
    total = len(aCards)
    for sToken, sName, sYear, sThumbnail, isSeries in aCards:
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isSeries else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isSeries else 'movie')
        oGuiElement.setThumbnail(sThumbnail)
        if sYear:
            oGuiElement.setYear(sYear)
        params.setParam('entryUrl', URL_TITLE % sToken)
        params.setParam('sName', sName)
        oGui.addFolder(oGuiElement, params, isSeries, total)


def _setView(oGui, aCards):
    oGui.setView('tvshows' if all(aCard[4] for aCard in aCards) else 'movies')


def _rows(sHtml):
    """Reihen der Startseite in Seitenfolge als [(Name, Karten)]."""
    aRows = []
    for sLabel, sBlock in _RE_ROW.findall(sHtml or ''):
        sLabel = cUtil.unescape(cUtil.removeHtmlTags(sLabel)).strip()
        aCards = _cards(sBlock)
        if sLabel and aCards:
            aRows.append((sLabel, aCards))
    return aRows


def showRows():
    """Startseite: je Reihe der Seite ein Ordner, mit dem Bild ihres ersten Titels."""
    params = ParameterHandler()
    sUrl = params.getValue('sUrl')
    aRows = _rows(cRequestHandler(sUrl).request())
    if not aRows:
        cGui().showInfo()
        return
    for sLabel, aCards in aRows:
        params = ParameterHandler()
        params.setParam('sUrl', sUrl)
        params.setParam('sRow', sLabel)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showRowEntries')
        oGuiElement.setThumbnail(aCards[0][3])
        cGui().addFolder(oGuiElement, params)
    cGui().setEndOfDirectory()


def showRowEntries():
    """Die Titel EINER Reihe der Startseite; die Seite kommt aus dem Cache. Eine Reihe stellt die Seite je Abruf neu
    zusammen, sie bleibt so lange gleich wie der Cache."""
    params = ParameterHandler()
    aCards = dict(_rows(cRequestHandler(params.getValue('sUrl')).request())).get(params.getValue('sRow'))
    if not aCards:
        cGui().showInfo()
        return
    oGui = cGui()
    _addTitles(oGui, aCards)
    _setView(oGui, aCards)
    oGui.setEndOfDirectory()


def showEntries():
    """Alle Inhalte: der ganze Katalog in einer Liste, wie die Seite ihn zeigt."""
    oGui = cGui()
    aCards = _cards(cRequestHandler(ParameterHandler().getValue('sUrl')).request())
    if not aCards:
        oGui.showInfo()
        return
    _addTitles(oGui, aCards)
    _setView(oGui, aCards)
    oGui.setEndOfDirectory()


def _titleHead(sHtml, sName):
    """Kopf der Titel- oder Staffelseite: (Name, Jahr, Poster, Text); ohne Titel im Kopf bleibt der Name der Liste."""
    oTitle = _RE_HEAD_TITLE.search(sHtml or '')
    sTitle = cUtil.unescape(cUtil.removeHtmlTags(oTitle.group(1))).strip() if oTitle else ''
    oYear = _RE_YEAR.search(sTitle)
    if oYear:
        sTitle = sTitle[:oYear.start()].strip()
    oPoster = _RE_POSTER.search(sHtml or '')
    sPoster = oPoster.group(1) if oPoster else ''
    oText = _RE_HEAD_TEXT.search(sHtml or '')
    return (sTitle or sName or '', oYear.group(1) if oYear else '',
            URL_MAIN + sPoster.lstrip('/') if sPoster.startswith('/') else sPoster,
            cUtil.unescape(cUtil.removeHtmlTags(oText.group(1))).strip() if oText else '')


def showSeasons():
    """Staffeln einer Serie; Name, Jahr, Poster und Text kommen von der Titelseite (die Liste gibt Adresse und Name)."""
    params = ParameterHandler()
    sHtml = cRequestHandler(params.getValue('entryUrl')).request()
    aSeasons = sorted(set(int(sSeason) for sSeason in _RE_SEASON.findall(sHtml or '')))
    if not aSeasons:
        cGui().showInfo()
        return
    sName, sYear, sPoster, sDesc = _titleHead(sHtml, params.getValue('sName'))
    total = len(aSeasons)
    for iSeason in aSeasons:
        oGuiElement = cGuiElement('%s %d' % (cConfig().getLocalizedString(30512), iSeason), SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setMediaType('season')
        oGuiElement.setSeason(str(iSeason))
        oGuiElement.setTVShowTitle(sName)
        if sPoster:
            oGuiElement.setThumbnail(sPoster)
        if sDesc:
            oGuiElement.setDescription(sDesc)
        if sYear:
            oGuiElement.addItemValue('year', sYear)
        cGui().addFolder(oGuiElement, params, True, total)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes():
    """Folgen einer Staffel aus ihrer Tabelle; jede Folge traegt die Adresse ihrer Watch-Seite."""
    params = ParameterHandler()
    sSeason = params.getValue('season')
    sHtml = cRequestHandler('%s&s=%s' % (params.getValue('entryUrl'), sSeason)).request()
    aEpisodes = _RE_EPISODE.findall(sHtml or '')
    if not aEpisodes:
        cGui().showInfo()
        return
    sName, sYear, sPoster, sDesc = _titleHead(sHtml, params.getValue('sName'))
    total = len(aEpisodes)
    for sWatchId, sEpisode, sTitle in aEpisodes:
        sTitle = cUtil.unescape(cUtil.removeHtmlTags(sTitle)).strip()
        oGuiElement = cGuiElement(cParser.episodeLabel(sSeason, sEpisode, sTitle), SITE_IDENTIFIER, 'showEpisodeHosters')
        oGuiElement.setMediaType('episode')
        oGuiElement.setSeason(sSeason)
        oGuiElement.setEpisode(sEpisode)
        oGuiElement.setTVShowTitle(sName)
        if sPoster:
            oGuiElement.setThumbnail(sPoster)
        if sDesc:
            oGuiElement.setDescription(sDesc)
        if sYear:
            oGuiElement.addItemValue('year', sYear)
        params.setParam('entryUrl', URL_WATCH % sWatchId)
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def showHosters():
    """Film: die einzige Folge seiner Staffel 1 traegt den Player; im Hosterweg ohne Cache."""
    oEpisode = _RE_EPISODE.search(cRequestHandler(ParameterHandler().getValue('entryUrl') + '&s=1', caching=False).request() or '')
    return _hosters(URL_WATCH % oEpisode.group(1)) if oEpisode else []


def showEpisodeHosters():
    return _hosters(ParameterHandler().getValue('entryUrl'))


def _hosters(sWatchUrl):
    """Hoster einer Watch-Seite: der Player der Seite liefert seinen Stream selbst (kein Resolver, resolveable)."""
    hosters = []
    for sUrl in _RE_PLAYER.findall(cRequestHandler(sWatchUrl, caching=False).request() or ''):
        if cConfig().isBlockedHoster(sUrl, checkResolver=False)[0]:
            continue
        sName = cParser.urlparse(sUrl).split('.')[0]
        oQuality = _RE_QUALITY.search(sUrl)
        hoster = {'link': sUrl, 'name': sName, 'displayedName': sName, 'resolveable': True}
        if oQuality:
            hoster.update({'quality': oQuality.group(1), 'displayedName': '%s [I][%sp][/I]' % (sName, oQuality.group(1))})
        hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    # Die MP4-Adresse steht im Embed des Players; ihr Schluessel wird je Abruf neu vergeben, deshalb ohne Cache.
    oSource = _RE_SOURCE.search(cRequestHandler(sUrl, caching=False).request() or '')
    return [{'streamUrl': oSource.group(1), 'resolved': True}] if oSource else []


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.flixitv.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.flixitv.lastSearchText', sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _query(sSearchText):
    """Suchbegriff, wie er an die Seite geht: ihre Suche findet keinen Titel mit Apostroph oder „&" im Begriff. Es geht
    das laengste Stueck zwischen diesen Zeichen (es steht im Titel, die Seite sucht Teilstrings); der Titelfilter prueft
    danach den ganzen Begriff."""
    aTeile = [s.strip() for s in re.split('[\'‘’&]', sSearchText)]
    return max(aTeile, key=len) if len(aTeile) > 1 else sSearchText


def _search(oGui, sSearchText):
    """Die Seite sucht per POST im Titel und leitet auf ihre Trefferseite: Filme und Serien als Titelkarten, darunter
    einzelne Folgen (Watch-Links, fallen weg). Unter drei Zeichen zeigt sie den Katalog, der nicht als Treffer zaehlt."""
    sGui = oGui
    oGui = oGui if oGui else cGui()
    oRequest = cRequestHandler(URL_ALL, ignoreErrors=(sGui is not False), method='POST', data={'srh': _query(sSearchText)})
    aCards = [aCard for aCard in _cards(oRequest.request(), 'card-link') if cParser.searchTitle(sSearchText, aCard[1])]
    if not aCards:
        if not sGui: oGui.showInfo()
        return
    _addTitles(oGui, aCards)
    if not sGui:
        _setView(oGui, aCards)
