
# -*- coding: utf-8 -*-
# Python 3

import os
import sys
import xbmc
import xbmcgui
import xbmcplugin

from resources.lib.config import cConfig
from resources.lib.logger import logger
from resources.lib.gui.contextElement import cContextElement
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.handler.parameterHandler import ParameterHandler, neutralDomain, siteDomain
from resources.lib.tools import cParser
from urllib.parse import quote_plus, urlencode


def _positiv(wert):
    """Staffel bzw. Folge der Site als Zahl ueber 0? Eine Nicht-Zahl (Doppelfolge '1-2', 'X1') zaehlt als
    keine — int() wuerfe darauf, und die ganze Liste braeche mit einem Skriptfehler ab.
    """
    try:
        return float(wert) > 0
    except (TypeError, ValueError):
        return False


class cGui:

    # Unterdrueckt die "Keine Eintraege"-Meldung waehrend einer globalen Suche.
    # Klassenattribut, damit es fuer ALLE cGui-Instanzen gilt — die Worker-Threads
    # der globalen Suche legen sich jeweils eigene an.
    _globalSearch = False
    # Merker fuer den Notabschluss im Dispatch (xstream.parseUrl): _infoShown = eine "kein Inhalt"-Meldung kam,
    # _endSet = das Verzeichnis ist ordentlich abgeschlossen. Klassenattribute, weil eine Site-Funktion sich eine
    # eigene cGui-Instanz baut und der Dispatch sie nicht in der Hand hat.
    _infoShown = False
    _endSet = False
    # Merker "Inhaltsart gesetzt" (setView), ebenso ein Klassenattribut: Sites setzen die Ansicht oft auf einer
    # eigenen Instanz und schliessen auf einer anderen ab — als Instanz-Merker setzte der Abschluss 'files' darueber
    # (Kodi behaelt den letzten setContent-Aufruf), Staffel- und Folgenlisten kaemen als Dateien an.
    _viewSet = False
    # This class "abstracts" a list of xbmc listitems.
    def __init__(self):
        try:
            self.pluginHandle = int(sys.argv[1])
        except:
            self.pluginHandle = 0
        try:
            self.pluginPath = sys.argv[0]
        except:
            self.pluginPath = ''
        # for globalSearch or alterSearch
        self.globalSearch = False
        self._collectMode = False
        self.searchResults = []

    def addFolder(self, oGuiElement, params='', bIsFolder=True, iTotal=0, isHoster=False):
        # add GuiElement to Gui, adds listitem to a list
        # abort xbmc list creation if user requests abort
        if xbmc.Monitor().abortRequested():
            self.setEndOfDirectory(False)
            raise RuntimeError('UserAborted')
        # store result in list if we searched global for other sources
        if self._collectMode:
            import copy
            self.searchResults.append({'guiElement': oGuiElement, 'params': copy.deepcopy(params), 'isFolder': bIsFolder})
            return
        self.__addItem(oGuiElement, params, bIsFolder, iTotal, isHoster)

    def __addItem(self, oGuiElement, params, bIsFolder, iTotal, isHoster):
        sUrl = self.__createItemUrl(oGuiElement, bIsFolder, params)
#kasi
        try:
            if params.exist('trumb'): oGuiElement.setIcon(params.getValue('trumb'))
        except:
            pass

        listitem = self.createListItem(oGuiElement)
        if not bIsFolder and cConfig().getSetting('hosterSelect') == 'List':
            bIsFolder = True
        if isHoster:
            bIsFolder = False
        listitem = self.__createContextMenu(oGuiElement, listitem, bIsFolder, sUrl)
        if not bIsFolder:
            listitem.setProperty('IsPlayable', 'true')
        xbmcplugin.addDirectoryItem(self.pluginHandle, sUrl, listitem, bIsFolder, iTotal)

    def addNextPage(self, site, function, params='', sPageInfo=''):
        # sPageInfo haengt die Seitenlage an den Weiter-Eintrag ("… (3/12)").
        # Sie kommt NUR mit, wenn die Seite ihre letzte Seitenzahl selbst nennt —
        # geraten wird nichts, und ohne die Angabe sieht der Eintrag aus wie immer.
        sTitle = cConfig().getLocalizedString(30279)
        if sPageInfo:
            sTitle += ' %s' % sPageInfo
        guiElement = cGuiElement(sTitle, site, function)
        # Der Weiter-Eintrag ist kein Kind des angeklickten Eintrags: ohne dessen Bild (trumb) zeigt er wie ab Seite 2
        # das Logo der Seite statt des Covers, ueber das die Liste geoeffnet wurde.
        if isinstance(params, ParameterHandler):
            params = params.copy(without=('trumb',))
        self.addFolder(guiElement, params)

    @staticmethod
    def pageInfo(iCurrent, iLast):
        # "(3/12)" fuer den Weiter-Eintrag; leer, wenn die Seitenzahl unbekannt
        # oder unplausibel ist. Der Schraegstrich ist wie die Klammern reines
        # Format und braucht keine Uebersetzung — deshalb kein Anzeigetext.
        try:
            iCurrent, iLast = int(iCurrent), int(iLast)
        except (TypeError, ValueError):
            return ''
        if iLast < 2 or iCurrent < 1 or iCurrent > iLast:
            return ''
        return '(%d/%d)' % (iCurrent, iLast)

    def createListItem(self, oGuiElement):
        itemValues = oGuiElement.getItemValues()
        itemTitle = oGuiElement.getTitle()
        infoString = ''
        if self.globalSearch:
            infoString += ' %s' % oGuiElement.getSiteName()
        if oGuiElement._sLanguage != '':
            infoString += ' (%s)' % oGuiElement._sLanguage
        if oGuiElement._sQuality != '':
            infoString += ' [%s]' % oGuiElement._sQuality
        if infoString:
            infoString = '[I]%s[/I]' % infoString
        itemValues['title'] = itemTitle + infoString
        if 'plot' not in itemValues or itemValues['plot'] == '':
            itemValues['plot'] = ' ' #kasi Alt 255
        listitem = xbmcgui.ListItem(itemTitle + infoString)
        self.setInfoTagVideo(oGuiElement, listitem)

        # Site-Logo als Default: nackte Menue-Eintraege (kein Thumbnail, Icon noch DefaultFolder) bekommen das Logo
        # aus art/sites/<SITE_IDENTIFIER>.png; nicht bei echtem Poster/Thumbnail oder gesetztem Icon (trumb-Hook).
        sIcon = oGuiElement.getIcon()
        sThumb = oGuiElement.getThumbnail()
        sSite = oGuiElement.getSiteName()
        if sSite and not sThumb and sIcon == cGuiElement.DEFAULT_FOLDER_ICON:
            sSiteLogo = os.path.join(cConfig().getAddonInfo('path'), 'resources', 'art', 'sites', '%s.png' % sSite)
            if os.path.exists(sSiteLogo):
                sIcon = sSiteLogo
                sThumb = sSiteLogo
        listitem.setArt({'icon': sIcon, 'thumb': sThumb, 'poster': sThumb, 'fanart': oGuiElement.getFanart()})
        aProperties = oGuiElement.getItemProperties()
        if len(aProperties) > 0:
            for sPropertyKey in aProperties.keys():
                listitem.setProperty(sPropertyKey, aProperties[sPropertyKey])
        return listitem

    @staticmethod
    def _resolveVideoMediaType(oGuiElement, itemValues):
        """Korrekter Kodi-Medientyp fuer setMediaType: echtes _mediaType, dann itemValues['mediaType'], sonst
        getType() ('video'), damit Nicht-Video-Eintraege wie Menue-/Ordnerpunkte unveraendert bleiben.
        """
        media_type = (getattr(oGuiElement, '_mediaType', '') or '').lower()
        if media_type in ('movie', 'tvshow', 'season', 'episode', 'musicvideo'):
            return media_type
        mv = itemValues.get('mediaType')
        if mv:
            return str(mv).lower()
        return oGuiElement.getType()

    def setInfoTagVideo(self, oGuiElement, listitem):
        itemValues = oGuiElement.getItemValues()
        vtag = listitem.getVideoInfoTag()
        
        vtag.setMediaType(self._resolveVideoMediaType(oGuiElement, itemValues))
        
        # Bewusst kein vtag.setTitle: der Titel steht bereits als Label des ListItems
        # (Originalbegruendung: der Infostring ginge beim erneuten Setzen verloren).
        if 'plot' in itemValues:
            try:
                vtag.setPlot(itemValues['plot'])
            except: pass
        if 'year' in itemValues:
            try:
                vtag.setYear(int(itemValues['year']))
            except: pass
        if 'season' in itemValues:
            try:
                vtag.setSeason(int(itemValues['season']))
            except: pass
        if 'episode' in itemValues:
            try:
                vtag.setEpisode(int(itemValues['episode']))
            except: pass
        if 'TVShowTitle' in itemValues:
            try:
                vtag.setTvShowTitle(itemValues['TVShowTitle'])
            except: pass
        if 'cast' in itemValues:
            try:
                vtag.setCast([xbmc.Actor(cast[0], cast[1], thumbnail=cast[2]) for cast in itemValues['cast']])
            except: pass
        if 'country' in itemValues:
            try:
                vtag.setCountries([itemValues['country']])
            except: pass
        if 'duration' in itemValues:
            # minuten in sekunden umrechnen
            try:
                vtag.setDuration(int(itemValues['duration']) * 60)
            except: pass
        if 'rating' in itemValues:
            try:
                vtag.setRating(float(itemValues['rating']))
            except: pass
        if 'genre' in itemValues:
            try:
                sGenre = itemValues.get('genre') or ''
                if sGenre:
                    vtag.setGenres(sGenre.split(' / '))
            except: pass
        if 'tmdb_id' in itemValues:
            try:
                vtag.setUniqueID(str(itemValues['tmdb_id']), 'tmdb')
            except: pass
        if 'originaltitle' in itemValues:
            try:
                vtag.setOriginalTitle(itemValues['originaltitle'])
            except: pass
        if 'trailer' in itemValues:
            try:
                vtag.setTrailer(itemValues['trailer'])
            except: pass
        if 'tagline' in itemValues:
            try:
                vtag.setTagLine(itemValues['tagline'])
            except: pass
        # Bewusst kein vtag.setStudios (Originalbegruendung: Kodi sucht sonst Bilder
        # der Studios und schreibt Fehler ins Logfile).
        if 'premiered' in itemValues:
            try:
                vtag.setPremiered(itemValues['premiered'])
            except: pass    


    def __createContextMenu(self, oGuiElement, listitem, bIsFolder, sUrl):
        contextmenus = []
        itemValues = oGuiElement.getItemValues()
        contextitem = cContextElement()
        # Sauberer Titel fuer Trailer, TMDB-Info und Weitere Quellen: ein Film sucht mit seinem Filmtitel
        # ('originaltitle', wenn das Label einen Vorsatz traegt, z.B. "5 - Titel"), Staffeln und Folgen mit der Serie
        # (TVShowTitle), sonst der Titel des Eintrags.
        if oGuiElement._mediaType == 'movie':
            _cleanTitle = itemValues.get('originaltitle', '') or oGuiElement.getTitle()
        else:
            _cleanTitle = itemValues.get('TVShowTitle', '') or oGuiElement.getTitle()
        # 1. Trailer
        if oGuiElement._mediaType in ('movie', 'tvshow'):
            contextitem.setTitle(cConfig().getLocalizedString(30027))  # Trailer Funktion
            trailerParams = {
                'function': 'playTrailer',
                'title': _cleanTitle,
                'year': oGuiElement._sYear or str(itemValues.get('year', '')),
                'mediatype': oGuiElement._mediaType,
                'poster': oGuiElement.getThumbnail(),
            }
            if 'tmdb_id' in itemValues and itemValues['tmdb_id']:
                trailerParams['tmdb_id'] = str(itemValues['tmdb_id'])
            trailerUrl = "%s?%s" % (self.pluginPath, urlencode(trailerParams))
            contextmenus += [(contextitem.getTitle(), "RunPlugin(%s)" % trailerUrl)]
            # Trailer-URL als ListItem-Property setzen damit Skins
            # den Trailer auch in Widgets anzeigen koennen
            listitem.setProperty('trailer', trailerUrl)
        # 2. TMDB Info
        if oGuiElement._mediaType == 'movie' or oGuiElement._mediaType == 'tvshow':
            contextitem.setTitle(cConfig().getLocalizedString(30239))   # TMDB Info
            searchParams = {'searchTitle': _cleanTitle, 'sMeta': oGuiElement._mediaType, 'sYear': oGuiElement._sYear}
            # Bekannte TMDB-ID mitgeben wie beim Trailer: das Fenster zeigt dann genau den Film des Eintrags mit einem
            # Aufruf statt einer Namenssuche plus Details (unsere Property heisst tmdb_id).
            if 'tmdb_id' in itemValues and itemValues['tmdb_id']:
                searchParams['tmdb_id'] = str(itemValues['tmdb_id'])
            contextmenus += [(contextitem.getTitle(), "RunPlugin(%s?function=viewInfo&%s)" % (self.pluginPath, urlencode(searchParams),),)]
        # 3. Hoster wählen
        if not bIsFolder and cConfig().getSetting('hosterSelect') == 'Auto':
            contextitem.setTitle(cConfig().getLocalizedString(30149))   # select Hoster
            contextmenus += [(contextitem.getTitle(), "RunPlugin(%s&playMode=play&manual=1)" % (sUrl,),)]
        # 4. Weitere Quellen — nur fuer echte Titel (Film und Serie, Staffel und Folge mit Seriennamen): an Menue-
        # Eintraegen und Hostern suchte der Punkt sonst deren Label.
        if oGuiElement._mediaType in ('movie', 'tvshow') or (oGuiElement._mediaType in ('season', 'episode') and itemValues.get('TVShowTitle')):
            contextitem.setTitle(cConfig().getLocalizedString(30243))   # Weitere Quellen
            searchParams = {'searchTitle': _cleanTitle}
            contextmenus += [(contextitem.getTitle(), "Container.Update(%s?function=searchAlter&%s)" % (self.pluginPath, urlencode(searchParams),),)]
        # Kein eigener Eintrag „Info" an Staffel und Folge: Kodis Info-Fenster oeffnet fuer sie nicht (ihre
        # Info-Daten tragen keinen Titel). Kein „Zur Abspielliste hinzufuegen": der Link stand beim Hinzufuegen
        # fest, ohne Ausweich-Hoster und Player-Ueberwachung (hoster.play, cPlayer.startPlayer).
        listitem.addContextMenuItems(contextmenus)
        return listitem

    def setEndOfDirectory(self, success=True, pUpdateListing=False, pCacheToDisc=True):
        # Ein Aufruf schliesst sein Verzeichnis genau einmal ab, ein zweiter Abschluss tut nichts (sonst meldete er die
        # Sortierarten ein zweites Mal an); showSearch schliesst ab, falls die Liste ohne Abschluss zurueckkehrt.
        if cGui._endSet:
            return
        # mark the listing as completed, this is mandatory
        cGui._endSet = True
        if not cGui._viewSet:
            self.setView('files')
        xbmcplugin.setPluginCategory(self.pluginHandle, "")
        # add some sort methods, these will be available in all views
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_UNSORTED)
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_VIDEO_RATING)
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_LABEL)
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_DATE)
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_PROGRAM_COUNT)
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_VIDEO_RUNTIME)
        xbmcplugin.addSortMethod(self.pluginHandle, xbmcplugin.SORT_METHOD_GENRE)
        xbmcplugin.endOfDirectory(self.pluginHandle, succeeded=success, updateListing=pUpdateListing, cacheToDisc=pCacheToDisc)

    def setView(self, content='movies'):
        # set the listing to a certain content, makes special views available (docs.kodi.tv: xbmcplugin setContent;
        # seasons is also supported but not listed). Die Ansicht selbst waehlt der Skin bzw. der Nutzer im Seitenmenue.
        content = content.lower()
        supportedViews = ['files', 'songs', 'artists', 'albums', 'movies', 'tvshows', 'seasons', 'episodes', 'musicvideos']
        if content in supportedViews:
            cGui._viewSet = True
            xbmcplugin.setContent(self.pluginHandle, content)

    @staticmethod
    def __callInTitle():
        """Steckt der laufende Aufruf schon in einem Titel? Dann traegt er, was gui den Eintraegen unterhalb eines Titels
        mitgibt: den Seriennamen, die Staffel oder die Folge."""
        aCall = ParameterHandler().getAllParameters()
        return any(k in aCall for k in ('TVShowTitle', 'season', 'episode'))

    def __createItemUrl(self, oGuiElement, bIsFolder, params=''):
        if params == '':
            params = ParameterHandler()
        # Ab hier auf einer KOPIE: die Werte gehoeren nur zu diesem Eintrag, im Params-Objekt des Aufrufers
        # erbte sie jeder weitere (falsches Jahr, fremdes Poster). Ein 'trumb' aus dem Klick kommt nicht mit:
        # die Adresse traegt das Bild DIESES Eintrags, doppelt gewaenne der letzte (Kinder mit Grosseltern-Bild).
        aInherited = params.inherited()
        params = ParameterHandler.from_dict({k: v for k, v in params.to_dict().items() if k != 'trumb'})
        itemValues = oGuiElement.getItemValues()
        if aInherited and oGuiElement._mediaType in ('movie', 'tvshow') and not self.__callInTitle():
            # Filme und Serien tragen nur, was die Seite fuer sie gesetzt hat: Geerbtes aus dem Aufruf der Liste
            # (Genre, Buchstabe, Listenadresse) machte die Adresse vom Weg abhaengig, Kodi fuehrt Gesehen-Haken
            # und Fortsetzen-Punkt je Adresse. In einem Titel (Filmliste einer Serie) bleibt das Erbe der Serie.
            params = ParameterHandler.from_dict({k: v for k, v in params.to_dict().items() if k not in aInherited})
        if 'tmdb_id' in itemValues and itemValues['tmdb_id']:
            params.setParam('tmdbID', itemValues['tmdb_id'])
        elif oGuiElement._mediaType in ('movie', 'tvshow'):
            # Filme und Serien tragen nur ihre EIGENE TMDB-ID: eine geerbte gehoert zum Eintrag davor (Serie
            # bei ihrer Filmliste, TMDB-Browser-Eintrag bei Weitere Quellen) und stuende an der Wiedergabe falsch.
            # Staffeln, Folgen und Hoster erben die ID ihrer Serie; getParameterAsUri laesst den leeren Wert weg.
            params.setParam('tmdbID', '')
        if 'TVShowTitle' in itemValues and itemValues['TVShowTitle']:
            params.setParam('TVShowTitle', itemValues['TVShowTitle'])
        if 'season' in itemValues and _positiv(itemValues['season']):
            params.setParam('season', itemValues['season'])
        if 'episode' in itemValues and _positiv(itemValues['episode']):
            params.setParam('episode', itemValues['episode'])
        if not bIsFolder:
            params.setParam('MovieTitle', oGuiElement.getTitle())
            thumbnail = oGuiElement.getThumbnail()
            if thumbnail:
                params.setParam('thumb', thumbnail)
            if oGuiElement._mediaType:
                params.setParam('mediaType', oGuiElement._mediaType)
            elif 'TVShowTitle' in itemValues and itemValues['TVShowTitle']:
                params.setParam('mediaType', 'tvshow')
            if 'season' in itemValues and _positiv(itemValues['season']):
                params.setParam('mediaType', 'season')
            # Jede Folge mit einer Nummer ist eine Folge — auch eine Doppelfolge ('1-2') oder 'X1', deren Nummer oben
            # nicht als Zahl mitgeht; sonst truege die Wiedergabe den Medientyp der Staffel
            if 'episode' in itemValues and str(itemValues['episode']).strip():
                params.setParam('mediaType', 'episode')
            # Das Jahr geht mit in die Adresse: die Wiedergabe setzt es am Player (hoster.py)
            if 'year' in itemValues and itemValues['year']:
                params.setParam('year', itemValues['year'])
        try:
            if params.getValue('sUrl').startswith("plugin://"):
                return  params.getValue('sUrl')
        except: pass
        # Adressen der eigenen Seite gehen ohne ihre Domain in die Adresse des Eintrags (Platzhalter, ParameterHandler);
        # erst hier, eine Adresse eines anderen Addons (oben) bleibt, wie sie ist
        sDomain = siteDomain(oGuiElement.getSiteName(), bLoad=False)
        if sDomain:
            params = ParameterHandler.from_dict({k: neutralDomain(v, sDomain) for k, v in params.to_dict().items()})
        sParams = params.getParameterAsUri()
        if len(oGuiElement.getFunction()) == 0:
            sUrl = "%s?site=%s&title=%s&%s" % (self.pluginPath, oGuiElement.getSiteName(), quote_plus(oGuiElement.getTitle()), sParams)
        else:
            #kasi
            # Die Bild-Adresse MUSS kodiert werden wie der Titel daneben: ein ? oder & (etwa ?format=webp) zerreisst
            # sonst die Parameterliste dieser Adresse. Der ParameterHandler dekodiert beim Lesen ueber parse_qsl.
            sUrl = "%s?site=%s&function=%s&title=%s&trumb=%s&%s" % (self.pluginPath, oGuiElement.getSiteName(), oGuiElement.getFunction(), quote_plus(oGuiElement.getTitle()), quote_plus(neutralDomain(str(oGuiElement.getThumbnail() or ''), sDomain)), sParams)
            if not bIsFolder:
                sUrl += '&playMode=play'
        return sUrl

    @staticmethod
    def showKeyBoard(sDefaultText="", sHeading=""):
        oKeyboard = xbmc.Keyboard(sDefaultText, sHeading)
        oKeyboard.doModal()
        if oKeyboard.isConfirmed():
            # Randstaendige Leerzeichen abschneiden: sie gingen in Suchadresse und Titelfilter ein und kosteten
            # Treffer — HIER, weil jeder Sucheinstieg durch die Tastatur laeuft; nur Leerzeichen bleibt False.
            # Typografische Apostrophe werden zum geraden (Begruendung in cParser.plainApostrophe).
            sSearchText = cParser.plainApostrophe(oKeyboard.getText().strip())
            if len(sSearchText) > 0:
                return sSearchText
        return False

    @staticmethod
    def showNumpad(defaultNum="", numPadTitle=cConfig().getLocalizedString(30251)):
        defaultNum = str(defaultNum)
        dialog = xbmcgui.Dialog()
        num = dialog.numeric(0, numPadTitle, defaultNum)
        return num

    @staticmethod
    def openSettings():
        cConfig().showSettingsWindow()

    @staticmethod
    def showError(sTitle, sDescription, iSeconds=0):
        # Die allgemeinen Hoster-Meldungen (30134, 30135) entfallen wie die Leer-Meldungen in showInfo, wenn der
        # requestHandler in diesem Klick schon einen Abruffehler gemeldet hat (die Site fand den Link nicht, weil
        # ihr Abruf scheiterte); im Hosterlink-Schritt zeigt er kein Fenster (quietWindows), dann kommt sie.
        if sDescription in (cConfig().getLocalizedString(30134), cConfig().getLocalizedString(30135)):
            rh = sys.modules.get('resources.lib.handler.requestHandler')
            if rh is not None and rh.errorShown():
                logger.info('Hoster-Meldung entfaellt: der Abruffehler wurde schon gemeldet')
                return
        if iSeconds == 0:
            iSeconds = 1000
        else:
            iSeconds = iSeconds * 1000
        xbmc.executebuiltin("Notification(%s,%s,%s,%s)" % (str(sTitle), (str(sDescription)), iSeconds, cConfig().getAddonInfo('icon')))

    @staticmethod
    def showInfo(sTitle='xStream', sDescription=cConfig().getLocalizedString(30253), iSeconds=0):
        # Waehrend einer globalen Suche wird nichts gemeldet: dort laufen bis zu zehn Seiten parallel, jede ohne
        # Treffer meldete sich sonst einzeln. Der Schutz sitzt HIER statt bei den ueber hundert showInfo-Aufrufen der
        # Site-Files. (Fund von Sascha/KUS)
        if cGui._globalSearch:
            return
        cGui._infoShown = True
        # Hat der requestHandler in diesem Klick schon einen Abruffehler gemeldet, entfallen die Leer-Meldungen 30253
        # und 30141 (sonst zwei Hinweise fuer einen Klick); eigene Texte kommen immer, _infoShown bleibt gesetzt. Ein
        # stiller Abruf (ignoreErrors) setzt den Merker nicht, dort bleibt die Leer-Meldung.
        if sDescription in (cConfig().getLocalizedString(30253), cConfig().getLocalizedString(30141)):
            rh = sys.modules.get('resources.lib.handler.requestHandler')
            if rh is not None and rh.errorShown():
                logger.info('Leer-Meldung entfaellt: der Abruffehler wurde schon gemeldet')
                return
        if iSeconds == 0:
            iSeconds = 1000
        else:
            iSeconds = iSeconds * 1000
        xbmc.executebuiltin("Notification(%s,%s,%s,%s)" % (str(sTitle), (str(sDescription)), iSeconds, cConfig().getAddonInfo('icon')))

    @staticmethod
    def showLanguage():
        # Der Hinweis fordert auf, die Sprachauswahl zu aendern — nur sinnvoll, wenn eine Sprache eingeschraenkt
        # ist. Bei "Alle" (0 oder leer) hat der Titel schlicht keine Hoster: dann meldet hoster.py die leere
        # Liste selbst (30141), hier NICHTS. Geprueft wird auf die drei echten Sprachwerte statt auf "0".
        if cConfig().getSetting('prefLanguage') not in ('1', '2', '3'):
            return
        xbmcgui.Dialog().ok('xStream', cConfig().getLocalizedString(30823))
