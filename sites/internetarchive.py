# -*- coding: utf-8 -*-
# Python 3
# Always pay attention to the translations in the menu!


import json
import re
from urllib.parse import urlencode

import xbmcgui
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.logger import logger
from resources.lib.tools import cParser, cUtil
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.config import cConfig
from resources.lib.gui.gui import cGui

SITE_IDENTIFIER = 'internetarchive'
SITE_NAME = 'Internet Archive'
SITE_ICON = 'internetarchive.png'

if cConfig().getSetting('global_search_' + SITE_IDENTIFIER) == 'false':
    SITE_GLOBAL_SEARCH = False
    logger.info('-> [SitePlugin]: globalSearch for %s is deactivated.' % SITE_NAME)

DOMAIN = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '.domain', 'archive.org')
DOMAIN_CHECK = False    # feste Adresse ohne Domain-Feld in den Einstellungen: der Domain-Check laesst die Seite aus
STATUS = cConfig().getSetting('plugin_' + SITE_IDENTIFIER + '_status')
ACTIVE = cConfig().getSetting('plugin_' + SITE_IDENTIFIER)

URL_MAIN = 'https://' + DOMAIN
URL_MOVIE = URL_MAIN + '/details/'
URL_SEARCH_API = URL_MAIN + '/advancedsearch.php'

# Eintraege je Seite: ein grosser Wert hiesse, bei JEDEM Aufruf zehntausende Eintraege zu holen und die meisten
# nach dem Filtern wieder zu verwerfen.
ITEMS_PER_PAGE = 50
# Die API gibt hoechstens 10.000 Treffer heraus (danach nur ein Fehlerfeld, „[DEEP_PAGING] …"): Seitenlage und
# Weiter-Eintrag enden deshalb bei Seite 200 (_hasNextPage).
MAX_PAGES = 200

# Sammlungen, die nicht ins Menue sollen — gegen Kennung UND Titel geprueft, weil die Seite beides frei vergibt.
# (Die leeren Programm-Sammlungen des TV-Archivs schliesst schon die Abfrage in menuCollections aus.)
BLOCKED_WORDS = ('hentai', 'adult', 'erotic', 'porn', 'xxx', 'nsfw', 'nude',
                 'playboy', 'fetish', 'bdsm')

# Sprachkennungen je xStream-Einstellung (1 Deutsch, 2 Englisch, 3 Japanisch): die Seite laesst das Sprachfeld frei
# beschriften, deshalb ISO-Kurzformen (zwei- und dreistellig), englischer Name und bei Deutsch die Eigenbezeichnung
# (die Suche vergleicht wortweise ohne Gross-/Kleinschreibung). Aus derselben Tabelle entstehen Abfrage und _langOk.
LANG_TOKENS = {'1': ('ger', 'german', 'deu', 'de', 'deutsch'),
               '2': ('eng', 'english', 'en'),
               '3': ('jpn', 'japanese', 'jap', 'ja', 'jp')}
LANG_FILTER = {k: '(' + ' OR '.join(v) + ')' for k, v in LANG_TOKENS.items()}

# Woerter, die eine Untertitel- oder Textspur ankuendigen. Steht die gesuchte
# Sprache im selben Teilsatz wie eines davon, ist sie nur Untertitel.
_RE_SUB_WORD = re.compile(r'^(?:sub.*|cc|untertitel|text|titles)$')
# Trenner zwischen den Teilsaetzen eines Sprachfelds: Komma, Semikolon,
# Schraegstrich, Plus, Und-Zeichen, das Wort „with" und die Seitenmarke ':::'
_RE_LANG_CLAUSE = re.compile(r'[,;/|+&]|\bwith\b|\bw/|:::')
_RE_LANG_PAREN = re.compile(r'\([^)]*\)')
_RE_LANG_WORD = re.compile(r'[^\W\d_]+')

# Playlist des Seiten-Players: die Embed-Seite traegt sie als JSON-Array im playlist-Attribut des play-av-Elements
# (je Video Titel, Datei(en), Vorschaubild) — die einzige fertige Videoliste, die Suche verraet die Videozahl nicht.
_RE_PLAYLIST = re.compile(r"playlist='(\[.*?\])'", re.DOTALL)

# Beim Blaettern ist eine feste Sortierung PFLICHT: der interne Rang schwankt zwischen Abfragen (derselbe Film auf
# Seite 1 und 3); die eindeutige Kennung als ZWEITES Kriterium entscheidet die Gleichstaende (oft Null Downloads).
SORT_COLLECTIONS = ('num_favorites desc', 'identifier asc')
SORT_ENTRIES = ('downloads desc', 'identifier asc')


def _apiUrl(sQuery, aFields, iPage=1, aSort=(), iRows=ITEMS_PER_PAGE):
    """Abfrage-URL fuer die Suchschnittstelle der Seite. Der Sprachfilter steckt bewusst IN der Abfrage: der Server
    liefert nur, was gebraucht wird, statt die ganze Sammlung in Python auszusortieren.
    """
    aParams = [('q', sQuery), ('rows', str(iRows)), ('page', str(iPage)),
               ('output', 'json')]
    for sSort in aSort:
        aParams.append(('sort[]', sSort))
    for sField in aFields:
        aParams.append(('fl[]', sField))
    return URL_SEARCH_API + '?' + urlencode(aParams)


def _langQuery():
    """Sprachbedingung fuer die Abfrage, passend zur xStream-Einstellung. Bei „alle Sprachen" wird BEWUSST nicht
    gefiltert — auch spanische, tuerkische oder japanische Titel bleiben drin.
    """
    sLanguage = cConfig().getSetting('prefLanguage')
    sFilter = LANG_FILTER.get(sLanguage)
    return ' AND language:%s' % sFilter if sFilter else ''


def load():
    logger.info('Load %s' % SITE_NAME)
    xbmcgui.Window(10000).clearProperty('xstream.internetarchive.lastSearchText')
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30543), SITE_IDENTIFIER, 'menuCollections'))  # Kollektionen
    cGui().addFolder(cGuiElement(cConfig().getLocalizedString(30520), SITE_IDENTIFIER, 'showSearch'))   # Search
    cGui().setEndOfDirectory()


def _hasNextPage(iPage, iTotal):
    """Gibt es hinter iPage noch eine Seite? Die Gesamtzahl der API zaehlt, aber
    nur bis zum Deckel MAX_PAGES — dieselbe Grenze wie in _pageInfo."""
    return iPage < MAX_PAGES and iPage * ITEMS_PER_PAGE < int(iTotal)


def _pageInfo(iPage, iTotal):
    """Seitenlage fuer den Weiter-Eintrag. Die API nennt die Gesamtzahl
    (numFound), daraus ergibt sich die Seitenzahl; mehr als MAX_PAGES gibt die
    API nicht heraus, deshalb der Deckel."""
    return cGui.pageInfo(iPage, min(-(-int(iTotal) // ITEMS_PER_PAGE), MAX_PAGES))


def menuCollections():
    """Sammlungen der Seite auflisten — dynamisch von der Seite, sortiert nach Beliebtheit (sie fuehrt tausende
    Filmsammlungen, eine feste Liste veraltet).
    """
    oGui = cGui()
    iPage = int(ParameterHandler().getValue('page') or 1)

    # Die Programm-Sammlungen des TV-Nachrichtenarchivs (Kennung TVPROGRAM-…) liefern in der Suche nichts:
    # ausgeschlossen in der ABFRAGE, nicht in der Schleife — nur so stimmen Seitenzahl und Blaettern. Der Bindestrich
    # gehoert zum Muster, sonst fiele die echte Sammlung „tvprograms" mit raus (Vergleich ohne Gross-/Kleinschreibung).
    sUrl = _apiUrl('mediatype:collection AND collection:movies AND NOT identifier:TVPROGRAM-*',
                   ['identifier', 'title', 'num_favorites'],
                   iPage=iPage, aSort=SORT_COLLECTIONS)
    oRequest = cRequestHandler(sUrl)
    jSearch = oRequest.requestJson()
    # Jenseits der letzten Seite antwortet die Seite nur mit einem Fehlerfeld
    # und OHNE Ergebnisblock — ohne diese Pruefung bricht das Addon dort ab.
    if not jSearch or 'response' not in jSearch:
        oGui.showInfo()
        return
    aResults = jSearch['response']['docs']
    iTotal = int(jSearch['response'].get('numFound', 0))

    for i in aResults:
        sId = str(i.get('identifier', ''))
        sName = str(i.get('title', '')) or sId
        if not sId:
            continue
        if _isBlocked(sId, sName):
            continue
        # Jeder Eintrag bekommt einen EIGENEN ParameterHandler — ein
        # gemeinsamer wuerde seine Werte an die folgenden Eintraege vererben.
        params = ParameterHandler()
        params.setParam('sColl', sId)
        params.setParam('page', 1)
        oGui.addFolder(cGuiElement(sName, SITE_IDENTIFIER, 'showCollections'), params)

    # Blaettern, solange die Seite noch mehr fuehrt
    if _hasNextPage(iPage, iTotal):
        params = ParameterHandler()
        params.setParam('page', iPage + 1)
        oGui.addNextPage(SITE_IDENTIFIER, 'menuCollections', params, _pageInfo(iPage, iTotal))
    oGui.setEndOfDirectory()


def _isBlocked(sId, sName):
    """Erwachsenen-Sammlungen aussortieren: geprueft wird gegen Kennung und Titel zusammen, harmlose werden nicht
    mitgefangen.
    """
    sTest = ('%s %s' % (sId, sName)).lower()
    return any(w in sTest for w in BLOCKED_WORDS)

def showCollections(entryUrl=False, sGui=False):
    """Filme einer Sammlung auflisten; der Sprachfilter steckt in der ABFRAGE (_buildQuery), die Seite liefert gleich
    nur das Passende.
    """
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    sColl = params.getValue('sColl')
    iPage = int(params.getValue('page') or 1)
    if not sColl:
        if not sGui:
            oGui.showInfo()
        return

    sQuery = 'collection:"%s" AND mediatype:movies%s' % (sColl, _langQuery())
    sUrl = _apiUrl(sQuery, ['description', 'identifier', 'language', 'title', 'year'],
                   iPage=iPage, aSort=SORT_ENTRIES)
    oRequest = cRequestHandler(sUrl, ignoreErrors=(sGui is not False))
    jSearch = oRequest.requestJson()
    if not jSearch or 'response' not in jSearch:
        if not sGui:
            oGui.showInfo()
        return
    aResults = jSearch['response']['docs']
    iTotal = int(jSearch['response'].get('numFound', 0))
    if not aResults:
        if not sGui:
            oGui.showInfo()
        return

    for i in aResults:
        sId = str(i.get('identifier', ''))
        sName = str(i.get('title', ''))
        if not sId or not sName:
            continue
        if not _langOk(i.get('language')):
            continue
        # Jeder Eintrag ist ein ORDNER auf showParts: er kann mehrere Filme enthalten, wie viele
        # weiss erst die Embed-Seite (files_count zaehlt auch Vorschaubilder und Metadateien).
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showParts')
        # Die Sprache kommt mal als Text, mal als Liste — beides wird ein Wert: er steht nur im Label
        # der Zeile (gui.createListItem), eine Liste stuende dort roh. hoster.py liest ihn nicht.
        oGuiElement.setLanguage(_firstLang(i.get('language')))
        if 'year' in i and len(str(i['year'])) == 4:
            oGuiElement.setYear(i['year'])
        if i.get('description'):
            oGuiElement.setDescription(_descText(i['description']))
        oGuiElement.setMediaType('movie')
        # Eigener ParameterHandler je Eintrag — sonst erben die folgenden
        # Eintraege die Werte des vorherigen.
        oParams = ParameterHandler()
        oParams.setParam('entryUrl', URL_MOVIE + sId)
        oParams.setParam('sName', sName)
        oGui.addFolder(oGuiElement, oParams, True, len(aResults))

    if not sGui:
        if _hasNextPage(iPage, iTotal):
            oParams = ParameterHandler()
            oParams.setParam('sColl', sColl)
            oParams.setParam('page', iPage + 1)
            oGui.addNextPage(SITE_IDENTIFIER, 'showCollections', oParams, _pageInfo(iPage, iTotal))
        oGui.setView('movies')
        oGui.setEndOfDirectory()


def _stripSubParen(oMatch):
    """Klammerzusatz entfernen, wenn er nur die Untertitel beschreibt („ger (English subtitles)" -> Ton ger). Eine
    Klammer OHNE Sprachangabe wie „(subtitles)" bleibt: „English (subtitles)" behauptet nur englische Untertitel.
    """
    aWoerter = _RE_LANG_WORD.findall(oMatch.group(0))
    iSub = sum(1 for w in aWoerter if _RE_SUB_WORD.match(w))
    return ' ' if 0 < iSub < len(aWoerter) else oMatch.group(0)


def _langOk(oLang):
    """Fuehrt der Eintrag die gewaehlte Sprache als TON? Die Suche trifft auch Teiltexte („English with German
    subtitles" ist kein deutscher Ton, wie Ger-Sub auf den anderen Seiten). Geprueft wird WORTWEISE je Teilsatz,
    ein Teilsatz mit Untertitel-Wort zaehlt nicht als Ton; mehrsprachige Titel wie ['German', 'English'] bleiben drin.
    """
    sLanguage = cConfig().getSetting('prefLanguage')
    aErlaubt = LANG_TOKENS.get(sLanguage)
    if not aErlaubt:
        return True

    aWerte = oLang if isinstance(oLang, list) else [oLang]
    for sWert in aWerte:
        sWert = _RE_LANG_PAREN.sub(_stripSubParen, str(sWert or '').lower())
        for sTeil in _RE_LANG_CLAUSE.split(sWert):
            aWoerter = _RE_LANG_WORD.findall(sTeil)
            if any(_RE_SUB_WORD.match(w) for w in aWoerter):
                continue
            if any(w in aErlaubt for w in aWoerter):
                return True
    return False


def _firstLang(oLang):
    """Sprachwert vereinheitlichen: die Seite liefert meist einen Text, bei mehrsprachigen Titeln eine Liste."""
    if isinstance(oLang, list):
        return str(oLang[0]) if oLang else ''
    return str(oLang or '')


def _descText(oDesc):
    """Beschreibung als ein Text: die Seite liefert meist einen Text, bei manchen Titeln eine Liste von Absaetzen."""
    if isinstance(oDesc, (list, tuple)):
        return '\n'.join(str(x).strip() for x in oDesc if x)
    return str(oDesc or '')


def showEntries(entryUrl=False, sGui=False, sSearchText=False):
    """Suchtreffer auflisten. Bekommt den SUCHTEXT statt einer fertigen Adresse — die Abfrage entsteht an
    einer Stelle, damit Sprachfilter und Blaettern hier genauso greifen wie in den Sammlungen.
    """
    oGui = sGui if sGui else cGui()
    params = ParameterHandler()
    if not sSearchText:
        sSearchText = params.getValue('sSearchText')
    iPage = int(params.getValue('page') or 1)
    if not sSearchText:
        if not sGui:
            oGui.showInfo()
        return

    # TITELSUCHE statt Volltext: die Schnittstelle durchsucht sonst auch Beschreibungen, Kommentare und Rezensionen,
    # und oben stuende nur das Meistgeladene. Die ANFUEHRUNGSZEICHEN sind Pflicht: ohne sie zerreissen Sonderzeichen
    # die Abfrage (Backend-Fehler); ein Anfuehrungszeichen IM Begriff schloesse die Phrase und wird zum Leerzeichen.
    sQuery = 'title:("%s") AND mediatype:movies%s' % (sSearchText.replace('"', ' '), _langQuery())
    sUrl = _apiUrl(sQuery, ['description', 'identifier', 'language', 'title', 'year'],
                   iPage=iPage, aSort=SORT_ENTRIES)
    # Folgeseiten der Suche melden Fehler nicht als Fenster: dort gilt wie beim Blaettern „Kein Eintrag gefunden".
    oRequest = cRequestHandler(sUrl, ignoreErrors=(sGui is not False or iPage > 1))
    jSearch = oRequest.requestJson()
    if not jSearch or 'response' not in jSearch:
        if not sGui:
            oGui.showInfo()
        return
    aResults = jSearch['response']['docs']
    iTotal = int(jSearch['response'].get('numFound', 0))
    if not aResults:
        if not sGui:
            oGui.showInfo()
        return

    for i in aResults:
        sId = str(i.get('identifier', ''))
        sName = str(i.get('title', ''))
        if not sId or not sName:
            continue
        if not _langOk(i.get('language')):
            continue
        # Ordner auf showParts, gleicher Grund wie in showCollections
        oGuiElement = cGuiElement(sName, SITE_IDENTIFIER, 'showParts')
        oGuiElement.setLanguage(_firstLang(i.get('language')))
        if 'year' in i and len(str(i['year'])) == 4:
            oGuiElement.setYear(i['year'])
        if i.get('description'):
            oGuiElement.setDescription(_descText(i['description']))
        oGuiElement.setMediaType('movie')
        oParams = ParameterHandler()
        oParams.setParam('entryUrl', URL_MOVIE + sId)
        oParams.setParam('sName', sName)
        oGui.addFolder(oGuiElement, oParams, True, len(aResults))

    if not sGui:
        if _hasNextPage(iPage, iTotal):
            oParams = ParameterHandler()
            oParams.setParam('sSearchText', sSearchText)
            oParams.setParam('page', iPage + 1)
            oGui.addNextPage(SITE_IDENTIFIER, 'showEntries', oParams, _pageInfo(iPage, iTotal))
        oGui.setView('movies')
        oGui.setEndOfDirectory()


def _absolute(sUrl):
    """Adressen der Seite vervollstaendigen: die Playlist fuehrt sie meist domain-relativ (/…), vereinzelt
    vollstaendig; die protokoll-relative Form (//…) wird vorsorglich mit behandelt. Ohne Protokoll kann Kodi
    nichts damit anfangen.
    """
    if sUrl.startswith('//'):
        return 'https:' + sUrl
    if sUrl.startswith('/'):
        return URL_MAIN + sUrl
    return sUrl


def _parsePlaylist(sHtmlContent):
    """Playlist des Seiten-Players lesen: je Video Titel, beste Datei, Bild. Bewusst OHNE cParser (dessen
    Sonderzeichen-Ersetzung schriebe im rohen JSON herum); die Dateiadresse wird DEKODIERT gemerkt und erst vor der
    Wiedergabe kodiert. Mehrere Quellen eines Videos sind Aufloesungsstufen, genommen wird die hoechste.
    """
    aParts = []
    if not sHtmlContent:
        return aParts
    oMatch = _RE_PLAYLIST.search(sHtmlContent)
    if not oMatch:
        return aParts
    try:
        aEntries = json.loads(oMatch.group(1))
    except ValueError:
        return aParts
    for oEntry in aEntries:
        sFile = ''
        iBest = -1
        for oSource in (oEntry.get('sources') or []):
            sCandidate = str(oSource.get('file') or '')
            if not sCandidate:
                continue
            iHeight = cParser.getNumberFromString(str(oSource.get('height') or oSource.get('label') or '0'))
            if not sFile or iHeight > iBest:
                sFile, iBest = sCandidate, iHeight
        if not sFile:
            continue
        sTitle = cUtil.unescape(str(oEntry.get('title') or '')).strip()
        if not sTitle:
            sTitle = cParser.urlDecode(sFile).rsplit('/', 1)[-1]
        # Vorschaubilder ohne etwaige Query-Anhaengsel — ein Fragezeichen im
        # Bildpfad zerreisst spaeter die Parameterliste der plugin-Adresse
        sThumb = _absolute(str(oEntry.get('image') or '')).split('?')[0]
        aParts.append((sTitle, _absolute(cParser.urlDecode(sFile)), sThumb))
    return aParts


def showParts():
    """Videos eines Eintrags als Liste zeigen — wie Folgen in einer Staffel: ein Eintrag kann mehrere Filme enthalten
    (Reihen stecken komplett in einem). Der Ordner-Schritt gilt auch bei einem Video, wie viele es sind, weiss erst die
    Embed-Seite.
    """
    oGui = cGui()
    params = ParameterHandler()
    entryUrl = params.getValue('entryUrl')
    sName = params.getValue('sName')
    if not entryUrl:
        oGui.showInfo()
        return
    sHtmlContent = cRequestHandler(entryUrl.replace('/details/', '/embed/'), caching=False).request()
    aParts = _parsePlaylist(sHtmlContent)
    if not aParts:
        # Kein Playlist-Attribut (z. B. verlangt der Player eine Anmeldung): ein Eintrag auf die Detailseite,
        # die ResolveURL selbst aufloest (mit hinterlegten Zugangsdaten kann er sich dort anmelden).
        aParts = [(sName or cParser.urlparse(entryUrl), entryUrl, '')]
    iTotal = len(aParts)
    for sTitle, sLink, sThumb in aParts:
        oGuiElement = cGuiElement(sTitle, SITE_IDENTIFIER, 'showHosters')
        oGuiElement.setMediaType('movie')
        if sThumb:
            oGuiElement.setThumbnail(sThumb)
        oParams = ParameterHandler()
        oParams.setParam('entryUrl', sLink)
        oParams.setParam('sName', sTitle)
        oGui.addFolder(oGuiElement, oParams, False, iTotal)
    oGui.setView('movies')
    oGui.setEndOfDirectory()


def showHosters():
    # Hier steht schon eine konkrete Videodatei aus showParts — oder beim
    # Fallback ohne Playlist die Detailseite fuer ResolveURL. Beides ist
    # genau EIN Hoster, geladen wird an dieser Stelle nichts mehr.
    hosters = []
    params = ParameterHandler()
    sUrl = params.getValue('entryUrl')
    if sUrl:
        hosters.append({'link': sUrl, 'name': cParser.urlparse(sUrl)})
    if hosters:
        hosters.append('getHosterUrl')
    return hosters


def getHosterUrl(sUrl=False):
    if 'youtube' in sUrl:
        import xbmc
        if not xbmc.getCondVisibility('System.HasAddon(%s)' % 'plugin.video.youtube'):
            xbmc.executebuiltin('InstallAddon(%s)' % 'plugin.video.youtube')
    if '/download/' in sUrl:
        # Dateiadresse aus der Playlist: fertig, wird nur noch kodiert (roh, siehe _parsePlaylist). NICHT durch
        # ResolveURL: dessen archive-Muster schneidet den Dateinamen am ersten Schraegstrich ab und waehlt aus dem
        # ganzen Eintrag neu.
        return [{'streamUrl': cParser.urlEncode(sUrl, '/:%&=?'), 'resolved': True}]
    return [{'streamUrl': sUrl, 'resolved': False}]


def showSearch():
    win = xbmcgui.Window(10000)
    sSearchText = win.getProperty('xstream.internetarchive.lastSearchText')
    if not sSearchText:
        sSearchText = cGui().showKeyBoard(sHeading=cConfig().getLocalizedString(30287))
        if not sSearchText: return
        win.setProperty('xstream.internetarchive.lastSearchText', sSearchText)
    _search(False, sSearchText)
    cGui().setEndOfDirectory()


def _search(oGui, sSearchText):
    # Signatur bleibt wie sie ist — die globale Suche ruft genau so auf
    showEntries(False, oGui, sSearchText)