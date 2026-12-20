# -*- coding: utf-8 -*-
# Python 3

import json
import os
import re
import sys
import time
import types
import xbmc

from resources.lib.config import cConfig
from resources.lib.logger import logger
from resources.lib.handler.requestHandler import cRequestHandler
from urllib.parse import urlparse
from xbmcgui import Dialog
from xbmcvfs import translatePath
from resources.lib.tools import platform, infoDialog, getDNS, getRepofromAddonsDB


# Eigencodes im Statusfeld `plugin_<site>_status`: es haelt sonst den HTTP-Code der Startseite, Lagen OHNE
# aussagekraeftigen Code bekommen einen negativen Wert (kein HTTP-Code, kollisionsfrei). Anzeige: STATUS_LABELS.
STATUS_TIMEOUT = '-1'      # Server nimmt an und antwortet nicht (langsam, nicht tot)
STATUS_DDOS = '-2'         # DDoS-Guard-Sperre erkannt
STATUS_NO_CONNECT = '-3'   # gar keine Antwort: Verbindungsabbruch, DNS, TLS
STATUS_CLOUDFLARE = '-4'   # Cloudflare-Challenge erkannt
STATUS_OFFLINE_DNS = '-5'  # Domain existiert nicht mehr (DNS: Name unbekannt)
STATUS_CERT = '-6'         # Zertifikat der Gegenseite abgelehnt (falscher Name, unbekannter Aussteller)
STATUS_WRONG_DOMAIN = '-7' # die Adresse leitet auf eine Sperr- oder Parkseite um (_isWrongDomain)
STATUS_UNKNOWN = '0'       # unerwarteter Fehler, Lage unbekannt

# Lagen OHNE Antwort der Seite (tot oder nur gerade nicht durchgekommen, etwa Netz beim Start noch nicht da): nur
# diese Seiten fragt der Service nach dem Start noch einmal (checkDomain(retry=True)). Alles andere ist eine Antwort
# und bleibt bis zum naechsten Start oder Check stehen.
RETRY_STATUSES = (STATUS_TIMEOUT, STATUS_NO_CONNECT, STATUS_UNKNOWN)

# Anzeige-Tabelle fuer die Eigencodes: Wert -> String-ID. Hauptmenue (xstream._siteStatusSuffix) und Support-Info
# (__getPluginDataIndex) lesen sie, ein neuer Wert wird nur hier gepflegt; echte HTTP-Codes werden nach Bereich
# bewertet. Farben bewusst keine (xstream._statusMarker).
STATUS_LABELS = {
    STATUS_TIMEOUT:     30872,   # Timeout
    STATUS_DDOS:        30876,   # DDoS-Guard
    STATUS_NO_CONNECT:  30877,   # Verbindungsfehler
    STATUS_CLOUDFLARE:  30869,   # CloudFlare
    STATUS_OFFLINE_DNS: 30870,   # Offline — die Domain gibt es nicht mehr
    STATUS_CERT:        30923,   # SSL Zertifikatsfehler
    STATUS_WRONG_DOMAIN: 30870,  # Offline — die Adresse fuehrt auf eine Sperr- oder Parkseite
    STATUS_UNKNOWN:     30879,   # Unbekannter Fehler
}

ADDON_PATH = translatePath(os.path.join('special://home/addons/', '%s'))


# Wrong-Domain-Erkennung: Domains, auf die Sites NICHT umleiten sollen — sieht der Domain-Check eine Umleitung
# dahin, wird sie verworfen. WRONG_DOMAINS_EXACT nur exakt (kein Fehltreffer bei "mysite-maps.cc"), dazu
# WRONG_DOMAIN_PATTERNS als Teilstring fuer DNS-Block-Familien, deren Subdomains alle gesperrt sein sollen.

WRONG_DOMAINS_EXACT = (
    'site-maps.cc',                    # Generischer Stub-Page Redirect
)

WRONG_DOMAIN_PATTERNS = (
    'cuii.info',                       # CUII DNS-Sperre Deutschland
    'drei.at',                         # Drei.at DNS-Sperre Oesterreich
    'magenta',                         # Magenta DNS-Sperre
    'telekom',                         # Telekom DNS-Sperre
    'vodafone',                        # Vodafone DNS-Sperre
    'alliance4creativity',             # ACE Anti-Piracy Takedown
    'streamingunity',                  # Streamingunity-Familie
)


def _isWrongDomain(domain):
    """Pruefen ob eine Domain als wrongDomain gilt: True bei exaktem Match in WRONG_DOMAINS_EXACT oder Teilstring in
    WRONG_DOMAIN_PATTERNS.
    """
    if not domain:
        return False
    if domain in WRONG_DOMAINS_EXACT:
        return True
    for pat in WRONG_DOMAIN_PATTERNS:
        if pat in domain:
            return True
    return False


def _searchAllowed(sSite, sStatus=None):
    """Urteil des letzten Domain-Checks fuer globale Suche und „Weitere Quellen": nur eine Seite, die geantwortet hat
    (200 oder Umleitung), nimmt teil — eine tote kostete jede Suche einen requestTimeout. Ein Status ohne Zahl (nie
    geprueft, geleert) ist keine Aussage. Den Schalter des Nutzers schreibt der Check nicht.
    """
    if sStatus is None:
        sStatus = cConfig().getSetting('plugin_' + sSite + '_status').strip()
    if sStatus.isdecimal():
        iStatus = int(sStatus)
        return iStatus == 200 or 300 <= iStatus < 400
    return not sStatus.lstrip('-').isdecimal()      # Eigencodes sind negativ: ein Fehler


# Zustandswert ohne Definition in der settings.xml: 'true', sobald die Suchschalter eines Bestandsnutzers einmal
# uebernommen sind (cPluginHandler.checkDomain).
_SEARCH_TAKEOVER = 'globalSearchTakeover'


# Site und Funktion eines Aufrufs stehen in der Plugin-Adresse — und die kann von ausserhalb kommen (.strm-
# oder Playlist-Datei, Favorit, Fernsteuerung, anderes Addon): geladen wird nur eine Datei aus sites/, gerufen
# nur eine oeffentliche Funktion, die in dieser Datei selbst steht.
_SITE_NAME = re.compile(r'[A-Za-z0-9_-]+\Z')


def siteFolder():
    return os.path.join(translatePath(cConfig().getAddonInfo('path')), 'sites')


def loadSite(sSiteName):
    """Das Site-File zum Namen aus der Adresse laden. Ein Name ohne Datei in sites/ endet wie ein alter Favorit auf
    eine entfernte Seite (ModuleNotFoundError, ohne ein anderes Modul zu laden); nach dem Laden wird der Ort geprueft
    (ein gleichnamiges Modul weiter vorn im Suchpfad kaeme sonst statt der Site).
    """
    sName = str(sSiteName or '')
    sFile = os.path.join(siteFolder(), sName + '.py')
    if not _SITE_NAME.match(sName) or not os.path.isfile(sFile):
        raise ModuleNotFoundError("No module named '%s'" % sName, name=sName)
    plugin = __import__(sName, globals(), locals())
    sLoaded = getattr(plugin, '__file__', None) or ''
    if os.path.normcase(os.path.abspath(sLoaded)) != os.path.normcase(os.path.abspath(sFile)):
        # derselbe Ort ueber einen anderen Pfad (Verknuepfung im Speicherpfad, Android) ist die Site
        try:
            bSame = os.path.samefile(sLoaded, sFile)
        except (OSError, ValueError):
            bSame = False
        if not bSame:
            raise ModuleNotFoundError("No module named '%s'" % sName, name=sName)
    return plugin


def siteFunction(plugin, sFunction):
    """Die Funktion zum Namen aus der Adresse, oder None mit einer Zeile im Log: oeffentlich, eine Funktion
    (`types.FunctionType` — eine Klasse waere auch aufrufbar) und im Modul SELBST definiert, nicht importiert —
    statt einer Namensliste, die bei jedem neuen Site-File nachgepflegt werden muesste.
    """
    sFunction = str(sFunction or '')
    function = getattr(plugin, sFunction, None)
    if (function is None or sFunction.startswith('_')
            or not isinstance(function, types.FunctionType)
            or getattr(function, '__module__', None) != plugin.__name__):
        logger.error('Unerlaubte Funktion "%s" fuer Site "%s"' % (sFunction, plugin.__name__))
        return None
    return function


class cPluginHandler:
    def __init__(self):
        self.rootFolder = translatePath(cConfig().getAddonInfo('path'))
        self.profilePath = translatePath(cConfig().getAddonInfo('profile'))
        self.pluginDBFile = os.path.join(self.profilePath, 'pluginDB')

        self.defaultFolder = os.path.join(self.rootFolder, 'sites')


    def getAvailablePlugins(self):
        pluginDB = self.__getPluginDB()
        update = False
        fileNames = self.__getFileNamesFromFolder(self.defaultFolder)
        for fileName in fileNames:
            plugin = {'name': '', 'identifier': '', 'icon': '', 'domain': '', 'globalsearch': '', 'modified': 0}
            if fileName in pluginDB:
                plugin.update(pluginDB[fileName])
            try:
                modTime = os.path.getmtime(os.path.join(self.defaultFolder, fileName + '.py'))
            except OSError:
                modTime = 0
            try:
                globalSearchStatus = cConfig().getSetting('global_search_' + fileName)
            except Exception:
                globalSearchStatus = ''
            # Site-Datei nur NEU einlesen, wenn sie neu ist, sich geaendert hat oder das Global-Search-Setting
            # vom gespeicherten Wert abweicht — verglichen wird der Wert (das Setting ist als 'true'/'false'
            # immer gesetzt, ein Test auf "gesetzt" importierte bei jedem Menue-Aufruf alles neu).
            if (fileName not in pluginDB or modTime > plugin['modified']
                    or (globalSearchStatus and globalSearchStatus != plugin.get('globalsearch'))):
                logger.info('load plugin Informations for ' + str(fileName))
                pluginData = self.__getPluginData(fileName, self.defaultFolder)
                if pluginData:
                    pluginData['globalsearch'] = globalSearchStatus
                    pluginData['modified'] = modTime # Wenn Datei (Zeitstempel) verändert, werden die Daten aktualisiert
                    pluginDB[fileName] = pluginData
                    update = True
        # check pluginDB for obsolete entries
        deletions = []
        for pluginID in pluginDB:
            if pluginID not in fileNames:
                deletions.append(pluginID)
        for id in deletions:
            del pluginDB[id]
        if update or deletions:
            self.__updatePluginDB(pluginDB)
            logger.info('PluginDB informations updated.')
        return self.getAvailablePluginsFromDB()


    def getAvailablePluginsFromDB(self):
        plugins = []
        iconFolder = os.path.join(self.rootFolder, 'resources', 'art', 'sites')
        pluginDB = self.__getPluginDB()
        # PluginID = Siteplugin Name
        for pluginID in pluginDB:
            plugin = pluginDB[pluginID]
            pluginSettingsName = 'plugin_%s' % pluginID
            plugin['id'] = pluginID
            if 'icon' in plugin:
                plugin['icon'] = os.path.join(iconFolder, plugin['icon'])
            else:
                plugin['icon'] = ''
            if cConfig().getSetting(pluginSettingsName) == 'true':
                # 'globalsearch' der Rueckgabe: der Schalter des Nutzers (so steht er in der pluginDB) UND das Urteil
                # des letzten Domain-Checks.
                if not _searchAllowed(pluginID):
                    plugin['globalsearch'] = 'false'
                plugins.append(plugin)
        return plugins


    def __updatePluginDB(self, data):
        if not os.path.exists(self.profilePath):
            # exist_ok wie im requestHandler: auf einem frischen Profil legen Dienst und erster
            # Plugin-Aufruf den Ordner womoeglich gleichzeitig an
            os.makedirs(self.profilePath, exist_ok=True)
        file = open(self.pluginDBFile, 'w')
        json.dump(data, file)
        file.close()


    def __getPluginDB(self):
        if not os.path.exists(self.pluginDBFile):
            return dict()
        file = open(self.pluginDBFile, 'r')
        try:
            data = json.load(file)
        except ValueError:
            logger.error('pluginDB seems corrupt, creating new one')
            data = dict()
        file.close()
        return data

    def __getFileNamesFromFolder(self, sFolder):
        aNameList = []
        items = os.listdir(sFolder)
        for sItemName in items:
            if sItemName.endswith('.py'):
                sItemName = os.path.basename(sItemName[:-3])
                aNameList.append(sItemName)
        return aNameList


    def __getPluginData(self, fileName, defaultFolder):
        pluginData = {}
        if not defaultFolder in sys.path: sys.path.append(defaultFolder)
        try:
            plugin = __import__(fileName, globals(), locals())
            pluginData['name'] = plugin.SITE_NAME
        except Exception as e:
            logger.error("Can't import plugin: %s" % fileName)
            return False
        try:
            pluginData['identifier'] = plugin.SITE_IDENTIFIER
        except Exception:
            pass
        try:
            pluginData['icon'] = plugin.SITE_ICON
        except Exception:
            pass
        try:
            pluginData['domain'] = plugin.DOMAIN
        except Exception:
            pass
        try:
            pluginData['globalsearch'] = plugin.SITE_GLOBAL_SEARCH
        except Exception:
            pluginData['globalsearch'] = True
            pass
        return pluginData


    def __getPluginDataIndex(self, fileName, defaultFolder):
        pluginData = {}
        if not defaultFolder in sys.path: sys.path.append(defaultFolder)
        try:
            plugin = __import__(fileName, globals(), locals())
            pluginData['name'] = plugin.SITE_NAME
        except Exception as e:
            logger.error("Can't import plugin: %s" % fileName)
            # Kaputte Site nicht verschlucken, sondern in der Support-Info sichtbar machen
            pluginData['name'] = fileName
            pluginData['broken'] = True
            return pluginData
        try:
            pluginData['active'] = plugin.ACTIVE
        except Exception:
            pass
        try:
            pluginData['domain'] = plugin.DOMAIN
        except Exception:
            pass
        try:
            # AUS DEN SETTINGS, nicht aus plugin.STATUS: das Site-File liest seinen
            # Wert beim Import einmal ein: laeuft der Domain-Check danach, zeigte die
            # Support-Info in derselben Kodi-Sitzung weiter den alten Stand.
            sIdent = str(getattr(plugin, 'SITE_IDENTIFIER', '') or fileName)
            sStatus = (cConfig().getSetting('plugin_' + sIdent + '_status', '') or '').strip()
            if not sStatus:
                sStatus = str(getattr(plugin, 'STATUS', '') or '').strip()
            pluginData['status'] = sStatus
            if sStatus in STATUS_LABELS:
                # Eigencodes — dieselbe Tabelle wie im Hauptmenue.
                pluginData['status'] = sStatus + ' - ' + cConfig().getLocalizedString(STATUS_LABELS[sStatus])
            elif sStatus.lstrip('-').isdigit():
                # Vergleich als ZAHL: als Strings ('403' <= s <= '503') fiele jeder Code ueber
                # 503 durch (z.B. Cloudflares 520) und zeigte im Support-Text nur die Zahl.
                iStatus = int(sStatus)
                # Kurz und mit denselben Woertern wie im Hauptmenue (xstream.py:
                # _siteStatusSuffix): 200 Online, 3xx Umleitung, 403 Blockiert, sonst Offline.
                if iStatus == 200:
                    pluginData['status'] = sStatus + ' - ' + cConfig().getLocalizedString(30868)
                elif 300 <= iStatus < 400:
                    pluginData['status'] = sStatus + ' - ' + cConfig().getLocalizedString(30428)
                elif iStatus == 403:
                    pluginData['status'] = sStatus + ' - ' + cConfig().getLocalizedString(30878)
                elif iStatus >= 400:
                    pluginData['status'] = sStatus + ' - ' + cConfig().getLocalizedString(30870)
            else:
                # Weder Zahl noch Eigencode: die Vorgabe des Feldes, solange kein Domain-Check es beschrieben hat
                # (Internet Archive wird nie geprueft) — keine Aussage, also keine Anzeige, wie im Hauptmenue.
                pluginData['status'] = ''
        except Exception:
            pass
        try:
            pluginData['globalsearch'] = plugin.SITE_GLOBAL_SEARCH
        except Exception:
            pluginData['globalsearch'] = True
            pass
        # Angezeigt wird die Teilnahme an der globalen Suche: Seite aktiv, Schalter des Nutzers an und der letzte
        # Domain-Check ohne Einwand (wie getAvailablePluginsFromDB).
        if (str(pluginData.get('active', True)).lower() != 'true'
                or not _searchAllowed(str(getattr(plugin, 'SITE_IDENTIFIER', '') or fileName))):
            pluginData['globalsearch'] = False
        return pluginData


    def __getPluginDataDomain(self, fileName, defaultFolder):
        pluginDataDomain = {}
        if not defaultFolder in sys.path: sys.path.append(defaultFolder)
        try:
            plugin = __import__(fileName, globals(), locals())
            pluginDataDomain['identifier'] = plugin.SITE_IDENTIFIER
        except Exception as e:
            logger.error("Can't import plugin: %s" % fileName)
            return False
        try:
            pluginDataDomain['domain'] = plugin.DOMAIN
        except Exception:
            pass
        # Ein Site-File mit einer festen Adresse nimmt sich mit DOMAIN_CHECK = False aus dem Domain-Check.
        pluginDataDomain['check'] = getattr(plugin, 'DOMAIN_CHECK', True)
        return pluginDataDomain

    def pluginInfo(self):
        list_of_plugins = []
        fileNames = self.__getFileNamesFromFolder(self.defaultFolder)
        for fileName in fileNames:
            pluginData = self.__getPluginDataIndex(fileName, self.defaultFolder)
            list_of_plugins.append(pluginData)
        # Eine kompakte Zeile pro Indexseite: Name:  aktiviert | Domain | Status | Suche: aktiviert
        AKTIV = cConfig().getLocalizedString(30418)    # aktiviert
        INAKTIV = cConfig().getLocalizedString(30419)  # deaktiviert
        def _onoff(v):
            return AKTIV if str(v).lower() == 'true' else INAKTIV
        # alphabetisch nach Name sortieren (os.listdir liefert ungeordnet)
        valid_plugins = sorted((d for d in list_of_plugins if d), key=lambda d: d.get('name', '').lower())
        lines = []
        for d in valid_plugins:
            if d.get('broken'):
                lines.append(d.get('name', '?') + ':  ' + cConfig().getLocalizedString(30437))
                continue
            parts = [_onoff(d.get('active', True))]
            if d.get('domain'):
                parts.append(str(d['domain']))
            if d.get('status'):
                parts.append(str(d['status']))
            parts.append(cConfig().getLocalizedString(30426) + ' ' + _onoff(d.get('globalsearch', True)))
            lines.append(d.get('name', '?') + ':  ' + ' | '.join(parts))
        list_of_PluginData = '\n'.join(lines)
        if cConfig().getSetting('bypassDNSlock') == 'true':  # DNS Bypass
            BYPASS = cConfig().getLocalizedString(30418)  # aktiviert
        else:
            BYPASS = cConfig().getLocalizedString(30419)  # deaktiviert
        # xStream-Repo (falls als eigenes Repo installiert) fuer den xStream-Teil
        repoXstream = ''
        try:
            if os.path.exists(ADDON_PATH % 'repository.xstream'):
                repoXstream = cConfig('repository.xstream').getAddonInfo('name') + ':  ' + cConfig('repository.xstream').getAddonInfo('id') + ' - ' + cConfig('repository.xstream').getAddonInfo('version') + '\n'
        except:
            pass

        Dialog().textviewer(cConfig().getLocalizedString(30265),
            cConfig().getLocalizedString(30413) + '\n'  # [B]Gerät[/B]
            + 'Kodi Version:  ' + xbmc.getInfoLabel('System.BuildVersion')[:4] + ' (Code Version: ' + xbmc.getInfoLabel('System.BuildVersionCode') + ')' + '\n'
            + cConfig().getLocalizedString(30266) + '   {0}'.format(platform()) + '\n'  # Plattform:
            + '\n'
            + cConfig().getLocalizedString(30414) + '\n'  # [B]Plugin[/B]
            # --- xStream ---
            + cConfig().getAddonInfo('name') + ' Version:  ' + cConfig().getAddonInfo('version') + '\n'
            + cConfig().getLocalizedString(30435) + ' ' + getRepofromAddonsDB(cConfig().getAddonInfo('id')) + '\n'  # Repository: <Herkunfts-Repo aus Kodis Addon-DB>
            + repoXstream
            # --- ResolveURL ---
            + cConfig('script.module.resolveurl').getAddonInfo('name') + ' Version:  ' + cConfig('script.module.resolveurl').getAddonInfo('version') + '\n'
            + '\n'
            + cConfig().getLocalizedString(30420) + '\n'  # [B]DNS[/B]
            + cConfig().getLocalizedString(30417) + ' ' + BYPASS + '\n'  # DNS-Sperre umgehen: aktiviert/deaktiviert
            + cConfig().getLocalizedString(30434) + ' 1: ' + getDNS('Network.DNS1Address') + '\n' # DNS 1: <Nameserver>
            + cConfig().getLocalizedString(30434) + ' 2: ' + getDNS('Network.DNS2Address') + '\n' # DNS 2: <Nameserver>
            + '\n'
            + cConfig().getLocalizedString(30422) + '\n'  # [B]Indexseiten[/B]
            + list_of_PluginData
            )

    # Prueft je aktiver Site die Startseite (ein Thread je Site): eine Umleitung uebernimmt die neue Domain, in der
    # globalen Suche bleibt nur, wer geantwortet hat (ueber den Status, _searchAllowed). show_notify=False still beim
    # Start, True beim Button; retry=True (service.py): nur RETRY_STATUSES, ein Aussetzer beim Start klebte sonst.
    def checkDomain(self, show_notify=True, retry=False):
        import threading
        logger.info('Query status code of the provider' + (' (Nachpruefung)' if retry else ''))
        fileNames = self.__getFileNamesFromFolder(self.defaultFolder)
        # Wen die einmalige Uebernahme betrifft, steht fest, bevor ein Check startet: er schreibt den Status, aus dem sie
        # liest. Die Checks dieses Laufs starten deshalb erst mit dem Merker — ein zweiter Lauf laese sonst den neuen
        # Status als alten und stellte eine Seite an, die der Nutzer aus der Suche genommen hat.
        takeOver = None
        if not retry and cConfig().getSetting(_SEARCH_TAKEOVER) != 'true':
            takeOver = [fileName for fileName in fileNames if self._offByCheck(fileName)]
        threads = []
        for fileName in fileNames:
            try:
                # Der Dateiname ist der SITE_IDENTIFIER, wie beim Leeren der
                # falschen Domain darunter. Eine deaktivierte Site hat einen leeren Status und
                # faellt hier ebenfalls heraus.
                if retry and cConfig().getSetting('plugin_' + fileName + '_status') not in RETRY_STATUSES:
                    continue
                # Eine gespeicherte FALSCHE Domain (Sperr- oder Parkseite) VOR dem Import des Site-Files leeren:
                # das File uebernimmt beim Import den gespeicherten Wert als DOMAIN — danach geleert, fragte der
                # Check dieselbe falsche Domain erneut statt den Default. Der Dateiname ist der SITE_IDENTIFIER.
                if _isWrongDomain(cConfig().getSetting('plugin_' + fileName + '.domain')):
                    cConfig().setSetting('plugin_' + fileName + '.domain', '')
                    cConfig().setSetting('plugin_' + fileName + '_status', '')
                    logger.info('wrongDomain cleared for %s, checking the default domain' % fileName)
                pluginDataDomain = self.__getPluginDataDomain(fileName, self.defaultFolder)
                provider = pluginDataDomain['identifier']
                _domain = pluginDataDomain['domain']
                domain = cConfig().getSetting('plugin_' + provider + '.domain', _domain)
                base_link = 'https://' + domain + '/'  # wie URL_MAIN der Site-Files ('https://' + DOMAIN)

                if takeOver and provider in takeOver and pluginDataDomain['check']:
                    cConfig().setSetting('global_search_' + provider, 'true')
                    logger.info('globalSearch for %s switched on again (taken over from the domain check)' % provider)
                sActive = cConfig().getSetting('plugin_' + provider)
                if sActive == 'false':
                    cConfig().setSetting('plugin_' + provider + '.domain', '')
                    cConfig().setSetting('plugin_' + provider + '_status', '')
                elif sActive == 'true' and pluginDataDomain['check']:
                    t = threading.Thread(target=self._checkdomain, args=(provider, base_link), name=fileName)
                    # daemon: ein noch laufender Check-Thread (haengende Verbindung)
                    # darf den Kodi-Shutdown nicht blockieren.
                    t.daemon = True
                    threads += [t]
                    if takeOver is None:
                        t.start()
            except Exception:
                pass
        if takeOver is not None:
            cConfig().setSetting(_SEARCH_TAKEOVER, 'true')
            for t in threads:
                t.start()

        # Gesamt-Zeitdeckel statt unbegrenztem Warten: die Abrufe laufen PARALLEL mit eigenem Socket-Timeout, ein
        # haengender Thread hielte mit `join()` ohne Frist das Menue an (ein spaeter fertiger schreibt thread-sicher
        # nach). Das Budget liegt ueber dem Socket-Timeout, ein normaler Lauf wird NIE abgeschnitten.
        if retry and not threads:
            logger.info('checkDomain: Nachpruefung ohne Kandidaten')
            return
        deadline = time.time() + max(int(cConfig().getSetting('requestTimeout', 10)), 10) + 5
        for t in threads:
            remaining = deadline - time.time()
            if remaining <= 0:
                logger.info('checkDomain: Zeitbudget erreicht, restliche Domain-Checks laufen im Hintergrund weiter')
                break
            t.join(remaining)

        logger.info('Domains for all available Plugins updated')
        if threads and show_notify:
            infoDialog(cConfig().getLocalizedString(30820), sound=False, icon='INFO', time=6000)


    def _offByCheck(self, provider):
        """Einmalige Uebernahme aus Versionen, in denen der Domain-Check „Fuer globale Suche nutzen" selbst schaltete:
        True, wenn das „aus" von ihm stammt (Seite fiel beim letzten Check durch oder war abgeschaltet) — es geht auf
        „an" zurueck, jedes andere ist die Wahl des Nutzers. Den Wert von „Auto Domain Update" haelt Kodi weiter vor.
        """
        if cConfig().getSetting('global_search_' + provider) != 'false':
            return False
        sDomain = cConfig().getSetting('plugin_' + provider + '.domain')
        sStatus = cConfig().getSetting('plugin_' + provider + '_status').strip()
        if _isWrongDomain(sDomain):
            sDomain = sStatus = ''      # leert checkDomain, bevor es die Seite prueft
        if cConfig().getSetting('plugin_' + provider + '_checkdomain') == 'false':
            # abgeschaltete Seite: der Check nahm ihr Suche und Auto Domain Update und leerte den Status
            return sStatus == ''
        # durchgefallen: ein Status, mit dem der Check die Suche abschaltete; bei der Umleitung auf eine Sperrseite
        # liess er den Status der Umleitung stehen und leerte die Domain
        bWrong = sStatus.isdecimal() and 300 <= int(sStatus) < 400 and not sDomain
        return bWrong or not _searchAllowed(provider, sStatus)

    def _checkdomain(self, provider, base_link):
        try:
            oRequest = cRequestHandler(base_link, caching=False, ignoreErrors=True)
            oRequest.request()
            # Status LEER = gar keine HTTP-Antwort (Verbindungsabbruch, DNS-, TLS-Fehler): wie ein Timeout unklar,
            # kein Beleg fuer eine tote Seite — die Domain bleibt, STATUS_NO_CONNECT im Menue. Die globale Suche laesst
            # die Seite ueber den Status aus (_searchAllowed), bis die Nachpruefung des Service sie zurueckholt.
            sStatus = str(oRequest.getStatus() or '').strip()
            if sStatus == STATUS_OFFLINE_DNS:
                # Der DNS kennt den Namen nicht: die Domain existiert nicht mehr — der einzige verbindungslose
                # Fall, den wir sicher deuten, deshalb offline und globale Suche aus. Die Adresse bleibt stehen
                # (eine kurze Stoerung beim Anbieter sieht genauso aus, der naechste Check korrigiert sich).
                cConfig().setSetting('plugin_' + provider + '_status', STATUS_OFFLINE_DNS)
                logger.info('Domain unknown (DNS) ' + provider + ': - ' + base_link)
                return
            if sStatus == STATUS_CERT:
                # Der requestHandler hat das Zertifikat der Gegenseite abgelehnt: ohne sichere
                # Verbindung gibt es keine Abrufe, also auch keine globale Suche. Die Adresse
                # bleibt stehen wie bei jedem Fehler.
                cConfig().setSetting('plugin_' + provider + '_status', STATUS_CERT)
                logger.info('Certificate rejected ' + provider + ': - ' + base_link)
                return
            if not sStatus.lstrip('-').isdigit():
                cConfig().setSetting('plugin_' + provider + '_status', STATUS_NO_CONNECT)
                logger.info('No connection ' + provider + ': - ' + base_link)
                return
            status_code = int(sStatus)
            # Im Status steht sonst der HTTP-Code, bei Cloudflare wie bei DDoS-Guard 403 — der requestHandler
            # unterscheidet die Faelle ueber getProtection(), die Eigencodes dienen der Anzeige und nehmen die Seite
            # wie der 403 aus der globalen Suche. Fuer die Logik unten bleibt der echte status_code.
            sProtection = oRequest.getProtection()
            if sProtection == 'ddos':
                sStatusForMenu = STATUS_DDOS
            elif sProtection == 'cf':
                sStatusForMenu = STATUS_CLOUDFLARE
            else:
                sStatusForMenu = str(status_code)
            cConfig().setSetting('plugin_' + provider + '_status', sStatusForMenu)
            logger.info('Status Code ' + sStatusForMenu + '  ' + provider + ': - ' + base_link)

            if status_code == -1:
                # Lese-Timeout: der Handler faengt ihn selbst ab, er kommt als Status -1 an. .domain bleibt
                # ("langsam" ist nicht "tot"), aus der globalen Suche faellt die Seite wie bei fehlender
                # Verbindung (oben) bis zur Nachpruefung.
                logger.info('Timeout ' + provider + ': - ' + base_link)
                return

            if status_code >= 400:  # Fehlerantwort, Sperre oder Seite weg — Domain bleibt stehen
                # Fehlerbereich ab 400 ohne Obergrenze: Cloudflare antwortet mit 520-526, wenn der Ursprung nicht
                # erreichbar ist — dieselbe Lage wie ein 500er, die Domain bleibt (ein Zweig bis 503 loeschte sie).
                logger.info('Internal Server Error for ' + provider + ' (DDOS Guard, HTTP Error or Cloudflare active)')

            elif 300 <= status_code < 400:  # Domain erreichbar mit Umleitung
                url = oRequest.getRealUrl()
                redirected_domain = urlparse(url).hostname
                if _isWrongDomain(redirected_domain):
                    # eigener Status statt des Codes der Umleitung: geantwortet hat eine Sperr- oder Parkseite
                    cConfig().setSetting('plugin_' + provider + '.domain', '')
                    cConfig().setSetting('plugin_' + provider + '_status', STATUS_WRONG_DOMAIN)
                    logger.info('Redirect to wrong domain: ' + redirected_domain + ' for ' + provider)
                else:
                    cConfig().setSetting('plugin_' + provider + '.domain', redirected_domain)

            elif status_code == 200:  # Domain erreichbar
                cConfig().setSetting('plugin_' + provider + '.domain', urlparse(base_link).hostname)
            # Antwort ohne Fehler, aber nicht 200 (204, 202 einer Challenge-Seite, sonstige 2xx): erreichbar, aber ohne
            # normalen Inhalt, die Lage ist unklar. Die Domain bleibt, die globale Suche ruht bis zum naechsten Check.
            else:
                logger.info('Unexpected status ' + provider + ' - no globalSearch for ' + provider + ' until the next check.')
        except TimeoutError:
            # Sicherheitsnetz: den Lese-Timeout faengt der requestHandler selbst ab (Status -1, oben); kommt er doch
            # von woanders, gleiche Behandlung — .domain unangetastet, globale Suche aus bis zur Nachpruefung. -1 ist
            # kein gueltiger HTTP-Status und wird im Menue als Timeout ausgewiesen.
            cConfig().setSetting('plugin_' + provider + '_status', '-1')
            logger.info('Timeout ' + provider + ': - ' + base_link)
        except Exception as e:
            # Rest-Netz fuer Unvorhergesehenes (Netzfehler ohne Antwort landen nicht hier): die Domain bleibt — ein
            # unbekannter Fehler belegt nicht, dass die Adresse falsch ist. Die globale Suche geht aus, weil wir ueber
            # die Erreichbarkeit nichts wissen.
            logger.error('checkdomain failed for %s: %s' % (provider, e))
            # Status auf 0 statt den alten Wert stehen zu lassen: sonst zeigte eine Seite, die nicht mehr antwortet,
            # weiter ihren letzten Code (z.B. 200 = "Online"). 0 zeigt STATUS_LABELS als "Unbekannter Fehler".
            cConfig().setSetting('plugin_' + provider + '_status', STATUS_UNKNOWN)
            logger.info('Error ' + provider + ' not available.')
            pass
