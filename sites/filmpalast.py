# -*- coding: utf-8 -*-
# Python 3

# Always pay attention to the translations in the menu!
# Keine Sprachlogik: die Seite ist deutsch, englische Fassungen fuehrt sie als Genre „Englisch" (in der dynamischen
# Genre-Liste, die (EN)-Kennung kommt ueber die Adresse).

import re
import time
import concurrent.futures
import xbmcgui
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler, REQUEST_ERRORS
from resources.lib.logger import logger
from resources.lib.tools import cParser
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui


SITE_IDENTIFIER = 'filmpalast'
SITE_NAME = 'FilmPalast'
SITE_ICON = 'filmpalast.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'filmpalast.to')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN
URL_MOVIES = URL_MAIN + '/movies/%s'
URL_SEARCH = URL_MAIN + '/search/title/%s'
URL_SERIES = URL_MAIN + '/serien/view'


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.filmpalast.lastSearchText')
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30500), SITE_IDENTIFIER, 'showEntries'), params)  # Neu auf der Seite
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30502), SITE_IDENTIFIER, 'showMoviesMenu'))   # Filme (Submenü)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showSeriesMenu'))   # Serien (Submenü)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'), params)   # Search
    cGui().setEndOfDirectory()


def showMoviesMenu(): # Submenü Filme: Alle Filme / Top Filme / IMDB-Bewertung / Genre / A-Z
    params = ParameterHandler()
    params.setParam('sUrl', URL_MOVIES % 'new')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30542), SITE_IDENTIFIER, 'showEntries'), params)    # All Movies / Alle Filme
    params.setParam('sUrl', URL_MOVIES % 'top')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30509), SITE_IDENTIFIER, 'showEntries'), params)    # Top movies
    params.setParam('sUrl', URL_MOVIES % 'imdb')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30510), SITE_IDENTIFIER, 'showEntries'), params)    # IMDB rating
    params.setParam('sUrl', URL_MOVIES % 'new')
    params.setParam('value', 'genre')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showValue'), params)      # Genre
    params.setParam('value', 'movietitle')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30814), SITE_IDENTIFIER, 'showValue'), params)      # A-Z
    cGui().setEndOfDirectory()


def showSeriesMenu(): # Submenü Serien: Alle / A-Z
    params = ParameterHandler()
    params.setParam('sUrl', URL_SERIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30518), SITE_IDENTIFIER, 'showEntries'), params)    # All Series
    params.setParam('value', 'movietitle')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30814), SITE_IDENTIFIER, 'showValue'), params)      # A-Z
    cGui().setEndOfDirectory()


def _requestUrl(sUrl):
    # Kodiert unmittelbar vor dem Abruf, NIE im Parameter: die Seite schreibt Genre-Links roh mit Umlaut
    # ('/search/genre/Komödie'), urllib bricht sonst mit UnicodeEncodeError ab. '%' bleibt sicher (die Suchadresse aus
    # _searchUrl ist schon kodiert), Leerzeichen werden zu %20.
    return cParser.urlEncode(sUrl, safe=':/?&=%#+')


def showValue():
    params = ParameterHandler()
    value = params.getValue("value")
    oRequest = cRequestHandler(_requestUrl(params.getValue('sUrl')))
    sHtmlContent = oRequest.request()
    pattern = '<section[^>]id="%s">(.*?)</section>' % value
    isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, pattern)
    if isMatch:
        isMatch, aResult = cParser.parse(sContainer, 'href="([^"]+)">([^<]+)')
        aResult = sorted(aResult, key=lambda x: x[1].lower())
        for sUrl, sName in aResult:
            params.setParam('sUrl', sUrl)
            cGui().addFolder(cGuiElement(sName, SITE_IDENTIFIER, 'showEntries'), params)
    if not isMatch:
        cGui().showInfo()
        return
    cGui().setEndOfDirectory()


def _parsePage(sHtmlContent):
    """Parst eine einzelne Seite und gibt (isMatch, aResult) zurück."""
    pattern = r'<article[^>]*>\s*<a href="([^"]+)" title="([^"]+)">\s*<img src=["\']([^"\']+)["\'][^>]*>(.*?)</article>'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    if not isMatch:
        pattern = r'<a[^>]*href="([^"]*)"[^>]*title="([^"]*)"[^>]*>[^<]*<img[^>]*src=["\']([^"\']*)["\'][^>]*>\s*</a>(\s*)</article>'
        isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    return isMatch, aResult if isMatch else []


def _getNextPageUrl(sHtmlContent):
    """Extrahiert die nächste Seiten-URL oder gibt False zurück. Das Muster haengt am VORWAERTS-Link selbst
    (zwischen `>` und `+` kein weiteres Tag): sonst griffe auf der letzten Trefferseite der Link auf Seite 1
    (`href='…/1' >1</a>`) und die Seite antwortete mit 404.
    """
    pattern = r'<a class="pageing[^"]*"\s*href=[\'"]?([^\'">]+)[\'"]?\s*>[^<]*\+\s*</a>'
    isMatch, sNextUrl = cParser.parseSingleResult(sHtmlContent, pattern)
    if isMatch:
        sNextUrl = sNextUrl.replace("'", "").replace('"', '').strip()
        if sNextUrl.startswith('/'):
            sNextUrl = URL_MAIN + sNextUrl
        return sNextUrl
    return False


def _searchUrl(sSearchText, iPage=1):
    """Adresse einer Suchseite: Folgeseiten haengen die Seitenzahl als Pfadstueck an wie der Vorwaerts-Link
    (`/search/title/<begriff>/2`); ob es eine gibt, entscheidet allein dieser Link (jenseits des Endes wiederholt
    die Seite die letzte). quote statt quotePlus (Leerzeichen als %20), gebaut immer aus dem rohen Begriff.
    """
    sUrl = URL_SEARCH % cParser.quote(sSearchText)
    if iPage > 1:
        sUrl += '/%d' % iPage
    return sUrl


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not sSearchText:
        # Weiter-Seite der Suche: Kodi ruft die Funktion neu auf, Begriff und
        # Seitenzahl stehen dann nur noch im Parameter. Ohne den Begriff liefe die
        # Folgeseite ungefiltert.
        sSearchText = params.getValue('sSearchText') or False
    iPage = 1
    nextUrl = False
    if sSearchText:
        iPage = int(params.getValue('page') or 1)
    elif not entryUrl:
        entryUrl = params.getValue('sUrl')
    isTvshow = False

    while True:
        if sSearchText:
            entryUrl = _searchUrl(sSearchText, iPage)
        # Folgeseiten der Suche melden Fehler nicht als Fenster: dort gilt wie beim Blaettern „Kein Eintrag gefunden".
        oRequest = cRequestHandler(_requestUrl(entryUrl), ignoreErrors=(sGui is not False or iPage > 1))
        sHtmlContent = oRequest.request()
        isMatch, aResult = _parsePage(sHtmlContent)
        if not isMatch:
            break
        nextUrl = _getNextPageUrl(sHtmlContent)
        if not sSearchText:
            break
        # Titelfilter wie an allen Filterstellen (cParser.searchTitle, mit Umlaut-Umschrift).
        aResult = [row for row in aResult if cParser.searchTitle(sSearchText, row[1])]
        if aResult or sGui or not nextUrl:
            break
        # Seite nach dem Titelfilter leer, aber der Vorwaerts-Link fuehrt weiter: gleich weiterblaettern statt
        # leere Seiten zu zeigen. Nur in der Einzelsuche, die globale Suche bleibt bei Seite 1.
        iPage += 1
    if not isMatch:
        if not sGui: oGui.showInfo()
        return

    total = len(aResult)
    iShown = 0
    seen_tv_shows = set()

    # KEINE Sortierung, auch nicht in der Suche: jede Liste kommt seitenweise in der Reihenfolge der Seite (neueste
    # zuerst); je Seite A-Z saehe wie eine vollstaendige Liste aus (Sortieren und Blaettern schliessen sich aus).
    for sUrl, sName, sThumbnail, sDummy in aResult:
        isTvshow, _ = cParser.parse(sName, r'S\d\dE\d\d')

        # Dedupe fuer Serien: je Serie nur der erste Folgen-Eintrag, ohne Gross-/Kleinschreibung verglichen
        # (die Seite schreibt dieselbe Serie in beiden Formen); angezeigt wird der Name des ersten Eintrags.
        if isTvshow:
            cleanNameMatch = re.search(r'(.*?)\s*S\d+E\d+', sName, re.IGNORECASE)
            if cleanNameMatch:
                cleanName = cleanNameMatch.group(1).strip()
                if cleanName.lower() in seen_tv_shows:
                    continue
                seen_tv_shows.add(cleanName.lower())
                sName = cleanName

        if sThumbnail.startswith('/'):
            sThumbnail = URL_MAIN + sThumbnail

        # Kein Jahr aus der Karte: nur die Startseite fuehrt es, Filmlisten, Genre, A-Z und Suche nicht — mit Jahr
        # truege derselbe Film je Weg eine andere Adresse (Kodi fuehrt den Gesehen-Haken je Adresse).
        isDuration, sDuration = cParser.parseSingleResult(sDummy, r'(?:Laufzeit|Spielzeit):[^>]([\d]+)')
        isRating, sRating = cParser.parseSingleResult(sDummy, 'Imdb:[^>]([^/]+)')

        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        oGuiElement.setThumbnail(sThumbnail)
        if isDuration: oGuiElement.addItemValue('duration', sDuration)
        if isRating: oGuiElement.addItemValue('rating', sRating.replace(',', '.'))

        if sUrl.startswith('//'):
            params.setParam('entryUrl', 'https:' + sUrl)
        else:
            params.setParam('entryUrl', sUrl)
        
        params.setParam('sName', sName)
        params.setParam('sThumbnail', sThumbnail)
        oGui.addFolder(oGuiElement, params, isTvshow, total)
        iShown += 1

    if sGui:
        return
    # Weiter-Eintrag mit FRISCHEM ParameterHandler: der aus der Schleife traegt noch entryUrl, sName und sThumbnail
    # des LETZTEN Listeneintrags — geerbte Werte sind eine Falle, sobald showEntries mehr als sUrl liest.
    if sSearchText:
        # Suche: eine Seite je Aufruf, die Folgeseite ueber den Weiter-Eintrag mit Begriff und Seitenzahl (ohne
        # Gesamtzahl, die Seite nennt keine); ohne Treffer und ohne Folgeseite kommt „Kein Eintrag gefunden".
        if not iShown:
            oGui.showInfo()
        if nextUrl:
            nextParams = ParameterHandler()
            nextParams.setParam('sSearchText', sSearchText)
            nextParams.setParam('page', iPage + 1)
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', nextParams)
    elif nextUrl:
        nextParams = ParameterHandler()
        nextParams.setParam('sUrl', nextUrl)
        oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', nextParams)
    oGui.setView('tvshows' if isTvshow else 'movies')
    oGui.setEndOfDirectory()

def showSeasons():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sThumbnail = params.getValue("sThumbnail")
    sName = params.getValue('sName')
    sTmdbID = params.getValue('tmdbID') or ''
    oRequest = cRequestHandler(_requestUrl(sUrl))
    sHtmlContent = oRequest.request()
    pattern = r'<a[^>]*class="staffTab"[^>]*data-sid="(\d+)"[^>]*>'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    if not isMatch:
        cGui().showInfo()
        return
    isDesc, sDesc = cParser.parseSingleResult(sHtmlContent, '"description">([^<]+)')
    # Die Reiter stehen im Markup NICHT immer in der richtigen Reihenfolge (Breaking Bad
    # liefert 3, 2, 4, 1, 5). Deshalb nach Nummer sortieren und Doppelte entfernen —
    # bei den uebrigen Serien aendert das nichts, dort steht die Liste schon aufsteigend.
    aResult = sorted({str(int(s)) for s in aResult if str(s).isdigit()}, key=int) or aResult
    total = len(aResult)
    for sSeason in aResult:
        oGuiElement = cGuiElement(cConfig().getLocalizedString(30512) + ' ' + str(sSeason), SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setTVShowTitle(sName)
        oGuiElement.setSeason(sSeason)
        oGuiElement.setMediaType('season')
        if sTmdbID:
            oGuiElement.addItemValue('tmdb_id', sTmdbID)
        oGuiElement.setThumbnail(sThumbnail)
        if isDesc:
            oGuiElement.setDescription(sDesc)
        cGui().addFolder(oGuiElement, params, True, total)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sSeason = params.getValue('season')
    sShowName = params.getValue('TVShowTitle')
    oRequest = cRequestHandler(_requestUrl(sUrl))
    sHtmlContent = oRequest.request()

    # Die Staffelreiter der Seite (data-sid) taugen NICHT als Zuordnung: manche Serien legen mehrere Staffeln in
    # einen Container oder haben fuer einen Reiter keinen eigenen. Verlaesslich ist die Staffelnummer in der Adresse.
    aResult = _episodeLinks(sHtmlContent, sUrl, sSeason)
    if not aResult:
        # Fallback fuer Serien, deren Folgen nicht dem s01e01-Schema folgen:
        # der alte Weg ueber den Container mit passender data-sid.
        pattern = r'<div[^>]*class="staffelWrapperLoop[^"]*"[^>]*data-sid="%s">(.*?)</ul></div>' % sSeason
        isMatch, sContainer = cParser.parseSingleResult(sHtmlContent, pattern)
        if isMatch:
            isMatch, aLinks = cParser.parse(sContainer, 'href="([^"]+)')
            if isMatch:
                aResult = [(l, cParser.parseSingleResult(l, r'e(\d+)')[1]) for l in aLinks]
    if not aResult:
        cGui().showInfo()
        return

    isDesc, sDesc = cParser.parseSingleResult(sHtmlContent, '"description">([^<]+)')
    # Kodi fuehrt Gesehen-Haken und Fortsetzen je Adresse. Der Serieneintrag einer Liste ist eine ihrer Folgen, je
    # Liste eine andere — deren Bild und Jahr duerfen NICHT in die Folge wandern (sonst je Liste eine andere Adresse).
    # Jede Folge traegt ihr eigenes Bild, es liegt unter dem Namen ihrer Adresse (kein Abruf noetig).
    params.setParam('sYear', '')
    total = len(aResult)
    for sUrl, sName in aResult:
        # Eine Form auf allen Sites ("S01E01", cParser.episodeLabel); die Adresse fuehrt die Folge
        # zweistellig (s01e01) — nur das Label, setEpisode bekommt den Wert unveraendert
        oGuiElement = cGuiElement(cParser.episodeLabel(sSeason, sName), SITE_IDENTIFIER, 'showHosters')
        sThumbnail = URL_MAIN + '/files/movies/315/' + sUrl.split('?')[0].rstrip('/').rsplit('/', 1)[-1] + '.jpg'
        oGuiElement.setThumbnail(sThumbnail)
        oGuiElement.setTVShowTitle(sShowName)
        oGuiElement.setSeason(sSeason)
        oGuiElement.setEpisode(sName)
        oGuiElement.setMediaType('episode')
        if sUrl.startswith('//'):
            params.setParam('entryUrl', 'https:' + sUrl)
        else:
            params.setParam('entryUrl', sUrl)
        params.setParam('sThumbnail', sThumbnail)
        if isDesc:
            oGuiElement.setDescription(sDesc)
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def _episodeLinks(sHtmlContent, sSeriesUrl, sSeason):
    """Folgen-Adressen EINER Staffel aus der ganzen Detailseite: gesucht wird nach <serien-slug>-sXXeYY
    mit dem Slug der aufgerufenen Serie (keine fremde Serie, keine andere Staffel), sortiert nach
    Folgennummer, ohne Doppelte.
    """
    sSlug = re.sub(r'-s\d+e\d+.*$', '', sSeriesUrl.split('/stream/')[-1].split('?')[0])
    if not sSlug:
        return []
    try:
        iSeason = int(sSeason)
    except (TypeError, ValueError):
        return []
    # Der Bindestrich vor der Staffelkennung ist OPTIONAL (outlander-s03e10 neben outlanders03e01), und die Folge
    # steht in mehreren Adressformen (// und https://) — deshalb wird ueber die FOLGENNUMMER entdoppelt.
    pattern = r'href="((?://|https?://)[^"]*?/stream/%s-?s0*%de(\d+))"' % (re.escape(sSlug), iSeason)
    aFound = []
    seen = set()
    for sLink, sEp in re.findall(pattern, sHtmlContent):
        try:
            iEp = int(sEp)
        except ValueError:
            continue
        if iEp in seen:
            continue
        seen.add(iEp)
        aFound.append((sLink, sEp))
    aFound.sort(key=lambda x: int(x[1]))
    return aFound


def showHosters():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    if '-english' in sUrl: sLang = '(EN)'
    else: sLang = ''
    sHtmlContent = cRequestHandler(_requestUrl(sUrl), caching=False).request()
    pattern = 'hostName">([^<]+).*?(http[^"]+)'
    releaseQuality = r'class="rb">.*?(\d\d\d+)p\.'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    isQuality, sQuality = cParser.parseSingleResult(sHtmlContent, releaseQuality)
    sInfo = ' '.join(x for x in (sLang, '[%sp]' % sQuality if isQuality else '') if x)
    hosters = []
    if isMatch:
        for sName, sUrl in aResult:
            sName = sName.split(' HD')[0].strip()
            if 'Filemoon' in sName or 'Swiftload' in sName or 'Vidhide' in sName:
                # Referer = einbettende Hauptdomain, aus URL_MAIN statt hartkodiert:
                # wechselt die Domain, bliebe ein Literal auf der alten stehen.
                sUrl = sUrl + '$$' + URL_MAIN + '/'
                if cConfig().isBlockedHoster(sName)[0]: continue  # Hoster aus settings.xml oder deaktivierten Resolver ausschließen
                hoster = {'link': sUrl, 'name': sName, 'displayedName': '%s [I]%s[/I]' % (sName, sInfo) if sInfo else sName, 'languageCode': sLang}
                if isQuality: hoster['quality'] = sQuality
                hosters.append(hoster)
            else:
                if cConfig().isBlockedHoster(sName)[0]: continue # Hoster aus settings.xml oder deaktivierten Resolver ausschließen
                hoster = {'link': sUrl, 'name': sName, 'displayedName': '%s [I]%s[/I]' % (sName, sInfo) if sInfo else sName, 'languageCode': sLang}
                if isQuality: hoster['quality'] = sQuality
                hosters.append(hoster)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters

def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.filmpalast.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText: return
        win.setProperty('xstream.filmpalast.lastSearchText', sSearchText)
    # Das Verzeichnis schliesst showEntries selbst ab — so wie bei jeder
    # Weiter-Seite der Suche, die Kodi direkt dort aufruft.
    _search(False, sSearchText)


def _search(oGui, sSearchText):
    showEntries(False, oGui, sSearchText)
