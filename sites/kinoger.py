# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!
# WAF: vor der Seite haengt der Fremd-WAF HostAdmin.online (Pruefseite mit Proof-of-Work, Status 200). Alle Abrufe
# laufen ueber _requestGated(): erkennen, lokal rechnen (captcha/local/), einreichen, einmal neu holen. Die Freigabe
# haengt an zwei Cookies, am User-Agent und an der IP — der UA ist fest, die Cookies werden gesichert.

import concurrent.futures
import json
import re
import time
import xbmcgui

from http.cookiejar import LWPCookieJar
from urllib.request import Request

from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler, REQUEST_ERRORS
from resources.lib.logger import logger
from resources.lib.tools import cParser
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui
from resources.lib.captcha.local import is_hostadmin_background, is_hostadmin_gate, solve_hostadmin, HOSTADMIN_VERIFY_PATH


SITE_IDENTIFIER = 'kinoger'
SITE_NAME = 'KinoGer'
SITE_ICON = 'kinoger.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'kinoger.com')
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN
URL_SERIES = URL_MAIN + '/stream/serie/'
# Die Suche geht als Formular an die Startadresse, nicht an /index.php?do=search: auf jede Adresse mit do=search
# in der Zeile legt die Seite eine Cloudflare-Pruefung (403), die Kodi nicht loesen kann — mit do, subaction und
# story nur im Rumpf antwortet dieselbe Seite mit der Trefferliste (auch die Folgeseiten ueber search_start).
URL_SEARCH = URL_MAIN + '/'

# Hoster: kinoger versteckt sie hinter eigenen Domains, der Name des JavaScript-Blocks (pw./fsst./go./ollhd.) sagt
# NICHTS ueber den Hoster — er wird nur an der URL erkannt. Jede Domain laeuft ueber ResolveURL (welche Subdomain
# welchem Hoster gehoert, entscheidet ResolveURL); ohne passendes Plugin faellt sie ueber isBlockedHoster raus.

# kinoger.be und kinoger.re (Byse) sind an die Einbettseite gebunden: ohne passenden Referer liefert der Embed
# "Video embed restricted" bzw. die Byse-API 403. Der Referer geht ueber die $$-Konvention an ResolveURL (wie in
# filmpalast.py); URL_MAIN statt fester Adresse, so folgt er der Domain-Einstellung des Plugins.
HOST_REFERER_REQUIRED = ('kinoger.be', 'kinoger.re')


# WAF (HostAdmin.online): frei ist die Seite nur mit BEIDEN Cookies (ha-waf-ticket-secure von der Pruefseite,
# ha-waf-hash-secure aus der Antwort auf die Einreichung), demselben User-Agent wie beim Loesen und derselben IP.
# Eine Freigabe gilt fuer alle Pfade; wie lange sie traegt, haengt vom Besucher ab (ha-waf-hist braucht sie nicht).
class _HeaderResponse:
    """Minimal-Antwort fuer LWPCookieJar.make_cookies(): kennt nur info()."""

    def __init__(self, oHeaders):
        self._oHeaders = oHeaders

    def info(self):
        return self._oHeaders


def _saveResponseCookies(oRequest, sUrl):
    """Set-Cookie-Zeilen der letzten Antwort von Hand in die Cookie-Datei schreiben. Der requestHandler legt die
    Cookies jeder Antwort selbst in die Dose der Domain (_cookieJar) — der Weg hier ist doppelt, aber unschaedlich
    (dieselben Cookies, dieselbe Dose); er bleibt, bis die WAF-Freigabe ohne ihn belegt ist.
    """
    oHeaders = oRequest.getResponseHeader()
    if not hasattr(oHeaders, 'get_all'):
        return
    try:
        for oCookie in LWPCookieJar().make_cookies(_HeaderResponse(oHeaders), Request(sUrl)):
            oRequest.setCookie(oCookie)
    except Exception as e:
        logger.error('%s: Cookies der Antwort nicht gesichert: %s' % (SITE_NAME, e))


def _passWaf(sGateHtml):
    """Pruefseite loesen und einreichen -> True, wenn der WAF die Loesung annimmt."""
    aBody = solve_hostadmin(sGateHtml)
    if not aBody:
        return False
    sVerifyUrl = URL_MAIN + HOSTADMIN_VERIFY_PATH
    # data als str = roher JSON-Rumpf (ohne eigenen Content-Type setzt der Handler form-urlencoded). KOMPAKT
    # serialisieren: der WAF haelt `data` bytegleich gegen seinen Hash, mit Standard-Trennzeichen lehnt er ab (403).
    # ignoreErrors: eine Ablehnung bekommt kein Fenster, der Aufrufer meldet ueber die leere Liste.
    oVerify = cRequestHandler(sVerifyUrl, caching=False, ignoreErrors=True, method='POST',
                              data=json.dumps(aBody, separators=(',', ':')))
    oVerify.addHeaderEntry('Content-Type', 'application/json')
    oVerify.addHeaderEntry('Accept', '*/*')
    oVerify.addHeaderEntry('Origin', URL_MAIN)
    oVerify.addHeaderEntry('Referer', URL_MAIN + '/')
    oVerify.request()
    # Nur der Statuscode zaehlt: die Antwort ist bei Erfolg leer, und ein
    # Fehler-Klartext des Handlers darf nie als Erfolg durchgehen.
    if str(oVerify.getStatus()) != '200':
        logger.error('%s: WAF hat die Loesung nicht angenommen (Status %s)' % (SITE_NAME, oVerify.getStatus()))
        return False
    _saveResponseCookies(oVerify, sVerifyUrl)
    return True


def _requestGated(oRequest):
    """request() mit WAF-Behandlung, EIN Anlauf je Aufruf: bei einer Pruefseite den Cache-Eintrag verwerfen
    (sie kommt mit 200 und wurde gecacht), loesen, einreichen, EINMAL neu holen — mehr nicht, die Gegenseite
    kippt unter Last. Scheitert etwas, kommt '' zurueck; eine Inhaltsseite mit WAF im Hintergrund ist Inhalt.
    """
    sHtmlContent = oRequest.request()
    if not sHtmlContent or sHtmlContent in REQUEST_ERRORS or not is_hostadmin_gate(sHtmlContent):
        if is_hostadmin_background(sHtmlContent):
            # Inhalt mit Hintergrund-Pruefung: die frischt im Browser nur die
            # Freigabe auf, der Inhalt gilt. Geloest wird erst an der Pruefseite.
            logger.info('%s: WAF prueft nur im Hintergrund, Inhalt uebernommen' % SITE_NAME)
        return sHtmlContent
    oRequest.dropCacheEntry()
    logger.info('%s: WAF-Pruefseite erkannt, loese lokal' % SITE_NAME)
    _saveResponseCookies(oRequest, URL_MAIN + '/')
    if not _passWaf(sHtmlContent):
        return ''
    sHtmlContent = oRequest.request()
    if not sHtmlContent or sHtmlContent in REQUEST_ERRORS:
        return sHtmlContent
    if is_hostadmin_gate(sHtmlContent):
        oRequest.dropCacheEntry()
        logger.error('%s: WAF zeigt nach der Freigabe wieder die Pruefseite' % SITE_NAME)
        return ''
    logger.info('%s: WAF-Pruefung bestanden' % SITE_NAME)
    return sHtmlContent


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.kinoger.lastSearchText')
    params = ParameterHandler()
    params.setParam('sUrl', URL_MAIN + '/')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30500), SITE_IDENTIFIER, 'showEntries'), params)  # Neu auf der Seite
    params.setParam('sUrl', URL_SERIES)
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30511), SITE_IDENTIFIER, 'showEntries'), params)  # Serien
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30506), SITE_IDENTIFIER, 'showGenre'))  # Genre
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))  # Suche
    cGui().setEndOfDirectory()


def showGenre():
    params = ParameterHandler()
    oRequest = cRequestHandler(URL_MAIN)
    sHtmlContent = _requestGated(oRequest)
    # Markup: <li class="links"><a href="/main/action/"><img ... /> Action</a></li>, der erste Eintrag mit <b>...</b>.
    # KEIN .*?/>-Pattern: der requestHandler entfernt Zeilenumbrueche, ein solches Pattern liefe ins naechste <li> und
    # paarte die URL von Eintrag N mit dem Namen von Eintrag N+1.
    pattern = r'<li class="links"><a href="([^"]+)"><img[^>]*/>\s*(?:<b>)?([^<]+?)(?:</b>)?</a>'
    isMatch, aResult = cParser.parse(sHtmlContent, pattern)
    if not isMatch:
        cGui().showInfo()
        return

    # Die Sidebar der Seite IST das Menue ("Alle Filme" + Genres). Raus: "Alle Filme" (steht als "Neu auf der Seite"
    # im Hauptmenue), "Serie" (identisch mit URL_SERIES) und "Erwachsene" (wie bei den anderen Sites ausgeblendet).
    skip = ('/main/serie/', '/main/erwachsene/')
    for sUrl, sName in aResult:
        if not sUrl.startswith('/main/') or sUrl in skip:
            continue
        params.setParam('sUrl', URL_MAIN + sUrl)
        cGui().addFolder(cGuiElement(sName.strip(), SITE_IDENTIFIER, 'showEntries'), params)
    cGui().setEndOfDirectory()


def _searchRequest(sSearchText, iPage=1, bIgnoreErrors=False):
    """Abruf einer Suchseite: ein Formular (do=search im Rumpf), die Folgeseiten blaettern ueber search_start und
    result_from wie das list_submit-JS der Seite. Der Weiter-Eintrag traegt nur Begriff und Seitenzahl, der Abruf
    entsteht hier aus dem rohen Begriff.
    """
    oRequest = cRequestHandler(URL_SEARCH, ignoreErrors=bIgnoreErrors)
    oRequest.addParameters('do', 'search')
    oRequest.addParameters('subaction', 'search')
    oRequest.addParameters('story', sSearchText)
    oRequest.addParameters('titleonly', '3')
    oRequest.addParameters('submit', 'submit')
    if iPage > 1:
        oRequest.addParameters('search_start', str(iPage))
        oRequest.addParameters('result_from', str((iPage - 1) * 12 + 1))
    return oRequest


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
    bNext, iLast = False, 1
    if sSearchText:
        iPage = int(params.getValue('page') or 1)
        entryUrl = URL_SEARCH   # die Serienerkennung unten prueft die Adresse auf /serie/
    elif not entryUrl:
        entryUrl = params.getValue('sUrl')
    pattern = 'class="title".*?href="([^"]+)">([^<]+).*?src="([^"]+)(.*?)</a> </span>'
    while True:
        if sSearchText:
            # Folgeseiten der Suche melden Fehler nicht als Fenster: dort gilt wie beim Blaettern
            # „Kein Eintrag gefunden".
            oRequest = _searchRequest(sSearchText, iPage, sGui is not False or iPage > 1)
        else:
            oRequest = cRequestHandler(entryUrl, ignoreErrors=(sGui is not False))
        sHtmlContent = _requestGated(oRequest)
        isMatch, aResult = cParser.parse(sHtmlContent, pattern)
        if not sSearchText or not isMatch:
            break
        # Titelfilter wie an allen Filterstellen (cParser.searchTitle, normalisiert)
        aResult = [row for row in aResult if cParser.searchTitle(sSearchText, row[1])]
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
    iShown = 0
    isTvshow = False
    for sUrl, sName, sThumbnail, sDummy in aResult:
        # Serie erkennen: Staffel im Titel, Serien-Kategorie oder der Staffel-Marker rechts oben im Eintrag
        # (<div style="text-align:right;">S01-03E01-06); die Seite setzt das <b> mal VOR, mal HINTER das <div> —
        # beide Formen muessen greifen, sonst gelten die meisten Serien als Film.
        isTvshow = bool(re.search(r'text-align:right;">(?:<b>)?S\d', sDummy)) \
            or 'staffel' in sName.lower() or '/serie/' in entryUrl
        sName = sName.strip()
        # Jahr aus dem Namen trennen: "The Odyssey (2026)"
        sYear = ''
        isYear, aYear = cParser.parse(sName, r'(.*?)\s+\((\d{4})\)')
        if isYear and aYear:
            sName, sYear = aYear[0]
            sName = sName.strip()
        if sThumbnail.startswith('/'):
            sThumbnail = URL_MAIN + sThumbnail
        isDesc, sDesc = cParser.parseSingleResult(sDummy, '(?:</b></div>|</div></b>|</b>)([^<]+)')
        isDuration, sDuration = cParser.parseSingleResult(sDummy, r'(?:Laufzeit|Spielzeit).*?([\d]+)')

        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showSeasons' if isTvshow else 'showHosters')
        oGuiElement.setMediaType('tvshow' if isTvshow else 'movie')
        oGuiElement.setThumbnail(sThumbnail)
        if sYear:
            oGuiElement.setYear(sYear)
        if isDesc:
            oGuiElement.setDescription(sDesc.strip())
        if isDuration:
            oGuiElement.addItemValue('duration', sDuration)
        params.setParam('entryUrl', sUrl)
        params.setParam('sThumbnail', sThumbnail)
        params.setParam('searchTitle', sName)
        oGui.addFolder(oGuiElement, params, isTvshow, total)
        iShown += 1
    if sGui:
        return
    if sSearchText:
        # Suche: eine Seite je Aufruf, die Folgeseite ueber den Weiter-Eintrag mit Begriff und Seitenzahl; ohne
        # Treffer und ohne Folgeseite kommt „Kein Eintrag gefunden".
        if not iShown:
            oGui.showInfo()
        if bNext:
            nextParams = ParameterHandler()
            nextParams.setParam('sSearchText', sSearchText)
            nextParams.setParam('page', iPage + 1)
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', nextParams, cGui.pageInfo(iPage, iLast))
    else:
        # Seitenlage fuer den Weiter-Eintrag: die hoechste Zahl der Leiste ist das Listenende (bei langen Listen
        # hinter der „…"-Auslassung), die aktive Seite steht als <span> in derselben Leiste.
        sPageInfo = ''
        isMatchNav, sNav = cParser.parseSingleResult(sHtmlContent, r'class=\"navigation\"[^>]*>(.*?)</div>')
        if isMatchNav:
            isMatchCur, sCurrent = cParser.parseSingleResult(sNav, r'<span[^>]*>(\d+)</span>')
            aPages = [int(x) for x in re.findall(r'>(\d{1,6})<', sNav)]
            if isMatchCur and aPages:
                sPageInfo = cGui.pageInfo(sCurrent, max(aPages))
        isMatchNextPage, sNextUrl = cParser.parseSingleResult(sHtmlContent, r'<a[^>]href="([^"]+)">vorw')
        if isMatchNextPage:
            params.setParam('sUrl', sNextUrl)
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', params, sPageInfo)
    oGui.setView('tvshows' if isTvshow else 'movies')
    oGui.setEndOfDirectory()


def _parseProviderMatrix(sHtmlContent):
    """Alle Player-Bloecke der Seite als Matrix {jsName: [[Staffel1-URLs], [Staffel2-URLs], ...]} aus
    <script>pw.init(); pw.show(3,[['S1E1','S1E2'],['S2E1']])</script> (Filme: eine "Staffel", eine "Episode").
    Nur echte http-URLs, Platzhalter wie 'ссылка' fliegen raus — sonst stimmt die Episodenzaehlung nicht.
    """
    matrix = {}
    for sProvider, sData in re.findall(r"(\w+)\.show\(\s*\d+\s*,\s*(\[\[.*?\]\])\s*[,)]", sHtmlContent):
        aSeasons = []
        for sSeason in re.findall(r'\[([^\[\]]*)\]', sData):
            aEpisodes = [u.strip() for u in re.findall(r"'([^']*)'", sSeason) if u.strip().startswith('http')]
            aSeasons.append(aEpisodes)
        if aSeasons:
            matrix[sProvider] = aSeasons
    return matrix


def _episodeUrls(matrix, iSeasonIdx, iEpisodeIdx):
    """Alle Hoster-URLs einer Episode ueber alle Player-Bloecke hinweg."""
    aUrls = []
    for aSeasons in matrix.values():
        if iSeasonIdx < len(aSeasons) and iEpisodeIdx < len(aSeasons[iSeasonIdx]):
            aUrls.append(aSeasons[iSeasonIdx][iEpisodeIdx])
    return aUrls


def showSeasons():
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sThumbnail = params.getValue('sThumbnail') if params.exist('sThumbnail') else ''
    sName = params.getValue('searchTitle')
    oRequest = cRequestHandler(sUrl)
    sHtmlContent = _requestGated(oRequest)
    matrix = _parseProviderMatrix(sHtmlContent)
    if not matrix:
        cGui().showInfo()
        return

    # Staffelzahl = Maximum ueber alle Bloecke. Die Bloecke sind NICHT gleich lang:
    # live hatte ein Block 0 Episoden in Staffel 2, ein anderer 8.
    total = max(len(aSeasons) for aSeasons in matrix.values())
    if total == 1:  # nur eine Staffel -> Ordner-Ebene sparen, HTML weiterreichen
        showEpisodes(staffel='1', htmlContent=sHtmlContent)
        return

    for iSeason in range(1, total + 1):
        oGuiElement = cGuiElement(cConfig().getLocalizedString(30512) + ' %d' % iSeason, SITE_IDENTIFIER, 'showEpisodes')
        oGuiElement.setMediaType('season')
        oGuiElement.setTVShowTitle(sName)
        oGuiElement.setSeason(iSeason)
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        params.setParam('staffel', str(iSeason))
        cGui().addFolder(oGuiElement, params, True, total)
    cGui().setView('seasons')
    cGui().setEndOfDirectory()


def showEpisodes(staffel=None, htmlContent=None):
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    sName = params.getValue('searchTitle')
    sThumbnail = params.getValue('sThumbnail') if params.exist('sThumbnail') else ''
    # staffel/htmlContent kommen von showSeasons (Single-Staffel-Skip), sonst aus den Parametern.
    sStaffel = staffel if staffel is not None else params.getValue('staffel')
    if htmlContent is not None:
        sHtmlContent = htmlContent
    else:
        oRequest = cRequestHandler(sUrl)
        sHtmlContent = _requestGated(oRequest)
    matrix = _parseProviderMatrix(sHtmlContent)
    if not matrix:
        cGui().showInfo()
        return

    iSeasonIdx = int(sStaffel) - 1
    total = max((len(a[iSeasonIdx]) if iSeasonIdx < len(a) else 0) for a in matrix.values())
    if not total:
        cGui().showInfo()
        return

    for iEpisode in range(1, total + 1):
        aUrls = _episodeUrls(matrix, iSeasonIdx, iEpisode - 1)
        if not aUrls:
            continue
        # Eine Form auf allen Sites ("S01E05", cParser.episodeLabel) — ohne Seriennamen, der steht als TVShowTitle am Eintrag
        sTitle = cParser.episodeLabel(sStaffel, iEpisode)
        oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setMediaType('episode')
        oGuiElement.setTVShowTitle(sName)
        oGuiElement.setSeason(sStaffel)
        oGuiElement.setEpisode(iEpisode)
        if sThumbnail:
            oGuiElement.setThumbnail(sThumbnail)
        params.setParam('sLinks', '|'.join(aUrls))
        cGui().addFolder(oGuiElement, params, False, total)
    cGui().setView('episodes')
    cGui().setEndOfDirectory()


def _buildHosters(aUrls):
    """Hoster-Dicts aus den Player-URLs, erkannt nur an der Domain: hat ResolveURL einen Resolver, wird
    durchgereicht, sonst faellt der Eintrag ueber isBlockedHoster raus (kinoger.be/.re mit Referer, oben). Der
    Blocked-Check nimmt den VOLLEN Hostnamen: mit 'Kinoger' passten alle Subdomains auf den KinoGer-Resolver.
    """
    hosters = []
    for sUrl in aUrls:
        sUrl = sUrl.strip()
        if not sUrl.startswith('http'):
            continue
        if 'youtube.com' in sUrl or 'youtu.be' in sUrl:
            continue  # Trailer im Player-Block — ResolveURL wuerde ihn als Hoster aufloesen
        sName = cParser.urlparse(sUrl)  # voller Hostname, siehe Docstring
        if cConfig().isBlockedHoster(sName)[0]:  # Hoster aus settings.xml oder ohne Resolver ausschliessen
            logger.info('kinoger: kein Resolver oder geblockt: %s' % sUrl)
            continue
        sLink = sUrl
        # sName kommt aus cParser.urlparse und ist Title-Case ('Kinoger.Be'), daher .lower()
        if sName.lower() in HOST_REFERER_REQUIRED:
            sLink = '%s$$%s/' % (sUrl, URL_MAIN)  # Referer fuer ResolveURL, siehe oben
        hosters.append({'link': sLink, 'name': sName, 'displayedName': sName})
    return hosters


def showHosters():
    params = ParameterHandler()
    if params.exist('sLinks'):  # Serie: Episoden-URLs kommen aus showEpisodes
        aUrls = [u for u in params.getValue('sLinks').split('|') if u]
    else:  # Film: Player-Bloecke von der Filmseite holen
        sUrl = params.getValue('entryUrl')
        sHtmlContent = _requestGated(cRequestHandler(sUrl, caching=False))
        matrix = _parseProviderMatrix(sHtmlContent)
        aUrls = []
        for aSeasons in matrix.values():
            for aEpisodes in aSeasons:
                aUrls.extend(aEpisodes)
    hosters = _buildHosters(aUrls)
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.kinoger.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30281))
        if not sSearchText:
            return
        win.setProperty('xstream.kinoger.lastSearchText', sSearchText)
    # Das Verzeichnis schliesst showEntries selbst ab — so wie bei jeder
    # Weiter-Seite der Suche, die Kodi direkt dort aufruft.
    _search(False, sSearchText)


def _search(oGui, sSearchText):
    showEntries(False, oGui, sSearchText)
