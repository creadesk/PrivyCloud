import json
import os
import shlex

from django import forms
from django.db import transaction
from django.db.models import Prefetch
from django.utils.translation import gettext_lazy as _
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.utils import timezone
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_GET
from django.views.decorators.cache import never_cache

from .models import ProvisionedApp, RemoteHost, AppDefinition, AppEnvVarPerApp, AppImageTag, AppVolumePerApp, \
    ConfigPatch
from .forms import DeployForm, DeployFormAdmin
from .strategies import LeastLoadStrategy
from .tasks import deploy_app_task, delete_container_task, update_app_task, _gen_x25519_keypair, _b32_encode, \
    _ssh_client, _run_cmd
from core.settings import PLATFORM_NAME, USER_RATELIMIT_PER_HOUR, STRING_TO_ADMIN_PATH
from django_smart_ratelimit import rate_limit
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseNotAllowed, HttpResponseNotFound, HttpResponseServerError, \
    HttpResponseBadRequest, Http404
from django.contrib import messages
from django.http import HttpResponse, HttpResponseForbidden
import re
from typing import Tuple, Dict, List



def _check_user_limits(user, requested_duration, request):
    # Skip check für superuser
    if request.user.is_superuser:
        return True
    """
    Prüft:
    1. Max. gleichzeitige Apps
    2. Max. gesamt Stunden pro Tag
    3. Max. Dauer pro einzelne Bereitstellung
    """

    requested_duration_dt = requested_duration

    # 1) gleichzeitige Apps
    active_apps = ProvisionedApp.objects.filter(user=user, status='active')
    if active_apps.count() >= user.deployment_limit.max_concurrent_apps:
        return False

    # 2) gesamt Stunden pro Tag (heute)
    today = timezone.now().date()
    today_total = 0
    for p in active_apps:
        if p.expires_at and p.expires_at.date() == today:
            today_total += (p.expires_at - timezone.now()).total_seconds() / 3600

    # add requested
    if requested_duration is not None:
        today_total += requested_duration_dt.total_seconds() / 3600

    if today_total > user.deployment_limit.max_total_hours_per_day:
        return False

    # 3) max Dauer pro Bereitstellung
    max_dur = user.deployment_limit.max_duration
    if max_dur and requested_duration_dt and requested_duration_dt > max_dur:
        return False

    return True


@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def select_app(request):
  # ──────────────────────── Formular‑Klasse bestimmen ─────────────────────
  FormCls = DeployFormAdmin if request.user.is_superuser else DeployForm

  if request.method == 'POST':

      form = FormCls(request.POST)

      if form.is_valid():

          # 1) Daten aus dem Formular holen
          app_def = form.cleaned_data['app']
          duration = form.cleaned_data['duration']  # timedelta oder None

          # 2) Limits prüfen
          if not _check_user_limits(request.user, duration, request):
              # Rückmeldung an den User
              return render(request, 'paas/select_app.html', {
                  'error': _('Ihre Limits wurden überschritten.'),
                  'form': form,
              })

          # Neue Form‑Instanz mit der ausgewählten App initialisieren
          # (so bleibt die Auswahl sichtbar)
          init_form = FormCls(initial={'app': app_def})

          return render(request, 'paas/deploy_app.html', {
              'form': init_form,
              "PLATFORM_NAME": PLATFORM_NAME,
              'tor_auth_type': app_def.tor_auth_type,
          })
      else:
          return render(request, 'paas/select_app.html', {
              'form': form,
              "PLATFORM_NAME": PLATFORM_NAME,
          })
  else:
    form = FormCls()

  return render(request, 'paas/select_app.html', {
      'form': form,
      "PLATFORM_NAME": PLATFORM_NAME,
  })

def should_skip_ratelimit(request):
    result = (
        request.user.is_authenticated
        and request.user.is_superuser
    )

    print(
        f"SKIP_IF method={request.method} "
        f"path={request.path} "
        f"user={request.user.pk} "
        f"superuser={request.user.is_superuser} "
        f"result={result}"
    )
    return result

@login_required
#@rate_limit(key="user", rate=f"{USER_RATELIMIT_PER_HOUR}/h", skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
#@rate_limit(key="user", rate=f"{USER_RATELIMIT_PER_HOUR}/h", skip_if=should_skip_ratelimit)
@rate_limit(key="user", rate=f"{USER_RATELIMIT_PER_HOUR}/h",) #skip_if führt bei Fehler zu Doppelausführung der view, daher hier rausgenommen, wahrsch. Bug in django_smart_ratelimit/decorator.py
def deploy_app(request):
    # ──────────────────────── Formular‑Klasse bestimmen ─────────────────────
    FormCls = DeployFormAdmin if request.user.is_superuser else DeployForm

    if request.method == 'GET':
        form = FormCls()
        return render(request, 'paas/select_app.html', {
            'form': form,
            "PLATFORM_NAME": PLATFORM_NAME,
        })

    """
    Deploy‑View mit sauberer Aufteilung in Helfer‑Funktionen.
    """
    if request.method == 'POST':

        do_it = 'doIT' in request.POST
        form = FormCls(request.POST)

        if not form.is_valid():
            print("FORM ERRORS:", form.errors)

            return render(request, 'paas/select_app.html', {
                'form': form,
                'PLATFORM_NAME': PLATFORM_NAME,
            })

        if not do_it:

            # Vorschau erzeugen
            app_def = form.cleaned_data['app']
            duration = form.cleaned_data['duration']
            target_host = form.cleaned_data.get('target_host')

            app_env_vars = AppEnvVarPerApp.objects.filter(
                app=app_def,
                editable=True
            )

            tags_qs = app_def.image_tags.all().order_by('-tag')
            full_images = [
                app_def.full_docker_image(tag)
                for tag in tags_qs
            ]

            context = {
                'app_selected': app_def,
                'duration_selected': request.POST.get('duration'),
                'target_host_selected': target_host,
                'app_description': app_def.description,
                'readonly': True,
                'app_env_vars': app_env_vars,
                'images': full_images,
                'tor_auth_type': app_def.tor_auth_type,
                'PLATFORM_NAME': PLATFORM_NAME,
            }

            return render(request, 'paas/deploy_app.html', context)

        else:

            print("FORM VALID!")
            print("CLEANED DATA:", form.cleaned_data)

            return _handle_deploy(request, form)




# ----------------------------------------------------------------------
# Helper‑Funktionen für deploy_app
# ----------------------------------------------------------------------
def _handle_deploy(request, form):

    # Das ausgewählte Image holen
    selected_image = request.POST.get('image_choice')

    app_def = form.cleaned_data['app']

    # Super‑User‑Only‑Check
    if app_def.super_user_only and not request.user.is_superuser:
        raise PermissionDenied(
            "Du hast keine Berechtigung, diese App zu starten."
        )

    # Alle gültigen Image‑Strings der App erzeugen
    valid_images = {
        app_def.full_docker_image(tag)
        for tag in app_def.image_tags.all()
    }

    # 4. Prüfen, ob das ausgewählte Image gültig ist
    if selected_image not in valid_images:
        return render_deploy(
            request,
            error=("Das ausgewählte Docker‑Image ist nicht gültig."),
            app_def=app_def,
        )

    # --- alles OK mit der image Auswahl--------------------------------------------------

    duration = form.cleaned_data['duration']

    target_host = form.cleaned_data.get('target_host')

    # ---------- Host‑Restriktion prüfen --------------------
    if target_host and target_host.nur_superuser and not request.user.is_superuser:
        # Normal‑Users dürfen diesen Host NICHT auswählen.
        # Wir geben eine klare Fehlermeldung zurück – keine neue Provision wird angelegt.
        return render_deploy(
            request,
            error=("Der ausgewählte Host ist ausschließlich für Super-Users "
                   "reserviert. Bitte wähle einen anderen Host."),
            app_def=app_def,
        )

    # 1) Editierbare Environment‑Variablen extrahieren
    env_vars = {
        k[4:]: v  # key beginnt mit „env_“
        for k, v in request.POST.items()
        if k.startswith('env_')
    }

    # 1.1) Nicht‑editierbare Umgebungsvariablen ergänzen
    non_editable_qs = AppEnvVarPerApp.objects.filter(app=app_def, editable=False)

    for var in non_editable_qs:
        # Falls die Variable bereits als editierbar vorkommt, behalten wir
        # den editierbaren Wert (setdefault tut genau das)
        env_vars.setdefault(var.key, var.value)

    # 2) Validierung der Env‑Variablen
    errors = _validate_env_vars(app_def, env_vars)
    if errors:
        return render_deploy(
            request, error=' '.join(errors), app_def=app_def
        )


    # 3) Zielhost wählen (Wahlfreiheit für superuser + entsprechende Auswahlstrategie (strategies.py) für normale user)
    #host = target_host if request.user.is_superuser else RemoteHost.objects.first()
    if request.user.is_superuser:
        host = target_host  # Super‑User wählt aus der UI
    else:
        # Normal‑User – Strategie
        strategy = LeastLoadStrategy()  # ggf. RoundRobinStrategy()
        host = strategy.select_target(request, request.user,
                                      RemoteHost.objects.all())

    # 4) Limits prüfen
    if not _check_user_limits(request.user, duration, request):
        # Rückmeldung an den User
        return render_deploy(
            request, error=' '.join("Ihre Limits wurden überschritten."), app_def=app_def
        )

    # 5) expires_at berechnen
    expires_at = None
    print('duration:')
    print(duration)
    if duration is not None:
        duration_delta = duration
        expires_at = timezone.now() + duration_delta
    else:
        expires_at = None

    # 6) Authentisierung
    #tor_auth_type = request.POST.get('tor_auth_type', 'none')
    tor_auth_type = app_def.tor_auth_type
    tor_auth_value = None

    tor_pub_b32 = None
    tor_priv_b32 = None
    if tor_auth_type == "cert":
        priv_bytes, pub_bytes = _gen_x25519_keypair()
        tor_priv_b32 = _b32_encode(priv_bytes)
        tor_pub_b32 = _b32_encode(pub_bytes)
        # Der private Key wird nicht in die DB geschrieben – nur im Kontext weitergegeben

    # 7) Provision‑Objekt erzeugen
    print(request.user)
    print(app_def)
    print(host)
    print(expires_at)
    provision = ProvisionedApp.objects.create(
        user=request.user,
        app=app_def,
        host=host,
        expires_at=expires_at,
        status='pending',
    )

    # 8) Deploy‑Task starten
    deploy_app_task(provision.id, selected_image, env_vars, tor_auth_type=tor_auth_type, tor_pub_key=tor_pub_b32,)
    provision.refresh_from_db()

    # 9) Erfolgspage
    return render(request, 'paas/deploy_success.html', {
        'provision': provision,
        'app_env_vars': env_vars,
        "PLATFORM_NAME": PLATFORM_NAME,
        'tor_private_key': tor_priv_b32,
    })

def _validate_env_vars(app, env_vars):
    """
    Prüft die übergebenen Env‑Variablen gegen die DB‑Definitionen.
    Gibt eine Liste von Fehlermeldungen zurück.
    """
    qs = AppEnvVarPerApp.objects.filter(app=app)
    defined_keys = set(qs.values_list('key', flat=True))
    required_keys = set(qs.filter(optional=False).values_list('key', flat=True))

    errors = []

    # a) Undefinierte Variablen
    for key in env_vars.keys() - defined_keys:
        errors.append(f"Undefinierte Umgebungsvariable '{key}'.")

    # b) Fehlende erforderliche Variablen
    for key in required_keys - env_vars.keys():
        errors.append(f"Erforderliche Umgebungsvariable '{key}' fehlt.")

    # c) Leere Werte für erforderliche Variablen
    for key in required_keys & env_vars.keys():
        if not env_vars[key].strip():
            errors.append(f"Erforderliche Umgebungsvariable '{key}' ist leer.")

    return errors

def render_deploy(request, error=None, app_def=None):
    """Render‑Wrapper für die Deploy‑Template‑Seite."""
    context = {
        'readonly': True,
        'app_env_vars': AppEnvVarPerApp.objects.filter(app=app_def) if app_def else [],
        "PLATFORM_NAME": PLATFORM_NAME,
    }
    if error:
        context['error'] = error
    return render(request, 'paas/deploy_app.html', context)



@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def deploy_success(request, pk):
  provision = ProvisionedApp.objects.get(pk=pk, user=request.user)
  # Der Task hat eventuell ein Attribut `._tor_private_key` angehängt.
  private_key = getattr(provision, "_tor_private_key", None)
  return render(request, 'paas/deploy_success.html', {
      'provision': provision,
      "PLATFORM_NAME": PLATFORM_NAME,
      'private_key': private_key,  # None, falls keine Zertifikat‑Auth
  })

@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def my_apps(request):
  """
  Zeigt die Apps des Benutzers an. Vor dem Rendern wird für jede
  ProvisionedApp der aktuelle Container‑Status abgefragt und in die
  Datenbank geschrieben, sodass die Vorlage immer den aktuellen Zustand
  anzeigt. Außerdem wird die Liste der für jede Provision verfügbaren
  Images aufgebaut, damit die Front‑End‑Tabelle diese direkt ausgeben kann.
  """
  if request.user.is_authenticated and request.user.is_superuser:
    # Super User sieht alle provisions
    provisions = ProvisionedApp.objects.all().order_by('-started_at')
  else:
    # Normale User sehen nur die eigenen
    provisions = ProvisionedApp.objects.filter(user=request.user).order_by('-started_at')

  # Status aktualisieren
  for p in provisions:
      p.refresh_status()
      # Nur dann speichern, wenn sich etwas geändert hat
      p.save(update_fields=['status'])

      # ------------------------------------------------------------------
      # Berechne die verfügbaren Images: <registry>/<user>/<imagename>:<tag>
      # ------------------------------------------------------------------
      # 1. Docker‑Image ohne Tag (z.B. „docker.io/louislam/uptime-kuma“)
      base_img = p.app.docker_image
      # 2. Alle Tags der App durchlaufen
      tags = p.app.image_tags.all()
      # 3. Für jeden Tag einen vollständigen Image‑String erzeugen
      p.available_images = [
          f"{base_img}:{t.tag}"
          for t in tags
      ]
      print(p.status)

  return render(request, 'paas/my_apps.html', {
      'provisions': provisions,
      "PLATFORM_NAME": PLATFORM_NAME,
      "STRING_TO_ADMIN_PATH": STRING_TO_ADMIN_PATH,
  })

@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def delete_app(request, pk):
    """
    2‑Schritt‑Delete: Erstes POST → Bestätigungsseite, zweites POST → Löschen
    """
    provision = get_object_or_404(ProvisionedApp, pk=pk, user=request.user)
    provisions = ProvisionedApp.objects.filter(user=request.user).order_by('-started_at')

    print(provision.status)

    # App darf nur laufen oder gelöscht werden
    if provision.status not in ('running', 'deleting', 'stopped', 'stopping', 'error', 'restarting', 'pending'):
        # Nicht‑zulässige App – einfach weiterleiten
        return render(request, 'paas/my_apps.html', {
            'provisions': provisions,
            "PLATFORM_NAME": PLATFORM_NAME,
        })

    # ---------- 1. Schritt – Bestätigungsseite ----------
    if request.method == 'POST' and 'confirmed' not in request.POST:
        # Der erste POST (ohne Flag) bedeutet: Zeige Bestätigungsseite
        return render(request, 'paas/confirm_delete_app.html',{
            'provision': provision,
            "PLATFORM_NAME": PLATFORM_NAME,
        })

    # ---------- 2. Schritt – Löschen ----------
    if request.method == 'POST' and 'confirmed' in request.POST:
        # Sicherheits‑Check: der Benutzer muss wieder die App besitzen
        if provision.status not in ('running', 'deleting', 'stopped', 'stopping', 'error', 'restarting', 'pending'):
            return render(request, 'paas/my_apps.html', {
                'provisions': provisions,
                "PLATFORM_NAME": PLATFORM_NAME,
            })

        provision.status = 'deleting'
        provision.save()

        # Synchron‑Delete
        delete_container_task(provision.id)

        # Nach erfolgreichem Löschen Weiterleitung
        return render(request, 'paas/my_apps.html', {
            'provisions': provisions,
            "PLATFORM_NAME": PLATFORM_NAME,
        })

    # Für jede andere Methode (z.B. GET) leiten wir einfach weiter
    return render(request, 'paas/my_apps.html', {
        'provisions': provisions,
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def stop_app(request, pk):
    provision = get_object_or_404(
        ProvisionedApp,
        pk=pk,
        user=request.user
    )

    if request.method == 'POST':

        allowed_statuses = (
            'running',
            'deleting',
            'stopped',
            'error',
            'restarting',
            'pending',
        )

        if provision.status not in allowed_statuses:
            return redirect("paas_my_apps")

        # Status zunächst auf stopping setzen
        provision.status = 'stopping'
        provision.save(update_fields=['status'])

        # Container stoppen
        success = provision.stop_container()

        # Endgültigen Status speichern
        if success:
            provision.status = 'stopped'
        else:
            provision.status = 'error'

        provision.save(update_fields=['status'])

    return redirect("paas_my_apps")


@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def start_app(request, pk):
    provision = get_object_or_404(ProvisionedApp, pk=pk, user=request.user)

    # ---------- Stoppen ----------
    if request.method == 'POST':
        # Sicherheits‑Check: der Benutzer muss wieder die App besitzen
        if provision.status not in ('stopped'):
            return redirect("paas_my_apps")

        provision.status = 'starting'
        provision.save()

        provision.start_container()

        # Nach erfolgreichem stoppen Weiterleitung
        return redirect("paas_my_apps")

    # Für jede andere Methode (z.B. GET) leiten wir einfach weiter
    return redirect("paas_my_apps")



@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def update_provisioned_app(request):
    """
    POST‑Request, um einen laufenden Container sofort auf ein neues
    Docker‑Image zu aktualisieren.
    Dabei wird geprüft, dass die `ProvisionedApp` dem angemeldeten User
    gehört.  Falls die ID nicht existiert oder der User nicht der Besitzer
    ist, wird ein 404 (oder einfach Redirect) zurückgegeben.
    """

    if request.method != 'POST':
        return redirect('paas_my_apps')

    # POST‑Daten holen & validieren
    try:
        provision_id = int(request.POST['provision_id'])
    except (KeyError, ValueError):
        print("Ungültige Provision‑ID.")
        return redirect('paas_my_apps')

    new_image = request.POST.get('new_image')
    if not new_image:
        print("Das neue Image wurde nicht angegeben.")
        return redirect('paas_my_apps')

    # ------------------------------------------------------------------
    # Validierung von new_image
    # ------------------------------------------------------------------
    # Syntax prüfen: <image>:<tag>
    if ':' not in new_image:
        print("Image muss im Format <image>:<tag> sein.")
        return redirect('paas_my_apps')

    image_part, tag_part = new_image.split(':', 1)  # nur das erste ':' teilen

    if not image_part or not tag_part:
        print(f"Image part oder Tag part ist nicht angegeben.")
        return redirect('paas_my_apps')

    # Prüfen, ob das Image in AppDefinition existiert
    try:
        app_def = AppDefinition.objects.get(docker_image=image_part)
    except AppDefinition.DoesNotExist:
        print(f"Image '{image_part}' ist nicht in den Referenzdaten vorhanden.")
        return redirect('paas_my_apps')

    # Prüfen, ob das Tag zu diesem Image gehört
    if not AppImageTag.objects.filter(app_definition=app_def, tag=tag_part).exists():
        print(f"Tag '{tag_part}' für Image '{image_part}' existiert nicht.")
        return redirect('paas_my_apps')

    # Sicherstellen, dass die Provision zu diesem User gehört
    provision = get_object_or_404(
        ProvisionedApp,
        pk=provision_id,
        user=request.user,          # ←  Eigentümerschaft prüfen
    )

    # Task synchron ausführen
    #    (Kein .delay() – die Task läuft im aktuellen Prozess)
    update_app_task(provision_id, new_image)

    # 4. Weiterleitung
    print(f"Provision '{provision.container_name}' wird auf {new_image} aktualisiert.")
    return redirect('paas_my_apps')



@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def images(request):
    """
    Liefert alle heruntergeladenen images pro host.
    Dies darf nur der Superuser.
    """
    if not request.user.is_superuser:
        return HttpResponseForbidden("Keine Berechtigung.")
        # oder still ablehnen:
        # return redirect('dashboard')

    # Alle Hosts holen
    hosts = RemoteHost.objects.all()

    # Für jeden Host die Images abfragen
    host_images = []
    for host in hosts:
        host_images.append({
            'host': host,
            'images': host.docker_images(),  # ← Hilfsmethode aus dem Modell
        })

    return render(request, 'paas/images.html', {
      'images': host_images,
      "PLATFORM_NAME": PLATFORM_NAME,
    })

@login_required
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def delete_image(request, host_id, image_id):
    """
    Löscht ein Docker‑Image, das auf dem Host **nicht** mehr verwendet wird.
    Nur Superuser können dies tun.
    """
    if not request.user.is_superuser:
        return HttpResponseForbidden("Keine Berechtigung.")

    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    # ---- Host holen -----------------------------------------
    host = get_object_or_404(RemoteHost, pk=host_id)

    # ---- Image‑Existenz & Status prüfen --------------------
    images = host.docker_images()                         # Model‑Helper
    image  = next((img for img in images if img['image_id'] == image_id), None)

    if image is None:
        messages.error(request, f"Image {image_id} nicht gefunden auf Host {host}.")
        return redirect('paas_images')

    if image['used']:
        messages.error(request, f"Image {image_id} ist im Einsatz auf Host {host}.")
        return redirect('paas_images')

    # ---- SSH‑Verbindung & Docker‑Remove --------------------
    try:
        with _ssh_client(host) as ssh:
            cmd = f"docker rmi -f {image_id}"
            _, stdout, stderr = ssh.exec_command(cmd)

            err = stderr.read().decode().strip()
            if err:
                messages.error(request, f"Löschen fehlgeschlagen auf Host {host}: {err}")
            else:
                messages.success(request, f"Image {image_id} erfolgreich gelöscht auf Host {host}.")
    except Exception as exc:          # generische Ausnahme genügt – _ssh_client kümmert sich um close()
        messages.error(request, f"SSH-Fehler bei Host {host}: {exc}")

    return redirect('paas_images')




@login_required
@user_passes_test(lambda u: u.is_superuser)
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h', skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def docker_logs(request, provision_id: int) -> HttpResponse:
    """
    Zeigt die letzten <lines> Zeilen des Docker-Logs des Containers,
    der in der ProvisionedApp hinterlegt ist.

    Nur Super-User haben Zugriff.
    """

    provision = get_object_or_404(ProvisionedApp, id=provision_id)

    # ------------------------------------------------------------------
    # Parameter verarbeiten
    # ------------------------------------------------------------------

    DEFAULT_LINES = 100
    MAX_LINES = 10000

    lines_param = request.GET.get('lines')

    try:
        tail = int(lines_param) if lines_param else None

        if tail is not None and tail <= 0:
            raise ValueError

        # Maximale Anzahl der Log-Zeilen begrenzen
        if tail is not None:
            tail = min(tail, MAX_LINES)

    except ValueError:
        # Fallback bei ungültigen Werten
        tail = DEFAULT_LINES

    # ------------------------------------------------------------------
    # Docker-Client über SSH initialisieren
    # ------------------------------------------------------------------

    client = provision._docker_client()

    if client is None:
        return HttpResponse(
            'Docker-Client konnte nicht initialisiert werden.',
            status=500,
            content_type='text/plain',
        )

    # ------------------------------------------------------------------
    # Logs abrufen
    # ------------------------------------------------------------------

    try:
        if not provision.container_id:
            logs_text = 'Kein Container-ID vorhanden.'

        else:
            container = client.containers.get(
                provision.container_id
            )

            # stream=False liefert das komplette Log-Blob
            logs_bytes = container.logs(
                tail=tail,
                stream=False,
            )

            logs_text = logs_bytes.decode(
                'utf-8',
                errors='replace',
            )

    except Exception as exc:
        logs_text = f'Fehler beim Auslesen der Logs: {exc}'

    finally:
        # Docker-Verbindung IMMER schließen,
        # auch wenn beim Abrufen der Logs ein Fehler auftritt.
        try:
            client.close()
        except Exception:
            # Fehler beim Schließen sollen die eigentliche
            # HTTP-Antwort nicht verhindern.
            pass

    # ------------------------------------------------------------------
    # Ausgabe als Plain-Text (im Browser als neuer Tab)
    # ------------------------------------------------------------------

    response = HttpResponse(
        logs_text,
        content_type='text/plain; charset=utf-8',
    )

    response['Content-Disposition'] = (
        f'inline; filename="docker-logs-{provision.id}.txt"'
    )

    return response



# ---------------------------------
# Utility: sichere Pfad-Validierung
# ---------------------------------
_LOG_PATH_RE = re.compile(r'^/[a-zA-Z0-9_./-]+$')

def _validate_log_path(path: str) -> bool:
    return (
        isinstance(path, str)
        and bool(_LOG_PATH_RE.fullmatch(path))
        and '..' not in path.split('/')
    )

def _run_cmd_bytes(ssh, command: str) -> Tuple[int, bytes, bytes]:
    """
    Führt einen Befehl auf dem Remote‑Host aus und gibt (exit_code, stdout, stderr)
    zurück – **stdout / stderr sind bytes**.
    """
    stdin, stdout_f, stderr_f = ssh.exec_command(command)
    # read() liefert bytes
    stdout_data = stdout_f.read()
    stderr_data = stderr_f.read()
    exit_status = stdout_f.channel.recv_exit_status()
    return exit_status, stdout_data, stderr_data


@login_required
@user_passes_test(lambda u: u.is_superuser)
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def application_logs(request, pk):
    provision = get_object_or_404(ProvisionedApp, pk=pk)

    log_path = provision.application_log_path
    if not _validate_log_path(log_path):
        return HttpResponseNotFound(
            "Kein gültiger Log‑Pfad für diese App definiert."
        )

    # Zeilenanzahl holen
    try:
        lines = int(request.GET.get('lines', '200'))
        if lines <= 0:
            raise ValueError
    except ValueError:
        lines = 200

    # 1. Prüfen, ob die Datei im Container existiert (ls‑Check)
    cmd_check = (
        f"docker exec {shlex.quote(provision.container_id)} "
        f"test -f {shlex.quote(log_path)}"
    )
    try:
        with _ssh_client(provision.host) as ssh:
            exit_code, _, _ = _run_cmd_bytes(ssh, cmd_check)
    except Exception as exc:
        return HttpResponseNotFound(f"Fehler beim Prüfen des Log‑Pfads: {exc}")

    if exit_code != 0:
        return HttpResponseNotFound(
            f"Log‑Datei `{log_path}` existiert nicht im Container."
        )

    # 2. Tail‑Befehl ausführen
    cmd_tail = (
        f"docker exec {shlex.quote(provision.container_id)} sh -c "
        f"{shlex.quote(f'tail -n {lines} {shlex.quote(log_path)}')}"
    )

    try:
        with _ssh_client(provision.host) as ssh:
            exit_code, stdout, stderr = _run_cmd(ssh, cmd_tail)
    except Exception as exc:
        return HttpResponseNotFound(f"Fehler beim Auslesen des Log‑Pfads: {exc}")

    if exit_code != 0:
        # Falls tail>0 (z.B. Datei leer? – dann exit‑code 0, aber keine Ausgabe)
        # Wir geben trotzdem die Fehlermeldung aus.
        err_msg = stderr.decode('utf-8', errors='replace') if isinstance(stderr, bytes) else stderr
        return HttpResponseNotFound(
            f"Fehler beim Auslesen des Logs: {err_msg}"
        )

    # 3. Bytes / str typ‑sicher ausgeben
    if isinstance(stdout, bytes):
        content = stdout.decode('utf-8', errors='replace')
    else:                     # falls stdout bereits ein str
        content = stdout

    return HttpResponse(content, content_type='text/plain')



def _list_remote_dirs(ssh, home_dir: str) -> List[str]:
    """
    Return a list of *non‑hidden* directory names that are present in the
    given *home_dir* on the remote host.
    Hidden directories (starting with '.') are skipped.
    """
    cmd = f'find {home_dir} -mindepth 1 -maxdepth 1 -type d -printf "%f\n"'
    exit_code, out, err = _run_cmd(ssh, cmd)
    if exit_code != 0:
        # In case of error (permission, timeout, …) we return an empty list
        return []

    # `out` is a string containing one directory name per line.
    dirs = [d for d in out.splitlines() if d and not d.startswith('.')]
    return dirs



@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_http_methods(["GET", "POST"])
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def data_corpses(request):
    """
    Show a list of directories in the *deploy user* home directory of
    each RemoteHost that have no corresponding ProvisionedApp entry.
    """
    # Map of host → list of corpse directory names
    corpses_by_host: Dict[RemoteHost, List[str]] = {}
    hosts_all = RemoteHost.objects.all()

    # Verzeichnisse, die bei der Suche nach Datenrückständen
    # grundsätzlich ignoriert werden.
    IGNORED_DIRECTORIES = {
        "privycloud-nginx",
        "openbao-backup",
    }

    for host in hosts_all:
        try:
            # --- connect to the host ------------------------------------
            with _ssh_client(host) as ssh:
                # determine the absolute path of the deploy user’s home
                # → either /home/<ssh_user> or /root for the root user
                home_dir = f"/home/{host.ssh_user}" if host.ssh_user != "root" else "/root"

                # --- list all sub‑directories of that home directory ----
                dirs = _list_remote_dirs(ssh, home_dir)

            # --- filter out the directories that are already known -------
            unknown_dirs = []
            for dirname in dirs:
                # Hart codierte Ausnahmen überspringen
                if dirname in IGNORED_DIRECTORIES:
                    continue
                # A ProvisionedApp entry exists if it points to this host
                # *and* its container_name equals the directory name
                if not ProvisionedApp.objects.filter(
                    host=host, container_name=dirname
                ).exists():
                    unknown_dirs.append(dirname)

            if unknown_dirs:
                corpses_by_host[host] = unknown_dirs

        except Exception as exc:            # pragma: no cover – SSH errors
            # Log the exception – in production you would use logging
            # logging.exception("Error while inspecting host %s: %s", host, exc)
            # Continue with the next host – a single host failure
            # should not break the whole view.
            print("Error while inspecting host %s: %s", host, exc)
            continue

    context = {
        "corpses_by_host": corpses_by_host,
        "PLATFORM_NAME": PLATFORM_NAME,
        "hosts_all": hosts_all,
    }

    return render(request, "paas/data_corpses.html", context)



@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def mark_delete(request):
    """
    Rename a directory on the target host by prefixing it with
    ``delete_me_``.  After the operation the user is redirected back
    to the data‑corpses page.
    """
    host_id = request.POST.get("host_id")
    dirname = request.POST.get("dirname")

    # Basic validation – nothing is allowed to contain a slash or be empty
    if (
            not host_id
            or not dirname
            or not re.fullmatch(r"[a-zA-Z0-9_.-]+", dirname)
            or ".." in dirname
    ):
        messages.error(request, "Ungültige Eingabe.")
        return redirect(reverse("paas_data_corpses"))



    host = get_object_or_404(RemoteHost, pk=host_id)

    # Der Ziel‑Pfad
    home_dir = f"/home/{host.ssh_user}" if host.ssh_user != "root" else "/root"
    old_path = os.path.join(home_dir, dirname)
    new_name = f"delete_me_{dirname}"
    new_path = os.path.join(home_dir, new_name)

    # SSH‑Rename
    try:
        with _ssh_client(host) as ssh:
            # Prüfen, ob die Ziel‑Datei bereits existiert
            check_cmd = f"test -e {shlex.quote(new_path)}"
            exit_code, _, _ = _run_cmd(ssh, check_cmd)
            if exit_code == 0:
                messages.warning(
                    request,
                    f"'{new_name}' existiert bereits – Rename‑Vorgang abgebrochen.",
                )
                return redirect(reverse("paas_data_corpses"))

            # Rename durchführen
            rename_cmd = f"mv -- {shlex.quote(old_path)} {shlex.quote(new_path)}"
            exit_code, _, err = _run_cmd(ssh, rename_cmd)
            if exit_code != 0:
                messages.error(
                    request,
                    f"Fehler beim Umbenennen von '{dirname}': {err or 'unbekannter Fehler'}",
                )
                return redirect(reverse("paas_data_corpses"))

    except Exception as exc:        # pragma: no cover – Netzwerk‑/SSH‑Fehler
        # In einer Produktionsumgebung würde man hier logging.exception(...)
        messages.error(request, f"SSH-Fehler: {exc}")
        return redirect(reverse("paas_data_corpses"))

    messages.success(request, f"'{dirname}' wurde zu '{new_name}' umbenannt und zur Löschung vorgemerkt.")
    return redirect(reverse("paas_data_corpses"))



@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_http_methods(["GET"])
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def paas_log_cleanup(request, host_id):
    """Return the cleanup log of a specific RemoteHost."""
    # Only super‑admins may use this endpoint
    if not request.user.is_superuser:
        raise PermissionDenied("Nur Superadmins dürfen Logs einsehen.")

    host = get_object_or_404(RemoteHost, pk=host_id)

    # Build absolute path – it is already safe because we use the ssh_user
    log_path = f"/home/{host.ssh_user}/cleanup_data_corpses.log"

    if not _validate_log_path(log_path):
        return HttpResponseBadRequest("Ungültiger Log-Pfad.")

    # Pull the file via SSH
    try:
        with _ssh_client(host) as ssh:
            exit_code, stdout, stderr = _run_cmd_bytes(
                ssh, f"cat {log_path}"
            )
    except Exception as exc:
        # Log the exception in real projects – here we keep it simple
        return HttpResponseServerError(
            f"SSH-Verbindung fehlgeschlagen: {exc}"
        )

    if exit_code != 0:
        # Provide the stderr content – useful for “file not found”
        err_text = stderr.decode("utf-8", errors="replace")
        return HttpResponseServerError(
            f"Fehler beim Lesen der Logdatei:\n{err_text}"
        )

    # Successful read – stream the file to the browser
    response = HttpResponse(
        stdout, content_type="text/plain"
    )
    # Let the browser display it inline; a descriptive filename is handy
    response["Content-Disposition"] = (
        f'inline; filename="cleanup_data_corpses_{host.hostname}.log"'
    )
    return response


@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_http_methods(["POST"])
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def data_export_select(request):
    app_def_all =AppDefinition.objects.all()
    context = {
        "app_def_all": app_def_all,
        "PLATFORM_NAME": PLATFORM_NAME,
    }
    return render(request, "paas/data_export_select.html", context)

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_http_methods(["POST"])
@rate_limit(key='user', rate=f'{USER_RATELIMIT_PER_HOUR}/h',skip_if=lambda request: (request.user.is_authenticated and request.user.is_superuser),)
def data_export_app_def(request):
    """
    Accepts a POSTed list of AppDefinition‑IDs, pulls every
    dependency, serialises it into JSON (without PKs) and stores
    the JSON string in the session.
    On success the user is shown a page with a download link.
    """
    # 1.1.1  Grab the list from POST
    app_ids = request.POST.getlist('app_ids')

    app_def_all = AppDefinition.objects.all()

    # 1.1.2  Basic sanity checks
    if not app_ids:
        messages.error(request, "Bitte wählen Sie mindestens eine App aus.")
        return render(request,
                      "paas/data_export_select.html",
                      {
                          "PLATFORM_NAME": PLATFORM_NAME,
                          "app_def_all": app_def_all,
                        },
                      )

    # 1.1.3  Prefetch everything in a single query set
    apps_qs = (
        AppDefinition.objects
        .filter(id__in=app_ids)
        .prefetch_related(
            Prefetch('image_tags', to_attr='prefetched_image_tags'),
            Prefetch('env_vars',   to_attr='prefetched_env_vars'),
            Prefetch('volumes',    to_attr='prefetched_volumes'),
            Prefetch('config_patches', to_attr='prefetched_patches')
        )
    )

    if not apps_qs.exists():
        messages.error(request, "Keine gültigen App‑IDs gefunden.")
        return render(request,
                      "paas/data_export_select.html",
                      {
                          "PLATFORM_NAME": PLATFORM_NAME,
                          "app_def_all": app_def_all,
                      },
                      )

    # 1.1.4  Build the export dict
    export_data = []

    for app in apps_qs:
        app_dict = {
            "name":          app.name,
            "display_name":  app.display_name,
            "docker_image":  app.docker_image,
            "command":       app.command,
            "description":   app.description,
            "default_duration": app.default_duration,
            "app_port_intern_web": app.app_port_intern_web,
            "app_port_intern_api": app.app_port_intern_api,
            "app_port_intern_api_2": app.app_port_intern_api_2,
            "hiddenservice_port_web": app.hiddenservice_port_web,
            "hiddenservice_port_api": app.hiddenservice_port_api,
            "hiddenservice_port_api_2": app.hiddenservice_port_api_2,
            "use_deploy_user":   app.use_deploy_user,
            "no_hidden_service": app.no_hidden_service,
            "use_hostpid_namespace": app.use_hostpid_namespace,
            "super_user_only":   app.super_user_only,
            "tor_auth_type":     app.tor_auth_type,
            "image_tags": [
                {"tag": tag.tag} for tag in app.prefetched_image_tags
            ],
            "env_vars": [
                {"key": env.key, "value": env.value,
                 "optional": env.optional, "editable": env.editable}
                for env in app.prefetched_env_vars
            ],
            "volumes": [
                {"host_path": vol.host_path,
                 "container_path": vol.container_path}
                for vol in app.prefetched_volumes
            ],
            "config_patches": [
                {"target_file": patch.target_file,
                 "pattern": patch.pattern,
                 "action": patch.action,
                 "replacement": patch.replacement}
                for patch in app.prefetched_patches
            ],
        }

        export_data.append(app_dict)

    # 1.1.5  Dump to JSON string (ensure_ascii=False to keep UTF‑8)
    json_payload = json.dumps(export_data, ensure_ascii=False, indent=2)

    # 1.1.6  Store payload in session – very short‑lived
    request.session["app_export_payload"] = json_payload

    # 1.1.7  Render the success page with a link
    #        (the download view will read the session value)
    filename = f"app_export_{timezone.now().strftime('%Y%m%d%H%M%S')}.json"
    return render(
        request,
        "paas/data_export_success.html",
        {"download_filename": filename, "PLATFORM_NAME": PLATFORM_NAME,},
    )


def sanitize_export_filename(filename):
    """
    Bereinigt einen Dateinamen für den JSON-Export.

    - Entfernt Pfadangaben.
    - Erlaubt nur Buchstaben, Zahlen, _, -, und .
    - Verhindert problematische Zeichen im HTTP-Header.
    - Erzwingt die Endung .json.
    """

    if not filename:
        return "app_export.json"

    # Eventuelle Pfadangaben entfernen
    filename = filename.replace("\\", "/").split("/")[-1]

    # Nur erlaubte Zeichen behalten
    filename = re.sub(r"[^a-zA-Z0-9._-]", "_", filename)

    # Mehrfache Punkte verhindern (z.B. ...)
    filename = re.sub(r"\.{2,}", ".", filename)

    # Führende und abschließende Punkte entfernen
    filename = filename.strip(".")

    # Dateiendung erzwingen
    if not filename.lower().endswith(".json"):
        filename += ".json"

    # Leeren Dateinamen abfangen
    if filename == ".json":
        filename = "app_export.json"

    # Maximale Länge inklusive Dateiendung
    max_length = 100
    filename = filename[:max_length - 5].rstrip(".")
    filename += ".json" if not filename.lower().endswith(".json") else ""

    return filename or "app_export.json"


@login_required
@user_passes_test(lambda u: u.is_superuser)
def download_app_export(request):
    """
    Serves the JSON payload that was stored in the session by the
    export view.  The payload is removed from the session after
    delivery – a one‑time download only.
    """
    payload = request.session.pop("app_export_payload", None)

    if payload is None:
        # No payload → probably a stale link or a manual request
        raise Http404("No export payload available.")

    # Send as a file attachment
    response = HttpResponse(
        payload,
        content_type="application/json",
        status=200,
    )
    # The filename that was rendered on the success page
    filename = sanitize_export_filename(
        request.GET.get("filename", "app_export.json")
    )
    response["Content-Disposition"] = (
        f'attachment; filename="{filename}"'
    )

    return response


# ------------------------------------------------------------
# A very small form that only contains a textarea for JSON input.
# ------------------------------------------------------------
class JsonImportForm(forms.Form):
    json_data = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "class": "form-control import-textarea",
                "rows": 20,
                "cols": 80,
            }
        ),
        label="App‑Definition JSON",
        help_text=(
            "JSON‑Array mit einer oder mehreren App‑Definitionen."
        ),
    )


@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_http_methods(["GET", "POST"])
def data_import_app_def(request):
    """
    Super‑user only: Import AppDefinitions from a JSON blob.

    * GET  → show the input form
    * POST → parse the JSON, validate it against the DB schema,
             create / update the objects inside a single transaction
    """
    if request.method == "POST":
        form = JsonImportForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Ungültiges Formular. Bitte überprüfen Sie die Eingabe.")
            return render(request, "paas/data_import_select.html", {"form": form, "PLATFORM_NAME": PLATFORM_NAME})

        json_text = form.cleaned_data["json_data"].strip()
        if not json_text:
            messages.error(request, "Der JSON-Bereich darf nicht leer sein.")
            return render(request, "paas/data_import_select.html", {"form": form, "PLATFORM_NAME": PLATFORM_NAME})

        try:
            app_definitions = json.loads(json_text)

            if not isinstance(app_definitions, list):
                raise ValueError("JSON muss ein Array sein.")

            for index, entry in enumerate(app_definitions):
                if not isinstance(entry, dict):
                    raise ValueError(
                        f"Eintrag {index + 1} muss ein JSON-Objekt sein."
                    )

        except (json.JSONDecodeError, ValueError) as exc:
            messages.error(request, f"JSON-Fehler: {exc}")
            return render(
                request,
                "paas/data_import_select.html",
                {"form": form, "PLATFORM_NAME": PLATFORM_NAME},
            )

        # ------------------------------------------------------------
        # All database changes must happen atomically – otherwise we risk a half‑import.
        # ------------------------------------------------------------
        try:
            with transaction.atomic():
                for entry in app_definitions:
                    # -----------------------------------------------------------------
                    # 1. AppDefinition – create or update by 'name'
                    # -----------------------------------------------------------------
                    name = entry.get("name")
                    if not name:
                        raise ValueError("Jede App muss einen 'name' haben.")

                    app_obj, created = AppDefinition.objects.update_or_create(
                        name=name,
                        defaults={
                            "display_name": entry.get("display_name", name),
                            "docker_image": entry.get("docker_image", ""),
                            "command": entry.get("command", ""),
                            "description": entry.get("description", ""),
                            "default_duration": entry.get("default_duration", 1),
                            "app_port_intern_web": entry.get("app_port_intern_web", 80),
                            "app_port_intern_api": entry.get("app_port_intern_api", 1),
                            "app_port_intern_api_2": entry.get("app_port_intern_api_2", 1),
                            "hiddenservice_port_web": entry.get("hiddenservice_port_web", 80),
                            "hiddenservice_port_api": entry.get("hiddenservice_port_api", 1),
                            "hiddenservice_port_api_2": entry.get("hiddenservice_port_api_2", 1),
                            "use_deploy_user": entry.get("use_deploy_user", False),
                            "no_hidden_service": entry.get("no_hidden_service", False),
                            "use_hostpid_namespace": entry.get("use_hostpid_namespace", False),
                            "super_user_only": entry.get("super_user_only", False),
                            "tor_auth_type": entry.get("tor_auth_type", "none"),
                        },
                    )

                    # -----------------------------------------------------------------
                    # 2. Image tags – unique per AppDefinition
                    # -----------------------------------------------------------------
                    image_tags = entry.get("image_tags", [])
                    for tag_entry in image_tags:
                        tag = tag_entry.get("tag")
                        if tag:
                            AppImageTag.objects.get_or_create(
                                app_definition=app_obj, tag=tag
                            )

                    # -----------------------------------------------------------------
                    # 3. Environment variables – unique per AppDefinition & key
                    # -----------------------------------------------------------------
                    env_vars = entry.get("env_vars", [])
                    for ev in env_vars:
                        key = ev.get("key")
                        if not key:
                            raise ValueError("Jede env-Var braucht einen 'key'.")
                        AppEnvVarPerApp.objects.update_or_create(
                            app=app_obj,
                            key=key,
                            defaults={
                                "value": ev.get("value", ""),
                                "optional": ev.get("optional", False),
                                "editable": ev.get("editable", False),
                            },
                        )

                    # -----------------------------------------------------------------
                    # 4. Volumes – unique per AppDefinition + host_path + container_path
                    # -----------------------------------------------------------------
                    volumes = entry.get("volumes", [])
                    for vol in volumes:
                        host_path = vol.get("host_path")
                        container_path = vol.get("container_path")
                        if not host_path or not container_path:
                            raise ValueError("Jedes Volume braucht 'host_path' und 'container_path'.")
                        AppVolumePerApp.objects.update_or_create(
                            app=app_obj,
                            host_path=host_path,
                            container_path=container_path,
                            defaults={},
                        )

                    # -----------------------------------------------------------------
                    # 5. Config patches – optional; we link them to the AppDefinition
                    # -----------------------------------------------------------------
                    patches = entry.get("config_patches", [])
                    for patch in patches:
                        target_file = patch.get("target_file")
                        pattern = patch.get("pattern")
                        action = patch.get("action", ConfigPatch.ACTION_COMMENT)
                        replacement = patch.get("replacement")  # may be None

                        if not target_file or not pattern:
                            raise ValueError("Jede ConfigPatch braucht 'target_file' und 'pattern'.")

                        # We keep the patch unique per app & target_file to avoid duplicates
                        ConfigPatch.objects.update_or_create(
                            app=app_obj,
                            target_file=target_file,
                            defaults={
                                "volume": None,
                                "pattern": pattern,
                                "action": action,
                                "replacement": replacement,
                            },
                        )

                # If we get here, everything succeeded
                messages.success(request, "Import erfolgreich abgeschlossen.")
                return redirect(reverse("paas_data_import_app_def_success"))

        except Exception as exc:
            # Rollback is automatic because we are in atomic block
            messages.error(request, f"Import fehlgeschlagen: {exc}")
            return render(request, "paas/data_import_select.html", {"form": form, "PLATFORM_NAME": PLATFORM_NAME})

    # ---------- GET -------------------------------------------------
    form = JsonImportForm()
    return render(request, "paas/data_import_select.html", {"form": form, "PLATFORM_NAME": PLATFORM_NAME})


@login_required
@user_passes_test(lambda u: u.is_superuser)
def data_import_success(request):
    return render(request, "paas/data_import_success.html", {"PLATFORM_NAME": PLATFORM_NAME})

# ---------------------------------------------------------------------------
# Verwaltung von RemoteHosts und wiederverwendbaren SSH-Credentials
# ---------------------------------------------------------------------------
from django.views.decorators.http import require_POST
from .models import SSHCredential
from .forms import RemoteHostForm, SSHCredentialForm, SSHEncryptionKeyRotationForm


def _superuser_required(view):
    return user_passes_test(lambda user: user.is_authenticated and user.is_superuser)(view)


@_superuser_required
def host_list(request):
    hosts = RemoteHost.objects.select_related("ssh_credential").order_by("hostname")
    credentials = SSHCredential.objects.order_by("name")
    return render(request, "paas/host_list.html", {
        "hosts": hosts,
        "credentials": credentials,
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@_superuser_required
def host_create(request):
    form = RemoteHostForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Host wurde angelegt.")
        return redirect("paas_host_list")
    return render(request, "paas/host_form.html", {
        "form": form,
        "title": "Host anlegen",
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@_superuser_required
def host_edit(request, pk):
    host = get_object_or_404(RemoteHost, pk=pk)
    form = RemoteHostForm(request.POST or None, instance=host)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Host wurde aktualisiert.")
        return redirect("paas_host_list")
    return render(request, "paas/host_form.html", {
        "form": form,
        "title": f"Host bearbeiten: {host.hostname}",
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@_superuser_required
@require_POST
def host_delete(request, pk):
    host = get_object_or_404(RemoteHost, pk=pk)
    if host.provisionedapp_set.exists():
        messages.error(request, "Host kann nicht gelöscht werden, solange Bereitstellungen darauf referenzieren.")
    else:
        host.delete()
        messages.success(request, "Host wurde gelöscht.")
    return redirect("paas_host_list")


@_superuser_required
def credential_list(request):
    credentials = SSHCredential.objects.prefetch_related("remote_hosts").order_by("name")
    return render(request, "paas/ssh_credential_list.html", {
        "credentials": credentials,
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@_superuser_required
def credential_create(request):
    form = SSHCredentialForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "SSH-Credential wurde verschlüsselt gespeichert.")
        return redirect("paas_credential_list")
    return render(request, "paas/ssh_credential_form.html", {
        "form": form,
        "title": "SSH-Credential anlegen",
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@_superuser_required
def credential_edit(request, pk):
    credential = get_object_or_404(SSHCredential, pk=pk)

    if request.method == "POST":
        form = SSHCredentialForm(request.POST, instance=credential)
    else:
        form = SSHCredentialForm(instance=credential)

    print("INITIAL:", form.initial)

    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "SSH-Credential wurde aktualisiert.")
        return redirect("paas_credential_list")

    return render(request, "paas/ssh_credential_form.html", {
        "form": form,
        "title": f"Credential bearbeiten: {credential.name}",
        "PLATFORM_NAME": PLATFORM_NAME,
    })


@_superuser_required
@require_POST
def credential_delete(request, pk):
    credential = get_object_or_404(SSHCredential, pk=pk)
    if credential.remote_hosts.exists():
        messages.error(request, "Credential wird noch von Hosts verwendet und kann nicht gelöscht werden.")
    else:
        credential.delete()
        messages.success(request, "Credential wurde gelöscht.")
    return redirect("paas_credential_list")


@_superuser_required
@require_POST
def host_connection_test(request, pk):
    host = get_object_or_404(RemoteHost, pk=pk)
    try:
        with _ssh_client(host) as client:
            stdin, stdout, stderr = client.exec_command("hostname", timeout=10)
            exit_code = stdout.channel.recv_exit_status()
            output = stdout.read().decode("utf-8", errors="replace").strip()
            error = stderr.read().decode("utf-8", errors="replace").strip()
        if exit_code == 0:
            messages.success(request, f"SSH-Verbindung erfolgreich: {output or host.hostname}")
        else:
            messages.error(request, f"SSH-Test fehlgeschlagen (Exit {exit_code}): {error}")
    except Exception as exc:
        messages.error(request, f"SSH-Verbindung fehlgeschlagen: {exc}")
    return redirect("paas_host_list")


@_superuser_required
@never_cache
@require_http_methods(["GET", "POST"])
def ssh_encryption_key_rotation(request):
    """Schlüsselt alle gespeicherten SSH-Private-Keys auf einen neuen Fernet-Key um."""
    from cryptography.fernet import Fernet, InvalidToken

    form = SSHEncryptionKeyRotationForm(request.POST or None)
    rotated_count = None

    if request.method == "POST" and form.is_valid():
        old_key = form.cleaned_data["old_key"].encode("ascii", errors="strict")
        new_key = form.cleaned_data["new_key"].encode("ascii", errors="strict")

        try:
            old_fernet = Fernet(old_key)
            new_fernet = Fernet(new_key)
        except (TypeError, ValueError) as exc:
            form.add_error(None, "Mindestens einer der eingegebenen Fernet-Keys ist ungültig.")
        else:
            try:
                # Erst alle Datensätze entschlüsseln und neu verschlüsseln.
                # Änderungen erfolgen anschließend gesammelt in einer DB-Transaktion.
                with transaction.atomic():

                    credentials = list(
                        SSHCredential.objects.select_for_update().order_by("pk")
                    )

                    replacements = []

                    for credential in credentials:

                        try:
                            # Private Key entschlüsseln
                            private_key = old_fernet.decrypt(
                                credential.encrypted_private_key.encode("ascii")
                            )

                            # Private Key neu verschlüsseln
                            encrypted_private_key = new_fernet.encrypt(
                                private_key
                            ).decode("ascii")

                            # Passphrase nur entschlüsseln, wenn vorhanden
                            if credential.encrypted_passphrase:

                                passphrase = old_fernet.decrypt(
                                    credential.encrypted_passphrase.encode("ascii")
                                )

                                encrypted_passphrase = new_fernet.encrypt(
                                    passphrase
                                ).decode("ascii")

                            else:
                                encrypted_passphrase = ""

                        except InvalidToken as exc:

                            raise ValueError(
                                f"Credential '{credential.name}' konnte mit dem bisherigen "
                                "Key nicht vollständig entschlüsselt werden. "
                                "Es wurden keine Änderungen vorgenommen."
                            ) from exc

                        replacements.append((
                            credential,
                            encrypted_private_key,
                            encrypted_passphrase
                        ))

                    # Erst nach erfolgreicher Entschlüsselung aller Credentials speichern
                    for credential, encrypted_private_key, encrypted_passphrase in replacements:
                        credential.encrypted_private_key = encrypted_private_key
                        credential.encrypted_passphrase = encrypted_passphrase

                        credential.save(
                            update_fields=[
                                "encrypted_private_key",
                                "encrypted_passphrase",
                                "updated_at"
                            ]
                        )

                rotated_count = len(replacements)
                messages.success(
                    request,
                    f"Fernet-Key-Rotation erfolgreich: {rotated_count} SSH-Credential(s) wurden umgeschlüsselt.",
                )
            except ValueError as exc:
                form.add_error(None, str(exc))
            except Exception:
                # Keine internen Details oder Schlüsselmaterial in der Oberfläche ausgeben.
                form.add_error(None, "Die Rotation ist fehlgeschlagen. Die Datenbanktransaktion wurde zurückgerollt.")

    return render(request, "paas/ssh_encryption_key_rotation.html", {
        "form": form,
        "rotated_count": rotated_count,
        "PLATFORM_NAME": PLATFORM_NAME,
    })





'''
--------------------
TLS over NGINX VIEW
--------------------
'''

from .tls.models import ProvisionTLS
from .tls.forms import TLSUploadForm
from .tls.services import get_available_services

from .tasks import enable_tls_task


@_superuser_required
@require_POST
def enable_tls(request, provision_id):

    if not request.user.is_superuser:
        raise PermissionDenied

    provision = get_object_or_404(
        ProvisionedApp.objects.select_related(
            "host",
            "app",
        ),
        pk=provision_id,
        status="running",
    )

    # An dein RemoteHost-Modell anpassen.
    target_ip = provision.host.ip_address

    available = get_available_services(provision)

    form = TLSUploadForm(
        request.POST,
        request.FILES,
        target_ip=target_ip,
    )

    if not form.is_valid():
        return render(
            request,
            "paas/tls/manage_tls.html",
            {
                "provision": provision,
                "form": form,
                "available_services": available,
            },
        )

    requested_services = [
        service
        for service in ("web", "api", "api2")
        if form.cleaned_data.get(service)
    ]

    # Zusätzliche serverseitige Prüfung
    if not set(requested_services).issubset(available):
        raise PermissionDenied(
            "Nicht vorhandener Backend-Dienst ausgewählt."
        )

    tls, created = ProvisionTLS.objects.get_or_create(
        provision=provision
    )

    # Keine parallele Aktivierung oder Erneuerung
    if tls.status == "pending":
        form.add_error(
            None,
            "Eine TLS-Operation läuft bereits."
        )

        return render(
            request,
            "paas/tls/manage_tls.html",
            {
                "provision": provision,
                "form": form,
                "available_services": available,
            },
        )

    # Neue Zertifikate übernehmen
    tls.private_key = form.cleaned_data["private_key"]
    tls.server_certificate = form.cleaned_data[
        "server_certificate"
    ]
    tls.fullchain_certificate = form.cleaned_data[
        "fullchain_certificate"
    ]

    tls.requested_services = requested_services
    tls.status = "pending"
    tls.log = "TLS-Aktivierung wurde angefordert."

    tls.save()

    # Nur die ID übergeben, niemals die Schlüsseldatei.
    try:
        enable_tls_task.delay(tls.id)

    except Exception:
        tls.status = "error"
        tls.log = "Celery-Task konnte nicht gestartet werden."
        tls.save(update_fields=["status", "log"])

        raise

    return redirect(
        "paas_manage_tls",
        provision_id=provision.id,
    )


@_superuser_required
@require_GET
def manage_tls(request, provision_id):

    if not request.user.is_superuser:
        raise PermissionDenied

    provision = get_object_or_404(
        ProvisionedApp.objects.select_related("host", "app"),
        pk=provision_id,
        status="running",
    )

    available = get_available_services(provision)

    try:
        tls = provision.tls
    except ProvisionTLS.DoesNotExist:
        tls = None

    form = TLSUploadForm(
        target_ip=provision.host.ip_address,
    )

    return render(
        request,
        "paas/tls/manage_tls.html",
        {
            "provision": provision,
            "tls": tls,
            "form": form,
            "available_services": available,
            "PLATFORM_NAME": PLATFORM_NAME,
        },
    )



from .tls.models import ProvisionTLSService
from .tasks import disable_tls_service_task

@_superuser_required
@require_POST
def disable_tls(request, service_id):

    service = get_object_or_404(
        ProvisionTLSService.objects.select_related(
            "tls__provision",
        ),
        pk=service_id,
    )

    tls = service.tls
    provision = tls.provision

    if not service.enabled:
        messages.info(
            request,
            "Dieser TLS-Dienst ist bereits deaktiviert.",
        )
        return redirect(
            "paas_manage_tls",
            provision_id=provision.id,
        )

    if tls.status != "active":
        messages.error(
            request,
            "Eine TLS-Operation läuft bereits oder TLS ist "
            "nicht aktiv.",
        )
        return redirect(
            "paas_manage_tls",
            provision_id=provision.id,
        )

    # Parallele TLS-Operationen verhindern
    tls.status = "pending"
    tls.log = (
        f"Deaktivierung von "
        f"{service.get_service_display()} wurde gestartet."
    )

    tls.save(update_fields=[
        "status",
        "log",
        "updated_at",
    ])

    try:
        disable_tls_service_task.delay(service.id)

        messages.success(
            request,
            f"Deaktivierung von "
            f"{service.get_service_display()} wurde gestartet.",
        )

    except Exception as exc:

        tls.status = "active"
        tls.log = (
            f"Deaktivierungsauftrag konnte nicht gestartet werden: "
            f"{type(exc).__name__}: {exc}"
        )

        tls.save(update_fields=[
            "status",
            "log",
            "updated_at",
        ])

        messages.error(
            request,
            "Der Deaktivierungsauftrag konnte nicht gestartet werden.",
        )

    return redirect(
        "paas_manage_tls",
        provision_id=provision.id,
    )