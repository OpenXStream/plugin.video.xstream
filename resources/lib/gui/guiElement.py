# -*- coding: utf-8 -*-
# Python 3

from resources.lib.tools import cParser, cUtil
from resources.lib.config import cConfig
from resources.lib.logger import logger
from os import path

class cGuiElement:
    '''
    This class abstracts a Kodi listitem. sTitle, sSite and sFunction (called when the item is selected) are mandatory:
    given on init or set via their setters before the GuiElement is added to the Gui.
    '''
    DEFAULT_FOLDER_ICON = 'DefaultFolder.png'
    # Die Datei liegt unter resources/ (assets-Block); getAddonInfo('fanart') liefert genau den Pfad, den die
    # addon.xml angibt.
    DEFAULT_FANART = cConfig().getAddonInfo('fanart') or path.join(cConfig().getAddonInfo('path'), 'resources', 'fanart.jpg')
    MEDIA_TYPES = ['movie', 'tvshow', 'season', 'episode']

    def __init__(self, sTitle: object = '', sSite: object = None, sFunction: object = None) -> None:
        # from_dict liest zwischengespeicherte Suchergebnisse ueber get() mit Vorgabe — auch aeltere mit Feldern, die es
        # nicht mehr gibt.
        self.__sType = 'video'
        self.__sTitle = cUtil.cleanse_text(sTitle)
        self.__sDescription = ''
        self.__sThumbnail = ''
        self.__sIcon = self.DEFAULT_FOLDER_ICON
        self.__aItemValues = {}
        self.__aProperties = {}
        self.__sFanart = self.DEFAULT_FANART
        self.__sSiteName = sSite
        self.__sFunctionName = sFunction
        self._sLanguage = ''
        self._sYear = ''
        self._sQuality = ''
        self._mediaType = ''
        self._season = ''
        self._episode = ''
        self._tmdbID = ''
        self._rating = ''

    def getType(self):
        # immer 'video'; gui.py nimmt den Wert nur als Rueckfall fuer setMediaType, wenn weder _mediaType noch
        # itemValues['mediaType'] etwas sagen
        return self.__sType

    def setSiteName(self, sSiteName):
        self.__sSiteName = sSiteName

    def getSiteName(self):
        return self.__sSiteName

    def setFunction(self, sFunctionName):
        self.__sFunctionName = sFunctionName

    def getFunction(self):
        return self.__sFunctionName

    def setTitle(self, sTitle):
        self.__sTitle = cUtil.cleanse_text(sTitle)

    def getTitle(self):
        # Vorab nur auf eine Klammer pruefen, das Muster darunter verlangt die vier Ziffern — ein engerer Vorab-Check
        # (" (19") liesse Jahre vor 1900 durch, und das Jahr kaeme unten bei jedem Aufruf erneut dazu.
        if '(' in self.__sTitle:
            # Der Teil HINTER der Jahreszahl bleibt erhalten ("Ranma 1/2 (2024) 2nd Season Ger Dub": Staffel und
            # Fassung); das Jahr haengt die Funktion unten wieder an, deshalb wird es hier nur herausgeloest.
            isMatch, aYear = cParser.parse(self.__sTitle, r'(.*?)\((\d{4})\)(.*)')
            if isMatch:
                self.__sTitle = (aYear[0][0].strip() + ' ' + aYear[0][2].strip()).strip()
                # Das Jahr aus dem Titel zaehlt nur, solange keines gesetzt ist: unten haengt die Funktion _sYear
                # wieder an, ein bereits gesetztes Jahr (etwa von der Seite) bliebe sonst nicht stehen.
                if not self._sYear:
                    self.setYear(aYear[0][1])
        if '*19' in self.__sTitle or '*20' in self.__sTitle:
            isMatch, aYear = cParser.parse(self.__sTitle, r'(.*?)\*(\d{4})\*')
            if isMatch:
                self.__sTitle = aYear[0][0]
                if not self._sYear:
                    self.setYear(aYear[0][1])
        if '*english*' in self.__sTitle.lower():
            isMatch, aLang = cParser.parse(self.__sTitle, r'(.*?)\*(.*?)\*')
            if isMatch:
                self.__sTitle = aLang[0][0]
                self.setLanguage('EN')
        if '*deutsch*' in self.__sTitle.lower():
            isMatch, aLang = cParser.parse(self.__sTitle, r'(.*?)\*(.*?)\*')
            if isMatch:
                self.__sTitle = aLang[0][0]
                self.setLanguage('DE')
        if 'English:' in self.__sTitle:
            self.__sTitle = self.__sTitle.replace('English:', '')
            self.setLanguage('EN')
        if 'Deutsch:' in self.__sTitle:
            self.__sTitle = self.__sTitle.replace('Deutsch:', '')
            self.setLanguage('DE')
        if '(omu)' in self.__sTitle.lower() or '*OmU*' in self.__sTitle:
            self.__sTitle = self.__sTitle.replace('(OmU) ', '')
            self.__sTitle = self.__sTitle.replace('(Omu) ', '')
            self.setLanguage('OmU')

        if self._sYear: self.__sTitle = self.__sTitle.strip() + ' (' + self._sYear + ')'
        return self.__sTitle.strip()

    def setMediaType(self, mediaType):
        '''Set mediatype for GuiElement: 'movie'/'tvshow'/'season'/'episode'.'''
        mediaType = mediaType.lower()
        if mediaType in self.MEDIA_TYPES:
            self._mediaType = mediaType
        else:
            logger.error('Unknown MediaType given for %s' % self.getTitle())

    def setSeason(self, season):
        self._season = season
        self.__aItemValues['season'] = str(season)

    def setEpisode(self, episode):
        self._episode = episode
        self.__aItemValues['episode'] = str(episode)

    def setTVShowTitle(self, tvShowTitle):
        self.__aItemValues['TVShowTitle'] = str(tvShowTitle)

    def setYear(self, year):
        try:
            year = int(year)
        except:
            logger.error('Year given for %s seems not to be a valid number' % self.getTitle())
            return False
        if len(str(year)) != 4:
            logger.error('Year given for %s has %s digits, required 4 digits' % (self.getTitle(), len(str(year))))
            return False
        if year > 0:
            self._sYear = str(year)
            self.__aItemValues['year'] = year
            return True
        else:
            logger.error('Year given for %s must be greater than 0' % self.getTitle())
            return False

    def setQuality(self, quality):
        # Die Plakette, wie die Seite sie schreibt („HDTV“, „HD/MD“, „CAM/MD“, „SD“): nichts umschreiben, nichts
        # weglassen — die Angabe gehoert der Seite (ein HDTV ist kein HD, ein CAM bleibt sichtbar).
        self._sQuality = quality.strip() if isinstance(quality, str) else ''

    def setDescription(self, sDescription):
        sDescription = cUtil.cleanse_description(sDescription)
        self.__sDescription = sDescription
        self.__aItemValues['plot'] = sDescription

    def getDescription(self):
        if 'plot' not in self.__aItemValues:
            return self.__sDescription
        else:
            return self.__aItemValues['plot']

    def setThumbnail(self, sThumbnail):
        self.__sThumbnail = sThumbnail
        try:
            if sThumbnail.startswith('http'):
                self.__sFanart = sThumbnail
        except:
            pass
    def getThumbnail(self):
        return self.__sThumbnail

    def setIcon(self, sIcon):
        self.__sIcon = sIcon

    def getIcon(self):
        return self.__sIcon

    def setFanart(self, sFanart):
        self.__sFanart = sFanart

    def getFanart(self):
        return self.__sFanart

    def addItemValue(self, sItemKey, sItemValue):
        self.__aItemValues[sItemKey] = sItemValue

    def setItemValues(self, aValueList):
        self.__aItemValues = aValueList

    def getItemValues(self):
        self.__aItemValues['title'] = self.getTitle()
        if self.getDescription():
            self.__aItemValues['plot'] = self.getDescription()
        for sPropertyKey in self.__aProperties.keys():
            self.__aItemValues[sPropertyKey] = self.__aProperties[sPropertyKey]
        return self.__aItemValues

    def getItemProperties(self):
        for sItemValueKey in self.__aItemValues.keys():
            if not self.__aItemValues[sItemValueKey] == '':
                try:
                    self.__aProperties[sItemValueKey] = str(self.__aItemValues[sItemValueKey])
                except:
                    pass
        return self.__aProperties

    def setLanguage(self, sLang):
        self._sLanguage = str(sLang)

    def to_dict(self):
        """Serialize this GuiElement to a plain dict for caching."""
        return {
            'sType': self.__sType,
            'sTitle': self.__sTitle,
            'sDescription': self.__sDescription,
            'sThumbnail': self.__sThumbnail,
            'sIcon': self.__sIcon,
            'aItemValues': self.__aItemValues,
            'aProperties': self.__aProperties,
            'sFanart': self.__sFanart,
            'sSiteName': self.__sSiteName,
            'sFunctionName': self.__sFunctionName,
            'sLanguage': self._sLanguage,
            'sYear': self._sYear,
            'sQuality': self._sQuality,
            'mediaType': self._mediaType,
            'season': self._season,
            'episode': self._episode,
            'tmdbID': self._tmdbID,
            'rating': self._rating,
        }

    @classmethod
    def from_dict(cls, data):
        """Reconstruct a GuiElement from a cached dict."""
        obj = cls()
        obj.__sType = data.get('sType', 'video')
        obj.__sTitle = data.get('sTitle', '')
        obj.__sDescription = data.get('sDescription', '')
        obj.__sThumbnail = data.get('sThumbnail', '')
        obj.__sIcon = data.get('sIcon', cls.DEFAULT_FOLDER_ICON)
        obj.__aItemValues = data.get('aItemValues', {})
        obj.__aProperties = data.get('aProperties', {})
        obj.__sFanart = data.get('sFanart', cls.DEFAULT_FANART)
        obj.__sSiteName = data.get('sSiteName', None)
        obj.__sFunctionName = data.get('sFunctionName', None)
        obj._sLanguage = data.get('sLanguage', '')
        obj._sYear = data.get('sYear', '')
        obj._sQuality = data.get('sQuality', '')
        obj._mediaType = data.get('mediaType', '')
        obj._season = data.get('season', '')
        obj._episode = data.get('episode', '')
        obj._tmdbID = data.get('tmdbID', '')
        obj._rating = data.get('rating', '')
        return obj
