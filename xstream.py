# -*- coding: utf-8 -*-
# Python 3

import re
import sys
import xbmc
import types
import xbmcgui
import os
import time
import json
import concurrent.futures
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import cRequestHandler
from resources.lib.handler.pluginHandler import cPluginHandler, STATUS_LABELS, loadSite, siteFunction
from xbmc import executebuiltin
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.gui.gui import cGui
from resources.lib.config import cConfig
from resources.lib.logger import logger
from resources.lib.tools import cParser, infoDialog
from resources.lib.cache import cCache
from resources.lib.player import applyIsa, probeStream
from xbmcvfs import translatePath
from urllib.parse import parse_qsl

# Was sich eine Seite fuer eine Eingabe merkt (Fenster 10000, „xstream.<site>.<Name>"): den Suchbegriff, das Jahr, im
# TMDB-Browser die Schauspieler-Suche. Die Site-Files setzen und lesen die Werte selbst; verworfen werden sie in load()
# und bei einem Klick im Menue der Seite (parseUrl). Ein neuer Merker bekommt hier seinen Namen.
_INPUT_MARKS = ('lastSearchText', 'lastYear', 'personQuery')

def _getResolver():
    """ResolveURL erst laden, wenn es wirklich gebraucht wird: der Import laedt alle Resolver-Plugins (auf einer
    ARM-Box spuerbar) und lief sonst bei jedem Aufruf, auch bei Listen ohne Hoster. Gibt das Modul zurueck oder
    None, wenn ResolveURL fehlt/defekt ist (dann die gewohnte Fehlermeldung).
    """
    try:
        import resolveurl
        return resolveurl
    except ImportError:
        # Resolver Fehlermeldung (bei defekten oder nicht installierten Resolver)
        xbmcgui.Dialog().ok(cConfig().getLocalizedString(30119), cConfig().getLocalizedString(30120))
        return None



def viewInfo(params):
    from resources.lib.tmdb.info import WindowsBoxes
    parms = ParameterHandler()
    sCleanTitle = params.getValue('searchTitle')
    sMeta = parms.getValue('sMeta')
    sYear = parms.getValue('sYear')
    sTmdbId = parms.getValue('tmdb_id') or ''   # aus dem Kontextmenue, wenn der Eintrag die ID kennt
    WindowsBoxes(sCleanTitle, sCleanTitle, sMeta, sYear, sTmdbId)


def _clickInOwnMenu(sSiteName):
    """Kommt der Aufruf von einem Klick im Menue dieser Seite? Waehrend Kodi die angeklickte Liste holt, steht
    im Fenster noch die Liste, in der geklickt wurde, samt ihrer Adresse. Baut Kodi dagegen eine Liste von sich
    aus neu auf (Zurueck aus einem Titel, Neuladen der Liste), steht dort eine andere."""
    sShown = xbmc.getInfoLabel('Container.FolderPath')
    if not sShown.startswith(sys.argv[0]):      # eine Liste dieses Addons?
        return False
    shown = dict(parse_qsl(sShown.partition('?')[2]))
    return shown.get('site') == sSiteName and shown.get('function', 'load') == 'load'


def _forgetInputs(sSiteName):
    """Ein Klick im Menue einer Seite ist immer eine NEUE Eingabe: der gemerkte Wert (nur fuer den Wiederaufbau der
    Trefferliste) wird verworfen. load() allein reicht nicht: Kodi zeigt eine Liste, deren Aufbau laenger als eine
    Sekunde brauchte, beim Zurueck ohne das Addon zu rufen — sonst stuende der alte Begriff (auch Jahr, Schauspieler).
    """
    win = xbmcgui.Window(10000)
    for sMark in _INPUT_MARKS:
        win.clearProperty('xstream.%s.%s' % (sSiteName, sMark))


def parseUrl():
    if xbmc.getInfoLabel('Container.PluginName') == 'plugin.video.osmosis':
        sys.exit()

    params = ParameterHandler()
    logger.info(params.getAllParameters())

    # If no function is set, we set it to the default "load" function
    if params.exist('function'):
        sFunction = params.getValue('function')
        if sFunction == 'viewInfo':
            viewInfo(params)
            return
        elif sFunction == 'playTrailer':
            from resources.lib.trailer import playTrailer
            try:
                # Die Sprache legt playTrailer selbst fest (Deutsch, Englisch, Rest) — keine Einstellung
                playTrailer(
                    tmdb_id=params.getValue('tmdb_id') or '',
                    mediatype=params.getValue('mediatype') or 'movie',
                    title=params.getValue('title') or '',
                    year=params.getValue('year') or '',
                    poster=params.getValue('poster') or '',
                )
            except Exception:
                import traceback
                logger.error('Trailer error: %s' % traceback.format_exc())
                cGui.showError(cConfig().getLocalizedString(30027), cConfig().getLocalizedString(30900))  # wie TMDB Info (info.py)
            return
        elif sFunction == 'searchAlter':
            _searchAlterGuarded(params)
            return
        elif sFunction == 'manualResolverUpdate':
            xbmc.executebuiltin('ActivateWindow(busydialognocancel)')
            try:
                from resources.lib import updateManager
                updateManager.manualResolverUpdate()
            finally:
                xbmc.executebuiltin('Dialog.Close(busydialognocancel)')
            return
        elif sFunction == 'pluginInfo':
            cPluginHandler().pluginInfo()
            return
        elif sFunction == 'domainCheck':
            xbmc.executebuiltin('ActivateWindow(busydialognocancel)')
            try:
                manualDomainCheck()
            finally:
                xbmc.executebuiltin('Dialog.Close(busydialognocancel)')
            return
            
    elif params.exist('remoteplayurl'):
        resolver = _getResolver()
        if not resolver:
            return
        try:
            remotePlayUrl = params.getValue('remoteplayurl')
            sLink = resolver.resolve(remotePlayUrl)
            if sLink:
                # Vorab-Abruf wie bei jeder Hoster-Wiedergabe (player.probeStream): ohne
                # Antwort kein Start, nur die Einblendung.
                bAnswered, head = probeStream(sLink)
                if not bAnswered:
                    cGui.showError('xStream', cConfig().getLocalizedString(30921), 7)
                    return
                # Nicht per Textbefehl starten: eine Klammer oder ein Komma in der Adresse
                # zerrisse `PlayMedia(...)`; ueber die Player-Schnittstelle geht sie als Wert.
                # HLS ueber InputStream Adaptive, wenn es aktiv ist (player.py).
                oListItem = xbmcgui.ListItem(path=sLink)
                sLink, _isa = applyIsa(oListItem, sLink, head)
                xbmc.Player().play(sLink, oListItem)
            else:
                logger.error('Could not play remote url %s' % sLink)
        except resolver.resolver.ResolverError as e:
            logger.error('ResolverError: %s' % e)
        return
    else:
        sFunction = 'load'

    # Test if we should run a function on a special site
    if not params.exist('site'):
        # As a default if no site was specified, we run the default starting gui with all plugins
        showMainMenu(sFunction)
        return
    sSiteName = params.getValue('site')
    if params.exist('playMode'):
        from resources.lib.gui.hoster import cHosterGui
        url = False
        playMode = params.getValue('playMode')
        url = params.getValue('url')
        manual = params.exist('manual')

        hosterSelect = cConfig().getSetting('hosterSelect')
        if hosterSelect == 'Auto' and not manual:
            cHosterGui().streamAuto(playMode, sSiteName, sFunction)
        else:
            cHosterGui().stream(playMode, sSiteName, sFunction, url)
        return

    # If global search is called
    if sSiteName == 'globalSearch':
        searchterm = False
        if params.exist('searchterm'):
            searchterm = params.getValue('searchterm')
        searchGlobal(searchterm)
    # Vavoo TV (eigenstaendiger Live-TV Bereich, Logik in resources/lib/vavoo/)
    elif sSiteName == 'vavootv':
        from resources.lib.vavoo import vavoo as vavootv
        vavootv.dispatch(sFunction, params)
    # TMDB Browser (eigenstaendiger Discovery-Bereich, keine Site — Logik in resources/lib/tmdb/browser.py)
    elif sSiteName == 'tmdb_browser':
        from resources.lib.tmdb.api import keyMissing
        if keyMissing():
            cGui().setEndOfDirectory(False)
            return
        from resources.lib.tmdb import browser
        function = siteFunction(browser, sFunction)
        if function is None:
            return
        if sFunction != 'load' and _clickInOwnMenu(sSiteName):
            _forgetInputs(sSiteName)
        function()
    elif sSiteName == 'xStream':
        # Nur den Settings-Dialog oeffnen, KEIN endOfDirectory: Kodi bleibt in der aktuellen Liste
        # (wie domainCheck/manualResolverUpdate/pluginInfo); setEndOfDirectory + Action(ParentDir)
        # erzeugte ein leeres Verzeichnis, wenn ParentDir nicht griff (z.B. Android).
        cGui().openSettings()
    # ResolveURL Einstellungen (Einstellungen-Ordner)
    elif sSiteName == 'resolver':
        resolver = _getResolver()
        if resolver:
            resolver.display_settings()
    # Manuelles ResolveURL Update (Einstellungen-Ordner). Rueckfall fuer eine Adresse ohne function=: die Buttons
    # setzen beides, der Pfad bleibt als Absicherung fuer die Dispatcher-Konsistenz.
    elif sSiteName == 'manualResolverUpdate':
        xbmc.executebuiltin('ActivateWindow(busydialognocancel)')
        try:
            from resources.lib import updateManager
            updateManager.manualResolverUpdate()
        finally:
            xbmc.executebuiltin('Dialog.Close(busydialognocancel)')
    # Plugin Infos    
    elif sSiteName == 'pluginInfo':
        cPluginHandler().pluginInfo()
    # Manueller Domain Check. Rueckfall fuer eine Adresse ohne function=: die Buttons setzen beides, der Pfad
    # bleibt als Absicherung fuer die Dispatcher-Konsistenz.
    elif sSiteName == 'domainCheck':
        xbmc.executebuiltin('ActivateWindow(busydialognocancel)')
        try:
            manualDomainCheck()
        finally:
            xbmc.executebuiltin('Dialog.Close(busydialognocancel)')
    # Unterordner der Einstellungen   
    elif sSiteName == 'settings':
        oGui = cGui()
        for folder in settingsGuiElements():
            oGui.addFolder(folder)
        oGui.setEndOfDirectory()
    else:
        # Else load any other site as plugin and run the function. Site und Funktion stammen aus der Adresse:
        # geladen wird nur eine Datei aus sites/, gerufen nur eine oeffentliche Funktion (pluginHandler.loadSite
        # und siteFunction — dieselbe Pruefung wie im Wiedergabe-Weg und im TMDB-Browser).
        plugin = loadSite(sSiteName)
        function = siteFunction(plugin, sFunction)
        if function is None:
            return
        if sFunction != 'load' and _clickInOwnMenu(sSiteName):
            _forgetInputs(sSiteName)
        function()
        # NOTABSCHLUSS: hat die Funktion eine "kein Inhalt"-Meldung ausgegeben und nur mit return aufgehoert, fehlt
        # Kodi das Verzeichnis-Ende ("GetDirectory failed", der Nutzer flog aus dem Addon) — deckt alle Site-Files ab.
        # ABSICHTLICH an die Meldung gekoppelt: ein STILL abgebrochener Aufruf (Tastatur mit Zurueck) springt zurueck.
        if cGui._infoShown and not cGui._endSet:
            cGui().setEndOfDirectory()


def _statusMarker(sText):
    """Statustext fuers Hauptmenue: [Text] in der Schriftfarbe des Skins — bewusst OHNE Faerbung, jeder feste
    Farbwert hat einen Skin, dessen Hintergrund ihn schluckt. Die eckigen Klammern heben ihn ab wie [HD] in den
    Titellisten (Kodi laesst Klammerpaare ohne Markup stehen); fuer alle Zustaende gleich, keine Rangfolge.
    """
    return ' [%s]' % sText


def _siteStatusSuffix(sPluginId):
    """Status hinter dem Site-Namen im Hauptmenue, NUR bei Problemen: der Code steht schon in den Settings
    (checkDomain beim Start und bei jedem Domain-Check), hier wird nur gelesen. Erreichbar oder ohne Status: kein
    Suffix. Texte aus STATUS_LABELS (pluginHandler, auch Support-Info), sonst HTTP-Code: ab 400 ein Problem.
    """
    sStatus = cConfig().getSetting('plugin_' + sPluginId + '_status', '')
    if not sStatus:
        return ''                                   # nie geprueft -> keine Aussage
    sStatus = sStatus.strip()
    if sStatus in STATUS_LABELS:
        return _statusMarker(cConfig().getLocalizedString(STATUS_LABELS[sStatus]))
    try:
        iStatus = int(sStatus)
    except ValueError:
        return ''                                   # unbrauchbarer Wert -> keine Aussage
    if 200 <= iStatus < 400:
        return ''                                   # erreichbar -> Normalfall, nichts anzeigen
    if iStatus == 403:
        # 403 ohne erkanntes Schutzsystem: die Seite antwortet und sperrt uns aus,
        # nennt aber keinen Grund, den wir auswerten koennten.
        return _statusMarker(cConfig().getLocalizedString(30878))               # Blockiert
    return _statusMarker(cConfig().getLocalizedString(30870))                   # Offline


def showMainMenu(sFunction):
    ART = os.path.join(cConfig().getAddonInfo('path'), 'resources', 'art')
    addon_id = cConfig().getAddonInfo('id')
    start_time = time.time()
    # Warten, bis der Dienst Domain-Check und Cache-Aufraeumen erledigt hat; das Resolver-Update laeuft im
    # Hintergrund weiter und haelt das Menue nicht auf.
    while (startupStatus := cCache().get(addon_id + '_main', -1)) != 'finished' and time.time() - start_time <= 16:
        time.sleep(0.2)
    
    # Clear cached search texts so next search opens fresh keyboard
    xbmcgui.Window(10000).clearProperty('xstream.globalSearchText')
    xbmcgui.Window(10000).clearProperty('xstream.globalSearchResults')
    xbmcgui.Window(10000).clearProperty('xstream.alterSearchTitle')
    xbmcgui.Window(10000).clearProperty('xstream.alterSearchResults')
    xbmcgui.Window(10000).clearProperty('xstream.tmdb_browser.personQuery')

    oGui = cGui()

    # Vavoo TV ganz oben (ueber der globalen Suche), fest; der Eintrag ruft beim Aufbau des Menues nichts ab
    oGui.addFolder(vavooTvGuiElement())

    # Globale Suche fest an erster Stelle (nach Vavoo, kein Toggle mehr)
    oGui.addFolder(globalSearchGuiElement())

    # TMDB Browser direkt darunter, nur mit TMDB-Schluessel (eigener oder Standard) — wie BurningSeries ohne 2Captcha-
    # Schluessel (tools.keySwitch); einen eigenen Schalter hat der Browser nicht
    from resources.lib.tmdb.api import hasKey
    if hasKey():
        oGui.addFolder(tmdbBrowserGuiElement())

    oPluginHandler = cPluginHandler()
    aPlugins = oPluginHandler.getAvailablePlugins()
    if not aPlugins:
        # Ohne aktive Seite bleibt das Menue bei Vavoo TV, Suche, TMDB Browser und den Einstellungen — kein
        # Einstellungsfenster von selbst (es oeffnete nach dem Neuladen des Menues wieder und wieder).
        logger.info('No activated Plugins found')
    for aPlugin in sorted(aPlugins, key=lambda k: k['id']):
        oGuiElement = cGuiElement()
        oGuiElement.setTitle(aPlugin['name'] + _siteStatusSuffix(aPlugin['id']))
        oGuiElement.setSiteName(aPlugin['id'])
        oGuiElement.setFunction(sFunction)
        if 'icon' in aPlugin and aPlugin['icon']:
            oGuiElement.setThumbnail(aPlugin['icon'])
        oGui.addFolder(oGuiElement)

    # Einstellungen als Ordner mit Untereinstellungen (fester Bestandteil — kein Toggle mehr)
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30041))
    oGuiElement.setSiteName('settings')
    oGuiElement.setFunction('showSettingsFolder')
    oGuiElement.setThumbnail(os.path.join(ART, 'settings.png'))
    oGui.addFolder(oGuiElement)
    oGui.setEndOfDirectory(pCacheToDisc=False) # caching will break global search!
def settingsGuiElements():
    ART = os.path.join(cConfig().getAddonInfo('path'), 'resources', 'art')

    # Reihenfolge im Einstellungen-Ordner: Info, dann die beiden Aktionen
    # (Domain Check, ResolveURL Update), zuletzt die beiden Einstellungsdialoge.

    # GUI Plugin Informationen
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30267))
    oGuiElement.setSiteName('pluginInfo')
    oGuiElement.setFunction('pluginInfo')
    oGuiElement.setThumbnail(os.path.join(ART, 'plugin_info.png'))
    PluginInfo = oGuiElement

    # GUI Manueller Domain Check
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30818))
    oGuiElement.setSiteName('domainCheck')
    oGuiElement.setFunction('domainCheck')
    oGuiElement.setThumbnail(os.path.join(ART, 'domain_check.png'))
    DomainCheck = oGuiElement

    # GUI ResolveURL Update
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30121))
    oGuiElement.setSiteName('manualResolverUpdate')
    oGuiElement.setFunction('manualResolverUpdate')
    oGuiElement.setThumbnail(os.path.join(ART, 'resolveurl_update.png'))
    DevUpdateMan = oGuiElement

    # GUI xStream Einstellungen
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30042))
    oGuiElement.setSiteName('xStream')
    oGuiElement.setFunction('display_settings')
    oGuiElement.setThumbnail(os.path.join(ART, 'xstream_settings.png'))
    xStreamSettings = oGuiElement

    # GUI ResolveURL Einstellungen
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30043))
    oGuiElement.setSiteName('resolver')
    oGuiElement.setFunction('display_settings')
    oGuiElement.setThumbnail(os.path.join(ART, 'resolveurl_settings.png'))
    resolveurlSettings = oGuiElement

    return PluginInfo, DomainCheck, DevUpdateMan, xStreamSettings, resolveurlSettings


def manualDomainCheck():
    cPluginHandler().checkDomain()
    # Plugin-Daten aktualisieren mit neuen Domains
    cPluginHandler().getAvailablePlugins()


def globalSearchGuiElement():
    ART = os.path.join(cConfig().getAddonInfo('path'), 'resources', 'art')

    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30040))
    oGuiElement.setSiteName('globalSearch')
    oGuiElement.setFunction('globalSearch')
    oGuiElement.setThumbnail(os.path.join(ART, 'search.png'))
    return oGuiElement


def tmdbBrowserGuiElement():
    ART = os.path.join(cConfig().getAddonInfo('path'), 'resources', 'art')

    # Create a gui element for TMDB-based discovery (Bridge zu searchAlter / 'Weitere Quellen')
    oGuiElement = cGuiElement()
    oGuiElement.setTitle('TMDB Browser')
    oGuiElement.setSiteName('tmdb_browser')
    oGuiElement.setFunction('load')
    # Logo unter art/sites/ wie bei den Sites — Grund im Kopf von resources/lib/tmdb/browser.py
    oGuiElement.setThumbnail(os.path.join(ART, 'sites', 'tmdb_browser.png'))
    return oGuiElement


def vavooTvGuiElement():
    ART = os.path.join(cConfig().getAddonInfo('path'), 'resources', 'art')

    # Eigenstaendiger Live-TV Menuepunkt (Vavoo). Laedt direkt die deutsche Senderliste.
    # Eigene Logik in resources/lib/vavoo/, Dispatch ueber site=vavootv in parseUrl().
    oGuiElement = cGuiElement()
    oGuiElement.setTitle(cConfig().getLocalizedString(30842))
    oGuiElement.setSiteName('vavootv')
    oGuiElement.setFunction('load')
    oGuiElement.setThumbnail(os.path.join(ART, 'vavoo.png'))
    return oGuiElement


def _serializeSearchResults(results):
    """Serialize search results list to a JSON string for Window property caching."""
    serialized = []
    for result in results:
        serialized.append({
            'guiElement': result['guiElement'].to_dict(),
            'params': result['params'].to_dict() if hasattr(result['params'], 'to_dict') else {},
            'isFolder': result['isFolder'],
        })
    return json.dumps(serialized, ensure_ascii=False)


def _deserializeSearchResults(data):
    """Reconstruct search results list from a cached JSON string."""
    results = []
    for entry in json.loads(data):
        results.append({
            'guiElement': cGuiElement.from_dict(entry['guiElement']),
            'params': ParameterHandler.from_dict(entry['params']),
            'isFolder': entry['isFolder'],
        })
    return results


def _completedOrAborted(futures, dialog):
    """Fertige Aufgaben liefern und dabei regelmaessig auf Abbruch pruefen: `as_completed` liefert erst, wenn eine
    Seite geantwortet hat (eine Pruefung darin kaeme nicht dran) — `wait()` mit 0,3 s Fenster prueft unabhaengig
    davon. Der Generator endet dann sofort; der Aufrufer erkennt den Abbruch an `dialog.iscanceled()`.
    """
    aPending = set(futures)
    while aPending:
        if dialog.iscanceled():
            return
        aDone, aPending = concurrent.futures.wait(
            aPending, timeout=0.3, return_when=concurrent.futures.FIRST_COMPLETED)
        for oFuture in aDone:
            yield oFuture


def _canGoBack(params):
    """Darf Kodi nach dem Abbruch eine Ebene zurueckspringen? `setEndOfDirectory(False)` geht zurueck statt ein
    leeres Verzeichnis zu zeigen — aus dem KONTEXTMENUE ("Weitere Quellen") flog der Nutzer damit aus dem Addon.
    Unterschieden am `site`-Parameter: Verzeichniseintraege tragen ihn (__createItemUrl), das Kontextmenue nicht.
    """
    return bool(params.getValue('site'))


def _abortSearch(executor, futures, oGui, bCanGoBack=False):
    """Suche abbrechen, ohne auf die laufenden Threads zu warten: ein `return` aus dem `with`-Block ruft
    `shutdown(wait=True)` und wartete auf ALLE Suchthreads. Hier: ungestartete Aufgaben verwerfen, ohne Warten
    beenden (laufende Threads laufen zu Ende); den Dialog schliesst der Aufrufer, `bCanGoBack` siehe `_canGoBack`.
    """
    for oFuture in futures:
        oFuture.cancel()
    try:
        executor.shutdown(wait=False)
    except Exception:
        pass
    oGui.setEndOfDirectory(not bCanGoBack)


def searchGlobal(sSearchText=False):
    """Globale Suche — setzt das Sammel-Flag in jedem Fall zurueck: es unterdrueckt waehrend der Suche die "Keine
    Eintraege"-Meldung der Seiten, und nach einer Ausnahme bliebe es sonst gesetzt (Meldung fehlte auch danach).
    """
    try:
        return _searchGlobal(sSearchText)
    finally:
        cGui._globalSearch = False
        ParameterHandler._ignoreCall = False


def _searchGlobal(sSearchText=False):
    oGui = cGui()
    # Global Search aktiv — unterdrueckt die "Keine Eintraege"-Meldung je Seite
    cGui._globalSearch = True
    oGui.globalSearch = True
    win = xbmcgui.Window(10000)

    if not sSearchText:
        # Check if we have a cached search text (e.g. coming back from playback)
        sSearchText = win.getProperty('xstream.globalSearchText')

        if sSearchText:
            # We have a cached search term — try to load cached results
            cachedResults = win.getProperty('xstream.globalSearchResults')
            if cachedResults:
                try:
                    results = _deserializeSearchResults(cachedResults)
                    total = len(results)
                    # Aus dem Zwischenspeicher wird nichts gesammelt: Sammel-Schutz gleich aus und ohne Treffer melden
                    # wie nach einer frischen Suche (wie bei Weitere Quellen) — sonst stand eine leere Trefferliste,
                    # die Kodi neu laedt, ohne Hinweis da
                    cGui._globalSearch = False
                    if not total:
                        oGui.showInfo()
                    for result in sorted(results, key=lambda k: k['guiElement'].getSiteName()):
                        oGui.addFolder(result['guiElement'], result['params'], bIsFolder=result['isFolder'], iTotal=total)
                    oGui.setView()
                    oGui.setEndOfDirectory()
                    return True
                except Exception:
                    import traceback
                    logger.error('Search cache restore failed: %s' % traceback.format_exc())
                    # Cache broken — fall through to fresh search
                    win.clearProperty('xstream.globalSearchResults')

        if not sSearchText:
            sSearchText = oGui.showKeyBoard(sHeading=cConfig().getLocalizedString(30280))
        if not sSearchText:
            # Abbruch/leere Eingabe: KEIN endOfDirectory, sonst landet man
            # in einem leeren Verzeichnis - Kodi bleibt so in der aktuellen Liste.
            cGui._globalSearch = False
            return True

    # New search — clear old cached results
    win.clearProperty('xstream.globalSearchResults')
    win.setProperty('xstream.globalSearchText', sSearchText)

    oGui._collectMode = True

    aPlugins = cPluginHandler().getAvailablePlugins()
    dialog = xbmcgui.DialogProgress()
    dialog.create(cConfig().getLocalizedString(30122), cConfig().getLocalizedString(30123))

    numPlugins = len(aPlugins)
    searchablePlugins = [pluginEntry for pluginEntry in aPlugins if pluginEntry['globalsearch'] not in ['false', '']]

    def worker(pluginEntry):
        logger.info('Searching for %s at %s' % (sSearchText, pluginEntry['id']))
        _pluginSearch(pluginEntry, sSearchText, oGui)
        return pluginEntry['name']

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=10)
    try:
        # Solange gesammelt wird, bauen die Seiten ihre Treffer ohne die Parameter dieses Aufrufs (Begruendung am
        # Schalter in ParameterHandler)
        ParameterHandler._ignoreCall = True
        future_to_plugin = {executor.submit(worker, pluginEntry): pluginEntry for pluginEntry in searchablePlugins}

        for count, future in enumerate(_completedOrAborted(future_to_plugin, dialog)):
            pluginEntry = future_to_plugin[future]
            if dialog.iscanceled():
                _abortSearch(executor, future_to_plugin, oGui, True)
                return
            try: pluginName = future.result()
            except Exception as e:
                pluginName = pluginEntry['name']
                logger.error(f"Fehler bei Plugin {pluginName}: {str(e)}")
            progress = (count + 1) * 50 // len(searchablePlugins)
            dialog.update(progress, pluginName + cConfig().getLocalizedString(30125))
        if dialog.iscanceled():
            _abortSearch(executor, future_to_plugin, oGui, True)
            return
        executor.shutdown(wait=True)
    finally:
        ParameterHandler._ignoreCall = False
        # Der Dialog muss auch dann weg, wenn oben etwas schiefgeht — sonst
        # bleibt der Fortschrittsbalken stehen, bis Kodi ihn selbst aufraeumt.
        dialog.close()

    # Cache the results for re-use when navigating back
    try:
        win.setProperty('xstream.globalSearchResults', _serializeSearchResults(oGui.searchResults))
    except Exception:
        import traceback
        logger.error('Search cache save failed: %s' % traceback.format_exc())

    oGui._collectMode = False
    total = len(oGui.searchResults)
    if not total:
        # Waehrend des Sammelns sind die Meldungen der einzelnen Seiten unterdrueckt (cGui.showInfo): liefert
        # keine Seite etwas, wird der Schutz vor der Meldung zurueckgenommen — sonst ein leeres Verzeichnis.
        cGui._globalSearch = False
        oGui.showInfo()
    dialog = xbmcgui.DialogProgress()
    dialog.create(cConfig().getLocalizedString(30126), cConfig().getLocalizedString(30127))

    try:
        for count, result in enumerate(sorted(oGui.searchResults, key=lambda k: k['guiElement'].getSiteName()), 1):
            if dialog.iscanceled():
                oGui.setEndOfDirectory(False)   # aus dem Menue aufgerufen — Kodi springt zurueck
                return
            oGui.addFolder(result['guiElement'], result['params'], bIsFolder=result['isFolder'], iTotal=total)
            dialog.update(count * 100 // total, str(count) + cConfig().getLocalizedString(30128) + str(total) + ': ' + result['guiElement'].getTitle())
    finally:
        # Auch hier gilt: das return oben darf den Dialog nicht stehen lassen.
        dialog.close()
    oGui.setView()
    oGui.setEndOfDirectory()
    return True

def _normalizeSearchTitle(sTitle):
    """Titel fuer den Vergleich in searchAlter angleichen — delegiert an cParser.normalizeTitle (tools.py), dieselbe
    Angleichung wie bei den Titelfiltern der Site-Suchen ("iZombie" = "IZombie", "Dr. House" = "Dr House"). Nur
    fuer den Vergleich, angezeigt wird der Originaltitel.
    """
    return cParser.normalizeTitle(sTitle)


def _searchAlterGuarded(params):
    """searchAlter mit Sicherheitsnetz fuer den Sammel-Schutz: cGui._globalSearch ist ein KLASSENattribut, nach
    einer Ausnahme bliebe es gesetzt und die Leer-Meldung fehlte danach auch sonst. Wie bei der globalen Suche.
    """
    try:
        return searchAlter(params)
    finally:
        cGui._globalSearch = False
        ParameterHandler._ignoreCall = False


def searchAlter(params):
    """Weitere Quellen: denselben Titel auf allen aktivierten Seiten suchen. Der Sammel-Schutz (cGui._globalSearch)
    wird wie bei der globalen Suche gesetzt (keine Nulltreffer-Meldung einzelner Seiten ueber einer Trefferliste);
    zurueckgesetzt im finally von _searchAlterGuarded.
    """
    searchTitle = params.getValue('searchTitle')
    cGui._globalSearch = True

    # Klammer-Jahr vom Titel abschneiden (Jahr wird nicht mehr gefiltert)
    if ' (19' in searchTitle or ' (20' in searchTitle:
        isMatch, aYear = cParser.parse(searchTitle, r'(.*?) \((\d{4})\)')
        if isMatch:
            searchTitle = aYear[0][0]

    # Zusaetze aus dem Listen-Label abschneiden, sonst suchen die Seiten damit: Staffelkennung in beiden Formen
    # ("Name - Staffel 3", "Name - 2 Staffel") und die Folgenkennung "(S05E01) [DE]" der Neuste-Episoden-Liste.
    # Mindestens ein Zeichen bleibt ("Staffel 1" wird nicht leer); \b verhindert, dass "Staffeln" trifft.
    searchTitle = re.sub(r'^(.+?)\s*-?\s*(?:\d+\s*Staffel\b|Staffel\s*\d+|\(S\d+E\d+\)).*$', r'\1', searchTitle).strip()
    # Englische Staffelformen samt S01E02, danach die Zusaetze der Seite — in DIESER Reihenfolge, sonst bliebe bei
    # „… Gaiden (TV) 2nd Season Ger Sub" das „(TV)" stehen, das erst der Staffelschnitt ans Ende bringt. Beides
    # steht EINMAL in cParser, die TMDB-Namenssuche nutzt dieselben Helfer.
    searchTitle = cParser.stripSeasonForms(searchTitle)
    searchTitle = cParser.stripTitleNotes(searchTitle)
    oGui = cGui()
    oGui.globalSearch = True
    win = xbmcgui.Window(10000)

    # Cache prüfen: gleicher Titel wie letztes Mal?
    cachedTitle = win.getProperty('xstream.alterSearchTitle')
    if cachedTitle == searchTitle:
        cachedResults = win.getProperty('xstream.alterSearchResults')
        if cachedResults:
            try:
                results = _deserializeSearchResults(cachedResults)
                total = len(results)
                # Aus dem Zwischenspeicher wird nichts gesammelt: Sammel-Schutz gleich aus und ohne Treffer melden
                # wie nach einer frischen Suche — sonst stand beim Wiederaufruf eine leere Liste ohne Hinweis da
                cGui._globalSearch = False
                if not total:
                    oGui.showInfo()
                for result in sorted(results, key=lambda k: k['guiElement'].getSiteName()):
                    oGui.addFolder(result['guiElement'], result['params'], bIsFolder=result['isFolder'], iTotal=total)
                oGui.setView()
                oGui.setEndOfDirectory()
                return True
            except Exception:
                import traceback
                logger.error('Alter search cache restore failed: %s' % traceback.format_exc())
                win.clearProperty('xstream.alterSearchResults')

    # Neuer Titel oder kein Cache — neue Suche starten
    win.clearProperty('xstream.alterSearchResults')
    win.setProperty('xstream.alterSearchTitle', searchTitle)

    oGui._collectMode = True
    aPlugins = cPluginHandler().getAvailablePlugins()

    dialog = xbmcgui.DialogProgress()
    dialog.create(cConfig().getLocalizedString(30122), cConfig().getLocalizedString(30123))

    searchablePlugins = [
        pluginEntry for pluginEntry in aPlugins
        if pluginEntry['globalsearch'] not in ['false', '']
    ]

    def worker(pluginEntry):
        logger.info('Searching for %s at %s' % (searchTitle, pluginEntry['id']))
        _pluginSearch(pluginEntry, searchTitle, oGui)
        return pluginEntry['name']

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=10)
    try:
        # Solange gesammelt wird, bauen die Seiten ihre Treffer ohne die Parameter dieses Aufrufs (Begruendung am
        # Schalter in ParameterHandler)
        ParameterHandler._ignoreCall = True
        future_to_plugin = {executor.submit(worker, plugin): plugin for plugin in searchablePlugins}

        for count, future in enumerate(_completedOrAborted(future_to_plugin, dialog)):
            plugin = future_to_plugin[future]
            if dialog.iscanceled():
                _abortSearch(executor, future_to_plugin, oGui, _canGoBack(params))
                return
            try:
                name = future.result()
            except Exception as e:
                name = plugin['name']
                logger.error(f"Fehler bei Plugin {name}: {str(e)}")
            dialog.update((count + 1) * 50 // len(searchablePlugins) + 50, name + cConfig().getLocalizedString(30125))
        if dialog.iscanceled():
            _abortSearch(executor, future_to_plugin, oGui, _canGoBack(params))
            return
        executor.shutdown(wait=True)
    finally:
        ParameterHandler._ignoreCall = False
        dialog.close()

    # Ergebnisse filtern — angeglichen auf beiden Seiten, siehe _normalizeSearchTitle.
    # Der Filter bleibt als Sicherung gegen unscharfe Serverantworten (bei „Léon"
    # liefern die Seiten 110 Rohtreffer bis hin zu Napoleon, 17 tragen den Titel).
    sNormSearch = _normalizeSearchTitle(searchTitle)
    filteredResults = []
    for result in oGui.searchResults:
        guiElement = result['guiElement']
        # eine Zeile je Rohtreffer: so steht im Log, was jede Seite geliefert hat, auch das, was der Filter darunter
        # streicht (bei einem breiten Titel ueber hundert Zeilen)
        logger.info('Site: %s Titel: %s' % (guiElement.getSiteName(), guiElement.getTitle()))
        if sNormSearch not in _normalizeSearchTitle(guiElement.getTitle()):
            continue
        filteredResults.append(result)

    try:
        win.setProperty('xstream.alterSearchResults', _serializeSearchResults(filteredResults))
    except Exception:
        import traceback
        logger.error('Alter search cache save failed: %s' % traceback.format_exc())

    oGui._collectMode = False
    # Sammeln ist durch: ab hier darf wieder gemeldet werden. Bleibt am Ende
    # nichts uebrig, kommt die Meldung von uns — waehrend des Sammelns haette
    # sie ueber einer Liste mit Treffern gestanden.
    cGui._globalSearch = False
    total = len(filteredResults)
    if not total:
        oGui.showInfo()
    for result in sorted(filteredResults, key=lambda k: k['guiElement'].getSiteName()):
        oGui.addFolder(result['guiElement'], result['params'], bIsFolder=result['isFolder'], iTotal=total)

    oGui.setView()
    oGui.setEndOfDirectory()
    # Ein `Container.Update` OHNE Adresse stand hier: Kodi wies ihn bei jeder
    # Suche als ungueltig ab („container.update called with invalid number of
    # parameters") und tat nichts — die Liste steht mit setEndOfDirectory.
    return True

def _pluginSearch(pluginEntry, sSearchText, oGui):
    try:
        plugin = __import__(pluginEntry['id'], globals(), locals())
        function = getattr(plugin, '_search')
        # Hier kommt der Begriff auch als Titel aus einer Liste an — typografische Apostrophe werden zum geraden
        # (Begruendung in cParser.plainApostrophe)
        function(oGui, cParser.plainApostrophe(sSearchText))
    except Exception:
        logger.error(pluginEntry['name'] + ': search failed')
        import traceback
        logger.error(traceback.format_exc())
