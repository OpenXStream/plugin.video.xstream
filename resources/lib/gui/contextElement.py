# -*- coding: utf-8 -*-
# Python 3


class cContextElement:
    # Nur noch der Titeltraeger fuer die festen Kontextmenue-Eintraege in gui.__createContextMenu (Trailer, TMDB Info,
    # Hoster waehlen, Weitere Quellen); Site-eigene Kontextelemente gibt es nicht.
    def __init__(self):
        self.__sTitle = ''

    def setTitle(self, sTitle):
        self.__sTitle = sTitle

    def getTitle(self):
        return self.__sTitle
