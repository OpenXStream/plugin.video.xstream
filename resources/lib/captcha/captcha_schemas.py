# -*- coding: utf-8 -*-
# Python 3
#
# Gate-Muster fuer Anti-Bot-Huerden VOR einer Hoster-Seite (ein Gate, das nur zu einer Seite gehoert, bleibt in deren
# Site-File). Je Schema ein Erkenner `matches(html)` (nur am Markup, nie an einer Domainliste) und ein Raeumer `clear`;
# neue Klassen haengen an SCHEMAS. Der Dispatcher `clear_gate(url)` laedt die Seite EINMAL fuer alle Erkenner.

import re
from urllib.parse import urlparse

from resources.lib.logger import logger
from resources.lib.config import cConfig
from resources.lib.tools import infoDialog
from resources.lib.captcha.captcha_helper import captcha_ready, solve_turnstile, extract_turnstile_sitekey

# Kennzeichen einer Seite mit Cloudflare Turnstile: der Anfang der Skript-Adresse des Widgets
# (challenges.cloudflare.com/turnstile/v0/api.js, auch mit ?compat=recaptcha; Cloudflare-Turnstile-Doku). Im
# Kompatibilitaetsmodus heissen Widget-Element und Antwortfeld 'g-recaptcha' bzw. 'g-recaptcha-response' (ohne Google).
TURNSTILE_MARKER = 'challenges.cloudflare.com/turnstile'


class TurnstileFormGate:
    """Schema 1: Formular mit Cloudflare Turnstile, Freigabe per Cookie (z.B. Dropload). Das Token wird beim Dienst
    gekauft und das Formular an die Seite selbst zurueckgeschickt; das Freigabe-Cookie landet im Jar von ResolveURLs
    Net. Braucht ein Fall mehr als andere Feldwerte (fremde `action`, Freigabe ohne Cookie), ist das ein eigenes Schema.
    """
    name = 'turnstile-form'
    needs_key = True    # das Token kostet, ohne Schluessel wird die Seite nicht geladen

    @staticmethod
    def matches(htmlContent):
        return TURNSTILE_MARKER in htmlContent

    @staticmethod
    def clear(net, htmlContent, pageUrl, headers):
        sitekey = extract_turnstile_sitekey(htmlContent)
        if not sitekey:
            logger.error('Turnstile: kein Sitekey in der Hoster-Seite gefunden')
            return False

        infoDialog(cConfig().getLocalizedString(30825), icon='INFO', time=10000)
        token = solve_turnstile(sitekey, pageUrl)
        if not token:
            return False   # gemeldet hat schon solve_turnstile (Grund bzw. „Captcha nicht geloest")

        data = dict(re.findall(r'<input[^>]+type=["\']hidden["\'][^>]*name=["\']([^"\']+)["\'][^>]*value=["\']([^"\']*)["\']', htmlContent))
        # Turnstile im reCAPTCHA-Kompatibilitätsmodus füllt beide Feldnamen
        data.update({'cf-turnstile-response': token, 'g-recaptcha-response': token})
        rootUrl = urlparse(pageUrl)
        headers = dict(headers)
        headers.update({'Referer': pageUrl, 'Origin': f'{rootUrl.scheme}://{rootUrl.netloc}'})
        htmlContent = net.http_POST(pageUrl, form_data=data, headers=headers).content
        # Erfolgskontrolle gehoert zum Schema: steht der Marker danach noch da,
        # hat die Seite das Token nicht angenommen
        if TURNSTILE_MARKER in htmlContent:
            logger.error('Turnstile: Token wurde von der Hoster-Seite nicht akzeptiert')
            infoDialog(cConfig().getLocalizedString(30826), icon='ERROR', time=10000)
            return False
        logger.info('Turnstile: Hoster-Seite freigeschaltet')
        return True


# Reihenfolge = Prueffolge; das erste passende Schema raeumt
SCHEMAS = (TurnstileFormGate,)


def clear_gate(sUrl):
    """Räumt ein Gate VOR einer Hoster-Playerseite (sUrl, an der ResolveURL gescheitert ist); True, wenn eines stand
    und geräumt wurde. Entscheidend ist ResolveURLs eigenes Net: sein Cookie-Jar ist ein Klassenattribut, das
    Freigabe-Cookie gilt so im ganzen Kodi-Aufruf, und der unveränderte Resolver bekommt die Playerseite.
    """
    # Kostenschutz: solange jedes Schema den bezahlten Dienst braucht, wird ohne Schalter oder Schluessel die Seite gar
    # nicht erst geladen. Ein Schema ohne Schluesselbedarf hebt das auf, dann prueft der Dispatcher je Schema.
    if all(schema.needs_key for schema in SCHEMAS) and not captcha_ready():
        return False

    try:
        from resolveurl import common as resolverCommon
    except Exception as e:
        logger.error(f"Gate: ResolveURL nicht verfügbar: {str(e)}")
        return False

    try:
        # user_agent im Konstruktor gilt auch fuer den Resolver, und aeltere ResolveURL-Staende bauen nur so den Opener,
        # der das Freigabe-Cookie in den Jar legt. ssl_verify=False wie ResolveURLs eigene Resolver (Hoster mit
        # unvollstaendiger Kette): der Abruf geht an den Hoster, nicht ueber unseren requestHandler, ohne Geheimnisse.
        net = resolverCommon.Net(user_agent=resolverCommon.RAND_UA, ssl_verify=False)
        headers = {'User-Agent': resolverCommon.RAND_UA}
        response = net.http_GET(sUrl, headers=headers)
        htmlContent = response.content
        pageUrl = response.get_url()  # Zweitdomains leiten auf die Hauptdomain um
        for schema in SCHEMAS:
            if not schema.matches(htmlContent):
                continue
            if schema.needs_key and not captcha_ready():
                return False
            logger.info('Gate: Schema %s erkannt auf %s' % (schema.name, urlparse(pageUrl).hostname))
            return schema.clear(net, htmlContent, pageUrl, headers)
        return False
    except Exception as e:
        logger.error(f"Fehler beim Räumen des Gates: {str(e)}")
        return False
