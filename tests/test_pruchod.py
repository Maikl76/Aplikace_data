"""
Průchod aplikací po odkazech: každá role projde (jen čtením) stránky, na které se dá
doklikat z úvodní stránky. Žádná nesmí skončit chybou serveru, neexistující stránkou
ani „Odepřeno“ – odkaz, který účet nesmí otevřít, se mu nemá vůbec nabízet.

Jeden test tak hlídá celou třídu vad (rozbitá stránka, mrtvý odkaz, slepá ulička pro
roli s menším oprávněním) na ukázkových datech.
"""

import html
import re
from collections import defaultdict, deque
from urllib.parse import urljoin, urlsplit

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import Resolver404, resolve

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements.models import TestSession
from apps.reports import services as report_services

HREF = re.compile(r'''(?:href|hx-get)\s*=\s*(?:"([^"]*)"|'([^']*)')''', re.I)
SKIP = re.compile(r"^(mailto:|tel:|javascript:|data:|#)|/ucet/odhlaseni|/static/|/media/|/admin/", re.I)
PER_VIEW = 2          # adres jednoho pohledu (karta sportovce, testovací den…) stačí pár
LIMIT = 220           # stránek na roli


def _view(path: str) -> str:
    try:
        return resolve(path).view_name or path
    except Resolver404:
        return path


def _crawl(user) -> list[tuple]:
    """(adresa, stav, odkud) pro stránky dosažitelné po odkazech z úvodní stránky."""
    client = Client(raise_request_exception=False)
    client.force_login(user)
    queue, seen, per_view, rows = deque([("/", "")]), {"/"}, defaultdict(int), []
    while queue and len(rows) < LIMIT:
        url, referrer = queue.popleft()
        response = client.get(url)
        rows.append((url, response.status_code, referrer))
        targets = []
        if response.status_code in (301, 302):
            targets = [response["Location"]]
        elif response.status_code == 200 and "text/html" in response.get("Content-Type", ""):
            if hasattr(response, "streaming_content"):
                continue
            targets = [html.unescape(m.group(1) if m.group(1) is not None else m.group(2)).strip()
                       for m in HREF.finditer(response.content.decode("utf-8", "replace"))]
        for raw in targets:
            if not raw or SKIP.search(raw):
                continue
            parts = urlsplit(urljoin(url, raw))
            if parts.netloc not in ("", "testserver"):
                continue
            target = parts.path + ("?" + parts.query if parts.query else "")
            key = _view(parts.path)
            if target in seen or per_view[key] >= PER_VIEW:
                continue
            per_view[key] += 1
            seen.add(target)
            queue.append((target, url))
    return rows


@pytest.fixture
def pracoviste(db, settings):
    """Ukázková data se zprávami a účty všech rolí laboratoře se šablonou oprávnění role."""
    settings.DEBUG = False
    # s klíčem jde ukládat jména a je otevřený formulář objednávek – jako v provozu
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_demo", subjects=4, sessions=2, seed=3, admin_password="test-heslo-123",
                 verbosity=0)
    org = Organization.objects.first()
    admin = User.objects.filter(organization=org, role=Role.ADMIN).first()
    for session in TestSession.objects.order_by("pk")[:2]:      # koncept i vydaná zpráva
        report = report_services.build_draft(session, user=admin)
        if session.pk % 2:
            report_services.release(report, user=admin)
    users = {"správce": admin}
    for name, role in (("laborant", Role.LAB), ("metodik", Role.METHODOLOGIST),
                       ("výzkumník", Role.RESEARCHER)):
        user = User.objects.create(username=f"pruchod-{role}", organization=org, role=role)
        profile = access.initial_for(user)
        access.apply_preset(profile, role)
        profile.configured, profile.all_sports = True, True
        profile.save()
        access.forget(user)
        users[name] = user
    for name, role in (("trenér", Role.COACH), ("sportovec", Role.ATHLETE)):
        user = User.objects.filter(organization=org, role=role).first()
        if user is not None:
            users[name] = user
    return users


def test_zadna_stranka_nekonci_chybou_ani_odeprenim(pracoviste):
    problems, visited = [], {}
    for name, user in pracoviste.items():
        rows = _crawl(user)
        visited[name] = len(rows)
        problems += [f"{name}: {status} {url}  (odkaz na stránce {referrer or 'úvod'})"
                     for url, status, referrer in rows if status >= 400]
    assert not problems, "\n".join(problems)
    # průchod opravdu něco prošel (ne jen přihlašovací stránku)
    assert visited["správce"] > 60 and visited["laborant"] > 40 and visited["metodik"] > 40, visited
    assert all(count > 3 for count in visited.values()), visited


def test_klient_ma_vlastni_napovedu_bez_odkazu_do_laboratore(pracoviste):
    """Sportovec a trenér nedostanou návod laboratoře; jejich nápověda odkazuje jen do portálu."""
    from apps.core.middleware import PORTAL_PREFIXES

    assert {"sportovec", "trenér"} <= set(pracoviste)
    for name in ("sportovec", "trenér"):
        user = pracoviste[name]
        client = Client()
        client.force_login(user)
        page = client.get("/o-aplikaci/").content.decode()
        assert ">Nápověda</h1>" in page, name
        assert "Jak číst výsledky" in page and "Účet a přihlášení" in page, name
        assert "Rychlý start" not in page and "Spuštění a technika" not in page, name
        main = page.split("<main", 1)[1]
        links = [html.unescape(m.group(1) if m.group(1) is not None else m.group(2)).strip()
                 for m in HREF.finditer(main)]
        local = [link for link in links if link and not SKIP.search(link) and not link.startswith("?")]
        assert local, name
        for link in local:
            assert urlsplit(link).path.startswith(PORTAL_PREFIXES[user.role]), \
                f"{name}: odkaz {link} vede mimo portál"
    # trenér nemá v nápovědě věci sportovce a naopak
    assert "Portál trenéra" in page and "Sdílení s trenérem" not in page
