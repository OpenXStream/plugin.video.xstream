# -*- coding: utf-8 -*-
# Python 3
#
#Heptamer
#
# Captcha Helper: Schluessel und Bereitschaft (captcha_key, captcha_ready), solve_* samt Meldung beim Scheitern und
# die Sitekey-Extraktoren. Gate-Muster fuer Hoster in captcha_schemas.py, lokale Loeser (Altcha, HostAdmin) in
# local/, die Dienst-Anbindung in captcha_solver.py; Site-eigene Gates bleiben im Site-File.

from resources.lib.logger import logger
from resources.lib.config import cConfig
from resources.lib.tools import infoDialog, keyRejected
from resources.lib.handler.requestHandler import _markErrorShown
from resources.lib.captcha.captcha_solver import CaptchaSolver, CaptchaKeyError, KEY_ERRORS

# Hat 2Captcha den Schluessel in DIESEM Aufruf schon abgelehnt, fragt kein weiterer Hoster desselben Klicks den Dienst
# (wie tmdb/api.py _ownKeyRejected): sonst fragte im Auto-Modus jeder BurningSeries-Hoster neu an, und viele Anfragen
# mit falschem Schluessel fuehren zu IP_BANNED. Der naechste Klick (frischer Interpreter) fragt wieder.
_bKeyRejected = False


def captcha_key():
    """Der hinterlegte 2Captcha-Schluessel ohne Leerzeichen am Rand, wie der eigene TMDB-Schluessel (tmdb/api.py): ein
    Schluessel aus lauter Leerzeichen zaehlt so als keiner, BurningSeries schaltet sich ab und keine Anfrage geht raus.
    """
    return (cConfig().getSetting('2captcha.pass') or '').strip()


def captcha_ready():
    """Prueft, ob ueberhaupt geloest werden darf: Schalter im Captcha-Reiter an, Schluessel hinterlegt und in diesem
    Aufruf nicht schon abgelehnt (_bKeyRejected). Sonst bricht der Aufrufer still ab und zeigt seine gewohnte
    Meldung, ohne Seite und Dialog; der Grund steht im Log.
    """
    if cConfig().getSetting('captcha.enabled', 'true') != 'true':
        logger.info('Captcha: Dienst ist in den Einstellungen abgeschaltet')
        return False
    if not captcha_key():
        logger.info('Captcha: kein 2Captcha-Schluessel hinterlegt')
        return False
    if _bKeyRejected:
        logger.info('Captcha: 2Captcha hat den Schluessel in diesem Aufruf schon abgelehnt')
        return False
    return True


def _solved(fSolve, sName):
    """Loesung holen und ein Scheitern einmal melden, fuer alle Aufrufer gleich: abgelehnter Schluessel oder Konto mit
    Grund (tools.keyRejected, danach fragt in diesem Aufruf niemand mehr an), sonst „Captcha nicht geloest" (30826).
    Danach gilt der Fehler als gemeldet, die Hoster-Meldung 30134/30135 desselben Klicks entfaellt (cGui.showError).
    """
    global _bKeyRejected
    try:
        sToken = fSolve()
    except CaptchaKeyError as e:
        logger.error(f"2Captcha lehnt Schluessel oder Konto ab: {e}")
        _bKeyRejected = True
        keyRejected('2Captcha', KEY_ERRORS[str(e)])
        _markErrorShown()
        return None
    except Exception as e:
        logger.error(f"Fehler beim Lösen des {sName}: {str(e)}")
        sToken = None
    if not sToken:
        infoDialog(cConfig().getLocalizedString(30826), icon='ERROR', time=10000)
        _markErrorShown()
    return sToken


def solve_recaptcha(site_key, page_url, provider=None):
    """Hilfsfunktion zum Lösen von reCAPTCHAs (site_key der Seite page_url) -> Lösungstoken; provider ist optional
    (nur '2captcha').
    """
    if not captcha_ready():
        return None

    # Der Dienst steht fest (keine Einstellung dafuer), die Dienst-Weiche steht in captcha_solver.py.
    if provider is None:
        provider = '2captcha'

    if provider != '2captcha':
        logger.error(f"Unbekannter Captcha-Provider '{provider}'")
        return None

    api_key = captcha_key()

    timeout = int(cConfig().getSetting('captcha.timeout', '120'))

    solver = CaptchaSolver(api_key=api_key, provider=provider, timeout=timeout)
    return _solved(lambda: solver.solve_recaptcha_v2(site_key, page_url), 'reCAPTCHAs')


def solve_turnstile(site_key, page_url, provider=None):
    """Hilfsfunktion zum Lösen von Cloudflare Turnstile (site_key der Seite page_url) -> Lösungstoken; provider ist
    optional (nur '2captcha').
    """
    if not captcha_ready():
        return None

    # Aktuell gibt es nur einen Dienst, er steht fest (siehe solve_recaptcha)
    if provider is None:
        provider = '2captcha'

    if provider != '2captcha':
        logger.error(f"Captcha-Provider '{provider}' unterstützt kein Turnstile")
        return None

    api_key = captcha_key()

    timeout = int(cConfig().getSetting('captcha.timeout', '120'))

    solver = CaptchaSolver(api_key=api_key, provider=provider, timeout=timeout)
    return _solved(lambda: solver.solve_turnstile(site_key, page_url), 'Turnstile')


def extract_turnstile_sitekey(html_content):
    """Extrahiert den Turnstile Site-Key aus dem HTML-Inhalt der Webseite, sonst None."""
    from resources.lib.tools import cParser

    # Im Kompatibilitätsmodus trägt das Widget die reCAPTCHA-Klasse, deshalb
    # entscheidet der Turnstile-Marker der Seite und nicht die Klasse
    isMatch, site_key = cParser.parseSingleResult(html_content, r'data-sitekey=["\']([^"\']+)')
    return site_key if isMatch else None


def extract_recaptcha_sitekey(html_content):
    """Extrahiert den reCAPTCHA Site-Key aus dem HTML-Inhalt der Webseite, sonst None."""
    from resources.lib.tools import cParser

    patterns = [
        r"series\.init\s*\(\s*\d+\s*,\s*\d+\s*,\s*'([^']+)'\s*\)\s*;",  # BurningSeries-Muster
        r'data-sitekey="([^"]+)"',  # Standard reCAPTCHA-Muster
        r"grecaptcha.execute\s*\(\s*'([^']+)'"  # Unsichtbares reCAPTCHA
    ]

    for pattern in patterns:
        isMatch, site_key = cParser.parseSingleResult(html_content, pattern)
        if isMatch:
            return site_key

    return None