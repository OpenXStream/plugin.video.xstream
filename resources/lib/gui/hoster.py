# -*- coding: utf-8 -*-
# Python 3
#
# Heptamer: Korrektur getpriorities (nun werden alle Hoster gelesen und sortiert)
# Heptamer: m3u8 und mpd Files - MimeType für native Kodi Wiedergabe

import re

import xbmc
import xbmcgui 
import xbmcplugin
from resources.lib.handler.parameterHandler import ParameterHandler
from resources.lib.handler.requestHandler import quietWindows
from resources.lib.handler.pluginHandler import loadSite, siteFunction
from resources.lib.gui.guiElement import cGuiElement
from resources.lib.gui.gui import cGui
from resources.lib.config import cConfig
from resources.lib.captcha.captcha_schemas import clear_gate
from resources.lib.player import cPlayer, applyIsa, probeStream
from resources.lib.logger import logger



def _quality_to_res(value):
    # Hoster-'quality' ist je nach Site ein roher String ('1080p', '1080', 'HD', '4K' ...).
    # Robust auf eine Pixelhoehe zum Sortieren abbilden; nicht-aufloesende Labels -> 0.
    s = str(value).lower()
    if '2160' in s or '4k' in s: return 2160
    if '1440' in s or '2k' in s: return 1440
    if '1080' in s: return 1080
    if '720' in s: return 720
    if '480' in s: return 480
    if '360' in s: return 360
    if '240' in s: return 240
    m = re.search(r'(\d{3,4})', s)
    return int(m.group(1)) if m else 0


class cHosterGui:
    def __init__(self):
        self.dialog = False
        self._attempts = 0  # Uebergaben an den Player in diesem Lauf (Auto-Modus: je Hoster eine)
        self._isa = False   # der laufende Versuch spielt ueber InputStream Adaptive (player.applyIsa)
        self._gemeldet = False  # eine Hoster-Meldung (_melden) kam in diesem Lauf schon

    def _melden(self, iText, iSeconds):
        # Hoster-Meldung als Einblendung, mit Merker fuer streamAuto: hat am Ende kein Hoster gespielt und kam
        # bis dahin keine Meldung, sagt streamAuto es einmal (30141) — sonst bliebe xStream stumm, wenn jede
        # Hosterlink-Funktion ohne Link zurueckkam, und der Nutzer saehe nur Kodis eigenes Fenster.
        self._gemeldet = True
        cGui().showError('xStream', cConfig().getLocalizedString(iText), iSeconds)

    def _resolveWithCaptcha(self, resolver, mediaUrl):
        # Normalfall ist ein resolve()-Aufruf. Steht auf der Hoster-Seite ein Gate, das ResolveURL nicht kennt
        # (Cloudflare Turnstile), prueft clear_gate (Muster in captcha_schemas.py) die Seite EINMAL und raeumt es,
        # _resolveAfterCaptcha loest neu auf (Freigabe-Cookie im Jar von ResolveURLs Net); ohne Schluessel kein Abruf.
        try:
            link = resolver.resolve(mediaUrl)
        except resolver.resolver.ResolverError:
            if not clear_gate(mediaUrl):
                raise
            return self._resolveAfterCaptcha(resolver, mediaUrl)
        if link is False and clear_gate(mediaUrl):
            link = self._resolveAfterCaptcha(resolver, mediaUrl)
        return link

    def _resolveAfterCaptcha(self, resolver, mediaUrl):
        # Nach dem Raeumen liefert die Hoster-Seite den Player nicht immer beim ERSTEN Abruf, obwohl das Freigabe-
        # Cookie sitzt; ein zweiter Versuch kostet keine weitere Captcha-Loesung, nur einen Seitenabruf.
        try:
            link = resolver.resolve(mediaUrl)
        except resolver.resolver.ResolverError:
            link = False
        if link:
            return link
        return resolver.resolve(mediaUrl)

    def _hosterLink(self, function, link):
        # Die Hosterlink-Funktion der Site (getHosterUrl); manche rufen selbst ab (Weiterleitung, Token). Scheitert
        # das, meldet _getInfoAndResolve EINE Einblendung (30134), bei gar keiner Rueckgabe streamAuto am Ende einmal;
        # das Fehlerfenster des requestHandlers bleibt hier aus (blockierte je totem Hoster), die Adresse steht im Log.
        with quietWindows():
            return function(link)

    def _getInfoAndResolve(self, siteResult):
        params = ParameterHandler()
        fileName = params.getValue('MovieTitle')
        # Der Link kommt allein aus dem Ergebnis der Site (streamUrl).
        mediaUrl = siteResult.get('streamUrl', False) if siteResult else False
        try:
            import resolveurl as resolver
            if mediaUrl:
                logger.info('-> [hoster]: resolve: ' + mediaUrl)
                link = mediaUrl if siteResult['resolved'] else self._resolveWithCaptcha(resolver, mediaUrl)
            else:
                self._melden(30134, 5)
                return False
        except resolver.resolver.ResolverError as e:
            logger.error('-> [hoster]: ResolverError: %s' % e)
            self._melden(30135, 7)
            return False
        if link is False:
            # ResolveURL liefert False OHNE ResolverError, wenn kein Resolver auf die Adresse passt (neue
            # Hoster-Domain) oder der zustaendige leer ausgeht: dieselbe Einblendung wie beim ResolverError, damit
            # der Auto-Weg je totem Hoster nur eine Einblendung zeigt und kein Fenster.
            logger.error('-> [hoster]: no resolver result for %s' % mediaUrl)
            bKnown = bool(mediaUrl) and resolver.HostedMediaFile(url=mediaUrl).valid_url()
            self._melden(30135 if bKnown else 30144, 7)
            return False
        if link is not False:
            data = {'title': fileName, 'season': params.getValue('season'), 'episode': params.getValue('episode'), 'showTitle': params.getValue('TVShowTitle'), 'thumb': params.getValue('thumb'), 'link': link, 'tmdb_id': params.getValue('tmdbID'), 'year': params.getValue('year'), 'mediaType': params.getValue('mediaType')}
            return data
        return False

    def play(self, siteResult=False):
        logger.info('-> [hoster]: attempt to play file')
        data = self._getInfoAndResolve(siteResult)
        if not data:
            return False
        # Vorab-Abruf der Stream-Adresse (player.probeStream): antwortet sie nicht, startet der Player nicht — eine
        # Einblendung statt Kodis Wartezeit, im Auto-Modus der naechste Hoster; das Fortschrittsfenster bleibt offen.
        bAnswered, head = probeStream(data['link'])
        if not bAnswered:
            self._melden(30921, 7)
            return False
        if self.dialog:
            try:
                self.dialog.close()
            except:
                pass

        logger.info('-> [hoster]: play file link: ' + str(data['link']))
        list_item = xbmcgui.ListItem(path=data['link'])
        # MimeType setzen damit Kodi das Format nativ erkennt
        if '.m3u8' in data['link']:
            list_item.setMimeType('application/vnd.apple.mpegurl')
            list_item.setContentLookup(False)
        # HLS ueber InputStream Adaptive, wenn es aktiv ist; die Adresse kommt
        # dann ohne Pipe zurueck, die Header stehen am ListItem.
        data['link'], self._isa = applyIsa(list_item, data['link'], head)

        if 'youtube' in data['link']:
            import time
            time.sleep(1)
        if data['thumb']:
            list_item.setArt({'thumb': data['thumb']})

        self._setVideoInfo(list_item.getVideoInfoTag(), data)

        list_item.setProperty('IsPlayable', 'true')
        if self._attempts:
            # Ausweich-Hoster im Auto-Modus: Kodis Fenster "Wiedergabe nicht moeglich"
            # des vorigen Hosters hat streamAuto schon geschlossen; hier noch einmal, falls
            # Kodi es erst danach gezeichnet hat (es bliebe sonst bis zum OK stehen).
            xbmc.executebuiltin('Dialog.Close(okdialog,true)')
        # Den Plugin-Handle nimmt Kodi nur EINMAL an (danach verpufft setResolvedUrl ohne Meldung, startPlayer()
        # wartete vergeblich) — jeder weitere Hoster startet deshalb direkt ueber den Player.
        if cGui().pluginHandle > 0 and not self._attempts:
            xbmcplugin.setResolvedUrl(cGui().pluginHandle, True, list_item)
        else:
            xbmc.Player().play(data['link'], list_item)
        self._attempts += 1
        return cPlayer().startPlayer(isa=self._isa)

    def _setVideoInfo(self, vtag, data):
        """Medientyp, Titel, Serie mit Staffel und Folge, Jahr und IDs auf dem ListItem der Wiedergabe (play)."""
        # Korrekten MediaType setzen (movie, episode statt video). Trakt bestimmt den Typ bei
        # Plugin-Wiedergaben selbst aus Staffel und Folge (Quelle unten).
        if data.get('showTitle') and data.get('episode'):
            vtag.setMediaType('episode')
        elif data.get('mediaType') in ('movie', 'episode', 'tvshow', 'season'):
            vtag.setMediaType(data['mediaType'])
        else:
            vtag.setMediaType('video')
        if data.get('title'):
            try:
                vtag.setTitle(str(data['title']))
            except: pass
        if data.get('showTitle'):
            try:
                vtag.setTvShowTitle(data['showTitle'])
            except: pass
            if data.get('season'):
                try:
                    vtag.setSeason(int(data['season']))
                except: pass
            if data.get('episode'):
                try:
                    vtag.setEpisode(int(data['episode']))
                except: pass
        # Jahr und TMDB-ID setzen: wer die IDs der Wiedergabe liest (mdblist, OpenSubtitles), findet den Titel
        # direkt; Trakt liest bei Plugin-Wiedergaben nur Titel, Jahr, Staffel und Folge (script.trakt). Nicht als
        # Standard-ID: VideoPlayer.IMDBNumber liefert die Standard-ID (Kodi-Quelle VideoGUIInfo.cpp, VideoInfoTag.cpp).
        if data.get('year'):
            try:
                vtag.setYear(int(data['year']))
            except: pass
        # Die TMDB-ID kommt als Parameter tmdbID mit, wenn der Eintrag eine traegt (keine eigene Abfrage) —
        # gesetzt nur, wo sie sicher zum Titel gehoert: beim Film seine eigene, bei der Folge einer echten Staffel
        # die der Serie; Staffel 0 (Specials) passt nicht sicher zu TMDB, und '0' kommt als Text, nicht leer.
        sMediaType = vtag.getMediaType()
        sSeason = str(data.get('season') or '')
        if data.get('tmdb_id') and (sMediaType == 'movie' or (sMediaType == 'episode' and sSeason.isdecimal() and int(sSeason) > 0)):
            try:
                vtag.setUniqueID(str(data['tmdb_id']), 'tmdb')
            except: pass

    def _dedupeHosters(self, hosterList):
        """Doppelte Hoster-Eintraege entfernen — zentral fuer ALLE Sites, der erste Treffer gewinnt. Schluessel =
        schema-normalisierte URL + Hoster-Name + Sprache (andere Namen oder Sprachen sind keine Dubletten);
        verschiedene Links beim selben Hoster bleiben bewusst stehen: eigene Uploads, Ausweich bei einem toten.
        """
        seen = set()
        result = []
        for hoster in hosterList:
            try:
                link = hoster['link']
                # aniworld/serienstream/animetoast/burningseries: link = [url, name]
                if isinstance(link, list):
                    link = link[0] if link else ''
                if isinstance(link, str) and link.startswith('//'):
                    link = 'https:' + link
                key = (link, hoster.get('name', ''), hoster.get('languageCode', ''))
            except Exception:
                result.append(hoster)
                continue
            if not link:
                result.append(hoster)
                continue
            if key in seen:
                logger.info('-> [hoster]: doppelter Hoster verworfen: %s' % link)
                continue
            seen.add(key)
            result.append(hoster)
        return result

    def __getPriorities(self, hosterList, filter=True):
        # Hoster pruefen und sortieren (Reihenfolge: siehe sort_key unten).
        ranking = []

        # Import resolver module once (Python caches modules, re-importing in loop has no effect)
        import resolveurl as resolver_module

        for hoster in hosterList:
            # accept hoster which is marked as resolveable by sitePlugin
            if hoster.get('resolveable', False):
                ranking.append([0, hoster])
                continue

            try:
                # link kann [url, name] sein (aniworld/serienstream/animetoast/burningseries)
                link = hoster['link'][0] if isinstance(hoster['link'], list) else hoster['link']
                hmf = resolver_module.HostedMediaFile(url=link)
            except Exception as e:
                logger.error('-> [hoster]: getPriorities HostedMediaFile error: %s' % e)
                continue

            if not hmf.valid_url():
                hmf = resolver_module.HostedMediaFile(host=hoster['name'].lower(), media_id='dummy')

            resolvers = hmf.get_resolvers()
            if resolvers:
                priority = None
                for res in resolvers:
                    # prefer individual hoster priority over universal (debrid) priority
                    if not res.isUniversal():
                        priority = res._get_priority()
                        break
                    if priority is None:
                        priority = res._get_priority()
                if priority is not None:
                    ranking.append([priority, hoster])
            elif not filter:
                ranking.append([999, hoster])

        # Combined sort: Language (asc) -> Quality (desc) -> Resolver Priority (asc)
        has_language = any('languageCode' in hoster[1] for hoster in ranking)

        def sort_key(item):
            priority, hoster = item

            # 1) Language: ascending (lower code = preferred). Default 999 if no languageCode.
            lang = hoster.get('languageCode', 999) if has_language else 0

            # 2) Quality: hosters with quality info ranked higher than those without,
            #    untereinander absteigend nach Qualitaet (hoechste zuerst).
            has_qual = 'quality' in hoster
            if has_qual:
                qual_match = 0
                qual_value = -_quality_to_res(hoster['quality'])  # negativ = absteigend
            else:
                # No quality info: sort after hosters with known quality
                qual_match = 2
                qual_value = 0

            # 3) Resolver priority: ascending (lower = better)
            res_prio = priority

            return (lang, qual_match, qual_value, res_prio)

        try:
            ranking = sorted(ranking, key=sort_key)
        except Exception as e:
            logger.error('-> [hoster]: getPriorities sort error: %s' % e)

        return [hoster for _, hoster in ranking]

    def stream(self, playMode, siteName, function, url):
        self.dialog = xbmcgui.DialogProgress()
        self.dialog.create('xStream', cConfig().getLocalizedString(30138))
        self.dialog.update(5, cConfig().getLocalizedString(30139))
        # Site, Funktion und Adresse kommen aus der Plugin-Adresse — dieselbe Pruefung wie im Listen-Weg
        plugin = loadSite(siteName)
        function = siteFunction(plugin, function)
        if function is None:
            self.dialog.close()
            return
        self.dialog.update(10, cConfig().getLocalizedString(30140))
        if url:
            siteResult = self._hosterLink(function, url)  # Hoster-Eintrag der Listenansicht
        else:
            siteResult = function()
        self.dialog.update(40)
        if not siteResult:
            self.dialog.close()
            cGui().showInfo('xStream', cConfig().getLocalizedString(30141))
            return
        if not type(siteResult) is list:
            temp = [siteResult]
            siteResult = temp
        # field "name" marks hosters
        if 'name' in siteResult[0]:
            functionName = siteResult[-1]
            del siteResult[-1]
            if not siteResult:
                self.dialog.close()
                cGui().showInfo('xStream', cConfig().getLocalizedString(30142))
                return

            # Dubletten raus bevor sortiert/angezeigt wird (gilt fuer alle Sites)
            siteResult = self._dedupeHosters(siteResult)

            self.dialog.update(60, cConfig().getLocalizedString(30143))
            # Hoster-Liste immer pruefen und sortieren — im Auto-Modus lief die
            # Sortierung ohnehin immer, das Verhalten ist ueberall gleich.
            siteResult = self.__getPriorities(siteResult)
            if not siteResult:
                self.dialog.close()
                cGui().showInfo('xStream', cConfig().getLocalizedString(30144))
                return False
            self.dialog.update(90)
            # Ungekuerzt: es gibt keine Hoster-Grenze, die besten stehen nach der Sortierung oben
            if cConfig().getSetting('hosterSelect') == 'List':
                self.showHosterFolder(siteResult, siteName, functionName)
                return
            if len(siteResult) > 1:
                siteResult = self._chooseHoster(siteResult)
                if not siteResult:
                    return
            else:
                siteResult = siteResult[0]
            logger.info(siteResult['link'])
            function = getattr(plugin, functionName)
            siteResult = self._hosterLink(function, siteResult['link'])
            if not type(siteResult) is list:
                temp = [siteResult]
                siteResult = temp
        if len(siteResult) > 1:
            siteResult = self._choosePart(siteResult)
            if not siteResult:
                logger.info('-> [hoster]: no part selected')
                return
        else:
            siteResult = siteResult[0]

        self.dialog = xbmcgui.DialogProgress()
        self.dialog.create('xStream', cConfig().getLocalizedString(30145))
        self.dialog.update(95, cConfig().getLocalizedString(30146))
        # ResolveURL reicht beim LETZTEN Resolver seiner Liste die Original-Exception durch (hmf.py: log + raise):
        # ohne dieses Netz landete z.B. ein urllib HTTPError als Skriptfehler beim Nutzer. NUR hier — der Auto-Weg
        # faengt selbst ab und probiert den naechsten Hoster. Es gibt nur noch Abspielen (kein playMode 'enqueue').
        try:
            self.play(siteResult)
        except Exception as e:
            logger.error('-> [hoster]: %s: %s' % (type(e).__name__, e))
            if self.dialog:
                try:
                    self.dialog.close()
                except Exception:
                    pass
            cGui().showError('xStream', cConfig().getLocalizedString(30135), 7)

    def streamAuto(self, playMode, siteName, function):
        logger.info('-> [hoster]: auto stream initiated')
        self.dialog = xbmcgui.DialogProgress()
        self.dialog.create('xStream', cConfig().getLocalizedString(30138))
        self.dialog.update(5, cConfig().getLocalizedString(30139))
        plugin = loadSite(siteName)
        function = siteFunction(plugin, function)
        if function is None:
            self.dialog.close()
            return False
        self.dialog.update(10, cConfig().getLocalizedString(30140))
        siteResult = function()
        if not siteResult:
            self.dialog.close()
            cGui().showInfo('xStream', cConfig().getLocalizedString(30141))
            return False
        if not type(siteResult) is list:
            temp = [siteResult]
            siteResult = temp
        # field "name" marks hosters
        if 'name' in siteResult[0]:
            self.dialog.update(90, cConfig().getLocalizedString(30143))
            functionName = siteResult[-1]
            del siteResult[-1]
            # Dubletten raus bevor sortiert/abgespielt wird (gilt fuer alle Sites)
            siteResult = self._dedupeHosters(siteResult)
            if siteName.startswith('dummy'):
                hosters = siteResult
            else:
                hosters = self.__getPriorities(siteResult)
            if not hosters:
                self.dialog.close()
                cGui().showInfo('xStream', cConfig().getLocalizedString(30144))
                return False
            # Im Auto-Modus wird BEWUSST nicht gekuerzt: er probiert die Hoster der Reihe nach
            # durch, bis einer spielt — eine Begrenzung naehme ihm nur Ausweichkandidaten.
            check = False
            self.dialog.create('xStream', cConfig().getLocalizedString(30147))
            total = len(hosters)
            for count, hoster in enumerate(hosters):
                if self.dialog.iscanceled() or xbmc.Monitor().abortRequested() or check: return
                if self._attempts:
                    # Ein Hoster ist am Player durchgefallen: Kodis Fenster "Wiedergabe nicht
                    # moeglich" geht sofort zu, weil noch einer folgt; play() schliesst es vor der
                    # Uebergabe ein zweites Mal. Nach dem letzten Hoster bleibt es stehen.
                    xbmc.executebuiltin('Dialog.Close(okdialog,true)')
                percent = (count + 1) * 100 // total
                try:
                    logger.info('-> [hoster]: try hoster %s' % hoster['name'])
                    # Den vollen Text EINMAL bauen und create wie update damit fuettern: zwei Textwechsel
                    # direkt hintereinander verlor Kodi manchmal den zweiten (die Marke "geaendert" loescht
                    # es erst nach dem Zeichnen; Kodi-Quelle GUIDialogBoxBase::Process, GUIControl::DoProcess).
                    sText = cConfig().getLocalizedString(30147) + ' %s' % hoster['name']
                    self.dialog.create('xStream', sText)
                    self.dialog.update(percent, sText)
                    function = getattr(plugin, functionName)
                    siteResult = self._hosterLink(function, hoster['link'])
                    check = self.__autoEnqueue(siteResult, playMode)
                    if check:
                        return True
                except:
                    self.dialog.update(percent, cConfig().getLocalizedString(30148) % hoster['name'])
                    logger.error('-> [hoster]: playback with hoster %s failed' % hoster['name'])
            # Kein Hoster hat gespielt. Kam einer bis zum Player, steht Kodis Fenster (oben); gab es je totem Hoster
            # eine Einblendung, reicht das. Blieb alles still (jede Hosterlink-Funktion ohne Link), sagt es diese eine
            # Einblendung; Kodi zeigt danach fuer den nicht aufgeloesten Eintrag sein eigenes Fenster.
            self.dialog.close()
            if not self._attempts and not self._gemeldet:
                cGui().showInfo('xStream', cConfig().getLocalizedString(30141))
            return False

    def _chooseHoster(self, siteResult):
        dialog = xbmcgui.Dialog()
        titles = []
        for result in siteResult:
            if 'displayedName' in result:
                titles.append(str(result['displayedName']))
            else:
                titles.append(str(result['name']))
        index = dialog.select(cConfig().getLocalizedString(30149), titles)
        if index > -1:
            siteResult = siteResult[index]
            return siteResult
        else:
            logger.info('-> [hoster]: no hoster selected')
            return False

    def _choosePart(self, siteResult):
        self.dialog = xbmcgui.Dialog()
        titles = []
        for result in siteResult:
            titles.append(str(result['title']))
        index = self.dialog.select(cConfig().getLocalizedString(30150), titles)
        if index > -1:
            siteResult = siteResult[index]
            return siteResult
        else:
            return False

    def showHosterFolder(self, siteResult, siteName, functionName):
        oGui = cGui()
        total = len(siteResult)
        params = ParameterHandler()
        for hoster in siteResult:
            if 'displayedName' in hoster:
                name = hoster['displayedName']
            else:
                name = hoster['name']
            oGuiElement = cGuiElement(name, siteName, functionName)
            # Ohne Cover des Titels kein Bild: gui.createListItem setzt dann das Logo der Seite (kein "False" als Bild)
            oGuiElement.setThumbnail(params.getValue('thumb') or '')
            params.setParam('url', hoster['link'])
            params.setParam('isHoster', 'true')
            oGui.addFolder(oGuiElement, params, iTotal=total, isHoster=True)
        oGui.setEndOfDirectory()

    def __autoEnqueue(self, partList, playMode):
        # Spielt den Link, den die Hosterlink-Funktion der Site liefert (jede Site liefert genau einen); False
        # laesst streamAuto den naechsten Hoster nehmen. playMode spielt keine Rolle, es gibt nur Abspielen.
        if not partList:
            return False
        try:
            if not self.play(partList[0]):
                return False
        except:
            return False
        logger.info('-> [hoster]: autoEnqueue successful')
        return True
