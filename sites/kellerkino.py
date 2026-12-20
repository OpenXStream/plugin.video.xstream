# -*- coding: utf-8 -*-
# Python 3
# kellerkino — reine Filmseite (WordPress, serverseitig gerendert): die Hosterlinks stehen fertig im HTML
# der Detailseite (je Player-Reiter ein <template> mit <iframe>), Listen teilen Karten-Markup und Leiste. Die
# Startseiten-Reihen ausser „Zuletzt hinzugefuegt" haben keine Listenseite: showEntries liest sie aus der Startseite.
import re
from urllib.parse import quote
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser, cUtil
import xbmcgui

SITE_IDENTIFIER = 'kellerkino'
SITE_NAME = 'Kellerkino'
SITE_ICON = 'kellerkino.png'
DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'kellerkino.com')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)
URL_MAIN = 'https://' + DOMAIN
URL_ARCHIVE = URL_MAIN + '/archiv/'
# IMDb-Seite mit ihrem Sortier-Reiter "Jahr ↓" statt der Wertungsfolge: nach Wertung stehen immer dieselben
# Klassiker oben, nach Jahr die neuesten Filme (ganzer Bestand wie das Archiv). Weiter-Links tragen ?sort=year.
URL_IMDB = URL_MAIN + '/imdb-rating/?sort=year'
URL_CATEGORIES = URL_MAIN + '/kategorien/'
URL_LETTERS = URL_MAIN + '/filme-a-z/'
# Suche ueber den Permalink /search/<begriff>/ statt /?s=<begriff>: auf ?s= im Root-Pfad legt Cloudflare eine
# Managed Challenge (403, im Addon nicht loesbar), Permalink und seiteneigene Blaetterlinks kommen durch.
# Der Begriff bleibt in _search per urlEncode voll kodiert (%2F, %26, %23).
URL_SEARCH = URL_MAIN + '/search/%s/'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

# Filmkarte einer Liste (Bild ueber _cardImage).
_RE_CARD = re.compile(r'<article class="movie-card[^"]*">(.*?)</article>', re.S)
_RE_CARD_LINK = re.compile(r'<h2><a href="([^"]+)">(.*?)</a></h2>', re.S)
_RE_CARD_YEAR = re.compile(r'<span>\s*(\d{4})\s*</span>')
_RE_CARD_DURATION = re.compile(r'<span>\s*(\d+)\s*Min\s*</span>')
_RE_CARD_RATING = re.compile(r'<span[^>]*>\s*IMDb\s*(\d+(?:\.\d+)?)\s*</span>')
# Bildattribute: src, data-dmt-theme-src (Lazy-Loading der versteckten Themen-Panels) und srcset von <source>
_RE_IMG_TAG = re.compile(r'<img\b[^>]*>')
_RE_SOURCE_TAG = re.compile(r'<source\b[^>]*>')
_RE_IMG_ATTR = re.compile(r'\s(?:src|srcset|data-dmt-theme-src)="([^"]+)"')
# Blaetterleiste (Archiv, Kategorien, IMDb, Suche, A-Z — ueberall dieselbe Form)
_RE_PAGINATION = re.compile(r'class="pagination[^"]*"[^>]*>(.*?)</(?:div|nav)>', re.S)
_RE_PAGE_CURRENT = re.compile(r'class="page-numbers current">\s*(\d+)\s*<')
_RE_PAGE_NUMBER = re.compile(r'class="page-numbers"[^>]*>\s*(\d+)\s*<')
_RE_PAGE_NEXT = re.compile(r'class="next page-numbers"\s+href="([^"]+)"')
# Startseite
_RE_HOME_TOPCOVER = re.compile(r'<a class="top-cover" href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_RE_HOME_CINEMA_LABEL = re.compile(r'class="dmt-home-cinema-title-default">\s*([^<]+?)\s*<')
_RE_HOME_CINEMA_CARD = re.compile(r'<a class="dmt-home-cinema-(?:focus|secondary)" href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_RE_HOME_NEW_LABEL = re.compile(r'<div class="dmt-home-cinema-more-head">\s*<h2>\s*([^<]+?)\s*</h2>', re.S)
_RE_HOME_NEW_CARD = re.compile(r'<a class="dmt-home-cinema-more-card" href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_RE_HOME_SECTION_LABEL = re.compile(r'<h2>\s*([^<]+?)\s*</h2>')
_RE_HOME_THEME_TAB = re.compile(r'<button[^>]*data-dmt-home-theme-tab="([^"]+)"[^>]*data-dmt-home-theme-label="([^"]+)"', re.S)
_RE_HOME_THEME_PANEL = re.compile(r'id="dmt-home-theme-panel-([^"]+)"')
# Kategorien-Uebersicht (die ganze Karte ist der Link, Name in <strong>) und A-Z-Leiste
_RE_CATEGORY_CARD = re.compile(r'<a class="category-card(?:\s[^"]*)?" href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_RE_CATEGORY_NAME = re.compile(r'<strong>\s*([^<]+?)\s*</strong>')
_RE_LETTER = re.compile(r'<a class="dmt-az-letter-link[^"]*"\s+href="[^"]*dmt_letter=([^"&]*)"[^>]*>\s*<span class="dmt-az-letter-main">\s*([^<]+?)\s*</span>', re.S)
# Hoster-Panels der Detailseite
_RE_HOSTER_LABEL = re.compile(r'data-nfo-player-label="([^"]*)"')
_RE_HOSTER_IFRAME = re.compile(r'<iframe[^>]+src="(https?://[^"]+)"')


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.%s.lastSearchText' % SITE_IDENTIFIER)
    # Menuepunkte tragen die Bezeichnungen der Seite: "Alle Filme", "IMDb",
    # "Kategorien" und "A-Z" sind ihre Navigation. Jeder Eintrag bekommt einen
    # frischen ParameterHandler, sonst erben die spaeteren die sUrl des vorigen.
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30881), SITE_IDENTIFIER, 'showRows'), params)  # Startseite
    params = ParameterHandler()
    params.setParam('sUrl', URL_ARCHIVE)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30542), SITE_IDENTIFIER, 'showEntries'), params)  # Alle Filme
    params = ParameterHandler()
    params.setParam('sUrl', URL_IMDB)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30510), SITE_IDENTIFIER, 'showEntries'), params)  # IMDB-Bewertung
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30507), SITE_IDENTIFIER, 'showCategories'))  # Kategorien
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30814), SITE_IDENTIFIER, 'showLetters'))  # A-Z
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Suche
    cGui().setEndOfDirectory()


def _requestUrl(sUrl):
    # Kodiert unmittelbar vor dem Abruf, an EINER Stelle. '#' ist hier NICHT sicher (der A-Z-Abschnitt ?dmt_letter=#
    # muss als %23 raus, sonst liefert die Seite Buchstabe A), '+' ebenso nicht (sonst wird es zum Leerzeichen);
    # '%' bleibt sicher, damit kodierte Adressen nicht doppelt kodiert werden.
    return quote(sUrl, safe=':/?&=%')


def _request(sUrl, ignoreErrors=False, caching=True):
    oRequest = cRequestHandler(_requestUrl(sUrl), ignoreErrors=ignoreErrors, caching=caching)
    return oRequest.request()


def _cardMeta(sChunk):
    """(year, duration, rating) aus den Meta-Spans einer Karte — jede Angabe
    einzeln, weil nicht jede Kartenform alle drei fuehrt (die Kino-Buehne hat
    keine Laufzeit)."""
    mYear = _RE_CARD_YEAR.search(sChunk)
    mDuration = _RE_CARD_DURATION.search(sChunk)
    mRating = _RE_CARD_RATING.search(sChunk)
    return (mYear.group(1) if mYear else '', mDuration.group(1) if mDuration else '', mRating.group(1) if mRating else '')


def _cardImage(sChunk):
    """Erste echte Bildadresse eines Kartenstuecks, zuerst aus <img>, dann aus <source srcset>. Platzhalter wie das
    1x1-GIF (data:) im img des sichtbaren Themen-Reiters zaehlen nicht."""
    for sTag in _RE_IMG_TAG.findall(sChunk) + _RE_SOURCE_TAG.findall(sChunk):
        for sValue in _RE_IMG_ATTR.findall(sTag):
            sUrl = (sValue.split() or [''])[0].rstrip(',')
            if sUrl and not sUrl.startswith('data:'):
                return sUrl
    return ''


def _parseCards(sHtmlContent):
    """Filmkarten einer Liste als (url, name, thumb, year, duration, rating)."""
    aCards = []
    for sCard in _RE_CARD.findall(sHtmlContent):
        m = _RE_CARD_LINK.search(sCard)
        if not m:
            continue
        sName = cUtil.unescape(cUtil.removeHtmlTags(m.group(2))).strip()
        if not sName:
            continue
        aCards.append((m.group(1), sName, _cardImage(sCard)) + _cardMeta(sCard))
    return aCards


def _homeBlocks(sHtmlContent):
    """Die <section>-Bloecke der Startseite als (class, inhalt), in Seitenreihenfolge."""
    aBlocks = []
    aStarts = [m for m in re.finditer(r'<section\s+class="([^"]*)"[^>]*>', sHtmlContent)]
    for i, m in enumerate(aStarts):
        iEnd = aStarts[i + 1].start() if i + 1 < len(aStarts) else len(sHtmlContent)
        aBlocks.append((m.group(1), sHtmlContent[m.end():iEnd]))
    return aBlocks


def _homeRows(sHtmlContent):
    """Reihen der Startseite als [(key, label, [(url, name, thumb, year, duration, rating), …])]. Adressen aus
    Kino-Buehne und Track; Poster und Titel per Adresse aus der top-cover-Reihe desselben Blocks, sonst aus der
    Karte selbst (Poster der Nebenkarten, Standbild der grossen Karte, srcset).
    """
    aRows = []
    for sClass, sBlock in _homeBlocks(sHtmlContent):
        if 'top-strip' in sClass:
            dCover = {}
            for sUrl, sInner in _RE_HOME_TOPCOVER.findall(sBlock):
                mName = re.search(r'<span>([^<]*)</span>', sInner)
                dCover[sUrl] = (cUtil.unescape(mName.group(1)).strip() if mName else '', _cardImage(sInner))
            for sKey, oLabel, oCard in (('cinema', _RE_HOME_CINEMA_LABEL, _RE_HOME_CINEMA_CARD),
                                        ('new', _RE_HOME_NEW_LABEL, _RE_HOME_NEW_CARD)):
                mLabel = oLabel.search(sBlock)
                aEntries = []
                seen = set()
                for sUrl, sInner in oCard.findall(sBlock):
                    if sUrl in seen:
                        continue
                    seen.add(sUrl)
                    sName, sThumb = dCover.get(sUrl, ('', ''))
                    if not sName:
                        mName = re.search(r'<strong>([^<]*)</strong>', sInner)
                        sName = cUtil.unescape(mName.group(1)).strip() if mName else ''
                    if not sThumb:
                        sThumb = _cardImage(sInner)
                    if sName:
                        aEntries.append((sUrl, sName, sThumb) + _cardMeta(sInner))
                if mLabel and aEntries:
                    aRows.append((sKey, cUtil.unescape(mLabel.group(1)).strip(), aEntries))
        elif 'movie-list-section' in sClass:
            if 'theme' in sClass:
                # Themen-Reiter: Label aus dem Button, Filme aus dem Panel mit demselben Schluessel
                aParts = _RE_HOME_THEME_PANEL.split(sBlock)
                dPanels = dict(zip(aParts[1::2], aParts[2::2]))
                for sKey, sLabel in _RE_HOME_THEME_TAB.findall(sBlock):
                    aEntries = _parseCards(dPanels.get(sKey, ''))
                    if aEntries:
                        aRows.append(('theme-' + sKey, cUtil.unescape(sLabel).strip(), aEntries))
                continue
            mLabel = _RE_HOME_SECTION_LABEL.search(sBlock)
            aEntries = _parseCards(sBlock)
            if mLabel and aEntries:
                # Schluessel ist die unterscheidende Klasse des Blocks (dmt-…-section)
                sKey = 'section-' + sClass.split()[-1]
                aRows.append((sKey, cUtil.unescape(mLabel.group(1)).strip(), aEntries))
    return aRows


def showRows():
    params = ParameterHandler()
    sHtmlContent = _request(params.getValue('sUrl') or URL_MAIN)
    aRows = _homeRows(sHtmlContent)
    if not aRows:
        cGui().showInfo()
        return
    for sKey, sLabel, aEntries in aRows:
        params = ParameterHandler()
        params.setParam('sUrl', URL_MAIN)
        params.setParam('sRow', sKey)
        oGuiElement = cGuiElement(sLabel, SITE_IDENTIFIER, 'showEntries')
        oGuiElement.setThumbnail(aEntries[0][2])
        cGui().addFolder(oGuiElement, params)
    cGui().setEndOfDirectory()


def showCategories():
    sHtmlContent = _request(URL_CATEGORIES)
    aCards = _RE_CATEGORY_CARD.findall(sHtmlContent)
    if not aCards:
        cGui().showInfo()
        return
    for sUrl, sCard in aCards:
        m = _RE_CATEGORY_NAME.search(sCard)
        if not m:
            continue
        params = ParameterHandler()
        params.setParam('sUrl', sUrl)
        oGuiElement = cGuiElement(cUtil.unescape(m.group(1)).strip(), SITE_IDENTIFIER, 'showEntries')
        sThumb = _cardImage(sCard)
        if sThumb:
            oGuiElement.setThumbnail(sThumb)
        cGui().addFolder(oGuiElement, params)
    cGui().setEndOfDirectory()


def showLetters():
    sHtmlContent = _request(URL_LETTERS)
    aLetters = _RE_LETTER.findall(sHtmlContent)
    if not aLetters:
        cGui().showInfo()
        return
    for sKey, sLabel in aLetters:
        params = ParameterHandler()
        # Der Schluessel wandert roh ('#', '0-9', 'a'); kodiert wird erst im Abruf.
        params.setParam('sUrl', '%s?dmt_letter=%s' % (URL_LETTERS, sKey))
        cGui().addFolder(cGuiElement(cUtil.unescape(sLabel).strip(), SITE_IDENTIFIER, 'showEntries'), params)
    cGui().setEndOfDirectory()


# Zeichen, an denen die Suche der Seite scheitert: sie sucht den Begriff als Ganzes, und in ihrem Bestand stehen
# & und Apostroph in anderer Form (z. B. „fast & furious" und „ocean's" ohne Treffer).
_SEARCH_SPECIAL = ('&', "'", '\u2019')
# Ersatzsuche: so viele Folgeseiten liest ein Klick hoechstens nach, wenn eine Seite keinen passenden Titel traegt
_ERSATZ_PAGES = 5


def _searchWord(sSearchText):
    """Begriff fuer die Seite: der Suchbegriff oder, steht ein Zeichen aus _SEARCH_SPECIAL darin, sein laengstes
    Stueck ohne so ein Zeichen (die Seite sucht als Ganzes, mehrere Woerter treffen genauer), sonst das laengste
    Wortstueck — showEntries behaelt dann nur, was den ganzen Begriff im Titel traegt.
    """
    if not any(sChar in sSearchText for sChar in _SEARCH_SPECIAL):
        return sSearchText
    aRuns, aRun = [], []
    for sWord in sSearchText.split():
        if any(sChar in sWord for sChar in _SEARCH_SPECIAL):
            if aRun:
                aRuns.append(' '.join(aRun))
            aRun = []
        else:
            aRun.append(sWord)
    if aRun:
        aRuns.append(' '.join(aRun))
    aRuns = [sRun for sRun in aRuns if re.search(r'\w', sRun)]
    if aRuns:
        return max(aRuns, key=len)
    aWords = re.findall(r'\w+', sSearchText)
    return max(aWords, key=len) if aWords else sSearchText


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not entryUrl:
        entryUrl = params.getValue('sUrl')
    sRow = params.getValue('sRow')
    # Weiter-Seite der Suche (der Begriff kommt nur ueber den Parameter): ein Fehler dort kommt nicht als Fenster,
    # es gilt wie beim Blaettern „Kein Eintrag gefunden" — die Leiste der Suche verspricht eine Seite mehr, als es
    # gibt, sobald die letzte Seite voll ist.
    bFolgeseite = not sSearchText and bool(params.getValue('sSearchText'))
    # Ersatzsuche (_searchWord): die Seite hat nur nach einem Wort des Begriffs gesucht
    sWhole = sSearchText or params.getValue('sSearchText') or ''
    bErsatz = bool(sWhole) and _searchWord(sWhole) != sWhole
    sHtmlContent = _request(entryUrl, ignoreErrors=(sGui is not False or bFolgeseite))
    if sRow:
        # Reihe der Startseite: nur der Block dieser Reihe, kein Blaettern.
        params.setParam('sRow', '')
        aResult = []
        for sKey, sLabel, aEntries in _homeRows(sHtmlContent):
            if sKey == sRow:
                aResult = aEntries
                break
    else:
        aResult = _parseCards(sHtmlContent)
        if bErsatz:
            # Nur hier filtert das Addon selbst. Die normale Suche bleibt ohne Titelfilter: die Seite sucht auch in
            # Originaltitel und Beschreibung, ein Filter wuerfe Richtiges weg.
            aResult = [aCard for aCard in aResult if cParser.searchTitle(sWhole, aCard[1])]
            # Traegt die Seite keinen passenden Titel, die Leiste aber eine Folgeseite: gleich weiterblaettern,
            # hoechstens _ERSATZ_PAGES Abrufe je Klick, danach steht der Weiter-Eintrag da. Nur in der Einzelsuche.
            iMore = 0
            while not aResult and not sGui and iMore < _ERSATZ_PAGES:
                sNext = _nextPageUrl(sHtmlContent)
                if not sNext:
                    break
                iMore += 1
                sHtmlContent = _request(sNext, ignoreErrors=True)
                aResult = [aCard for aCard in _parseCards(sHtmlContent) if cParser.searchTitle(sWhole, aCard[1])]
    if not aResult:
        if not sGui:
            # Ersatzsuche: diese Seite traegt keinen passenden Titel, die Seite hat aber weitere — dann steht
            # nur der Weiter-Eintrag da
            if bErsatz and _addNextPage(oGui, sHtmlContent, sWhole):
                oGui.setView('movies')
                oGui.setEndOfDirectory()
            else:
                oGui.showInfo()
        return

    total = len(aResult)
    for sUrl, sName, sThumb, sYear, sDuration, sRating in aResult:
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setMediaType('movie')
        oGuiElement.setThumbnail(sThumb)
        if sYear:
            oGuiElement.setYear(sYear)
        if sDuration:
            oGuiElement.addItemValue('duration', sDuration)
        if sRating:
            oGuiElement.addItemValue('rating', sRating)
        params.setParam('entryUrl', sUrl)
        params.setParam('sName', sName)
        params.setParam('sThumbnail', sThumb)
        oGui.addFolder(oGuiElement, params, False, total)

    if not sGui:
        if not sRow:
            _addNextPage(oGui, sHtmlContent, sSearchText or params.getValue('sSearchText'))
        oGui.setView('movies')
        oGui.setEndOfDirectory()


def _nextPageUrl(sHtmlContent):
    """Adresse der Folgeseite aus der Blaetterleiste, '' auf der letzten Seite oder ohne Leiste."""
    m = _RE_PAGINATION.search(sHtmlContent or '')
    mNext = _RE_PAGE_NEXT.search(m.group(1)) if m else None
    return cUtil.unescape(mNext.group(1)) if mNext else ''


def _addNextPage(oGui, sHtmlContent, sSearchText=False):
    # Beleg fuer die Folgeseite ist der Weiter-Link der Leiste (auf der letzten Seite fehlt er), die Seitenlage
    # kommt aus derselben Leiste. In der Suche wandert der Begriff mit — showEntries erkennt daran die Folgeseite.
    m = _RE_PAGINATION.search(sHtmlContent)
    if not m:
        return
    sNav = m.group(1)
    mNext = _RE_PAGE_NEXT.search(sNav)
    if not mNext:
        return
    mCurrent = _RE_PAGE_CURRENT.search(sNav)
    aNumbers = [int(x) for x in _RE_PAGE_NUMBER.findall(sNav)]
    sPageInfo = ''
    if mCurrent and aNumbers:
        sPageInfo = cGui.pageInfo(int(mCurrent.group(1)), max(aNumbers + [int(mCurrent.group(1))]))
    params = ParameterHandler()
    params.setParam('sUrl', cUtil.unescape(mNext.group(1)))
    if sSearchText:
        params.setParam('sSearchText', sSearchText)
    oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', params, sPageInfo)
    return True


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
    # quote statt quotePlus: das '+' fuer Leerzeichen wuerde in _requestUrl zu %2B ('+' ist dort bewusst nicht
    # sicher); die Seite nimmt %20 genauso (ihre eigenen Sortier-Links nutzen %20).
    showEntries(URL_SEARCH % cParser.urlEncode(_searchWord(sSearchText)), oGui, sSearchText)


def showHosters():
    hosters = []
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    if not sUrl:
        return hosters
    sHtmlContent = _request(sUrl, caching=False)
    # Ein Panel je Player-Reiter; der Link steckt im <template> des Panels.
    aPanels = sHtmlContent.split('data-nfo-player-panel="')[1:]
    for sPanel in aPanels:
        mLabel = _RE_HOSTER_LABEL.search(sPanel)
        mFrame = _RE_HOSTER_IFRAME.search(sPanel)
        if not mFrame:
            continue
        sHosterUrl = mFrame.group(1)
        if 'youtube' in sHosterUrl:
            continue
        # Der Blocked-Check bekommt die volle Adresse: die VOE-Spiegel der Seite
        # tragen Fantasienamen ohne 'voe' darin, nur aus der Adresse findet ResolveURL
        # den Resolver. Angezeigt wird das Label der Seite (VOE, Vidara …).
        isBlocked, sHosterName = cConfig().isBlockedHoster(sHosterUrl)
        if isBlocked:
            continue
        sLabel = cUtil.unescape(mLabel.group(1)).strip() if mLabel else sHosterName
        hosters.append({'link': sHosterUrl, 'name': sHosterName, 'displayedName': sLabel,
                        'languageCode': ''})
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]
