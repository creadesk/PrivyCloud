# PrivyCloud – Self‑hosted PaaS

> Eine Django‑basierte Plattform, die es Nutzern ermöglicht,
> Container‑Apps zu deployen, zu skalieren und zu verwalten.
> Die bereitgestellten Apps können als TOR-Hidden-Service veröffentlicht werden.

> ***ACHTUNG: Es handelt sich um ein experimentelles privates Projekt und sollte in der Form NIEMALS produktiv oder in öffentlichen Netzwerken (z.B. Internet) genutzt werden.***

---

## Inhaltsverzeichnis

- [Voraussetzungen](#voraussetzungen)
  - [Redis](#redis)
    - [Redis-Installation-systemd](#redis-installation-systemd)
    - [Redis-Installation-docker](#redis-installation-docker)
    - [Redis-Installation-docker(mit Web-UI)](#redis-installation-dockermit-web-ui)
    - [Redis-Verbindungstest](#redis-verbindungstest)
  - [OpenBAO(optional)](#openbaooptional)
    - [OpenBAO Vorbereitung](#openbao-vorbereitung)
    - [OpenBAO-Unterstützte-Geheimnisse](#openbao-unterstützte-geheimnisse)
      - [SSH-Schlüssel](#ssh-schlüssel)
      - [DB-Verbindungsdaten(PostgreSQL)](#db-verbindungsdatenpostgresql-)
      - [Django SECRET_KEY](#django-secret_key)
      - [REDIS Verbindungsdaten](#redis-verbindungsdaten)
    - [Zugangsdaten und Sicherheit](#zugangsdaten-und-sicherheit)
  - [PostgreSQL-DB(optional)](#postgresql-dboptional)
- [Ziel-Hosts Vorbereitung](#ziel-hosts-vorbereitung)
  - [SSH-Authentifizierungsmethoden](#ssh-authentifizierungsmethoden)
    - [ssh_config](#ssh_config)
    - [openbao](#openbao)
    - [ssh_keys_in_db](#ssh_keys_in_db)
  - [Installationen](#installationen)
  - [SSH Einrichtung](#ssh-einrichtung)
  - [Bereinigungsroutine für Datenrückstände](#bereinigungsroutine-für-datenrückstände)
  - [Rootless-NGINX-Service(optional)](#rootless-nginx-serviceoptional)
 - [Betriebsmodus](#betriebsmodus)
   - [Entwickler](#entwickler)
   - [Dienste(systemd)](#dienstesystemd)
     - [Celery](#celery)
     - [Gunicorn](#gunicorn)
   - [Docker](#docker)
     - [Voraussetzungen](#voraussetzungen-1)
     - [Image lokal erstellen](#image-lokal-erstellen-)
     - [(Alternativ)Image herunterladen](#alternativimage-herunterladen)
     - [Verzeichnisse anlegen](#verzeichnisse-anlegen)
 - [Beispielkonfigurationen](#beispielkonfigurationen)
   - [Modus: sqlite-DB + ssh_auth_method=ssh_config](#modus-sqlite-db--ssh_auth_methodssh_config)
   - [Modus: Postgres-DB + ssh_auth_method=ssh_keys_in_db](#modus-postgres-db--ssh_auth_methodssh_keys_in_db)
   - [Modus: Postgres-DB + ssh_auth_method=openbao](#modus-postgres-db--ssh_auth_methodopenbao)

---

## Voraussetzungen

### Redis
Redis sollte aus Performance- und Sicherheitsaspekten aktuell auf dem gleichen Rechner laufen, auf dem auch Privycloud installiert ist. 

Anbindung einer externen Redis Instanz sind in der aktuellen Ausbaustufe von Privycloud leider unsicher.

#### Redis-Installation-systemd
```bash
    sudo apt install -y redis-server
    sudo systemctl enable redis-server
    sudo systemctl start redis-server

    # Prüfen
    sudo systemctl status redis-server
    redis-cli ping
    # -> PONG
    
    # Wenn Privycloud in Docker auf gleichem Host läuft, ist diese Einstellung notwendig.
    # Sichere den Redis Port dann per Firewall ab.
    sudo nano /etc/redis/redis.conf
      --> bind 0.0.0.0
      --> protected-mode no
    sudo systemctl restart redis-server.service
```

#### Redis-Installation-docker
- Docker installieren
  ```bash
  sudo apt-get update
  
  sudo apt-get install -y docker.io   # oder: docker-ce für die offizielle Docker‑Repo
  ```

- Benutzer zur Docker Gruppe hinzufügen
  ```bash
  sudo usermod -aG docker <dein_benutzer>
  ```

- Rechnerneustart
  ```bash
  sudo reboot
  ```

- REDIS Server-Only:
    ```bash
    docker run -d --name redis-stack-server --restart unless-stopped -p 6379:6379 redis/redis-stack-server:latest
    ``` 

#### Redis-Installation-docker(mit Web-UI)
```bash
    docker run -d --name redis-stack --restart unless-stopped -p 6379:6379 -p 8001:8001 redis/redis-stack:latest
```
> Web-Zugriff: http://<dein_redis_host_ip>:8001

#### Redis-Verbindungstest
```bash
sudo apt install redis-tools
redis-cli -h <dein_redis_host_ip> -p 6379
```

### OpenBAO(optional)
Die Verwahrung von Geheimnissen sowie der Abruf zur Laufzeit kann optional mit OpenBAO erfolgen. 

Dazu ist eine HTTPS abgesicherte OpenBAO-Instanz erforderlich. Diese muss im Betrieb laufen, entsiegelt und erreichbar sein.

#### OpenBAO-Vorbereitung
OpenBAO muss wie folgt vorbereitet sein:
- KV-v2 Secret Engine unter `secret/`.
- AppRole-Authentifizierung aktiviert.
- AppRole `privycloud` angelegt.
- Dedizierte Policy `privycloud` erstellt.

Die Policy erlaubt ausschließlich Lesezugriffe auf:

```
path "secret/data/privycloud/ssh/*" { capabilities = ["read"] }
path "secret/data/privycloud/database/*" { capabilities = ["read"] }
path "secret/data/privycloud/application/django" { capabilities = ["read"] }
path "secret/data/privycloud/application/redis" { capabilities = ["read"] }
```

#### OpenBAO-Unterstützte-Geheimnisse
SSH Keys können dort pro RemoteHost verwahrt werden.
Im PrivyCloud Dashboard --> unter "RemoteHost-Verwaltung" kann pro Host über das Feld "Ssh Auth Method" auf "OpenBAO" umgestellt werden.

Wenn PostgreSQL-DB verwendet wird, können die DB-Verbindungsdaten in OpenBAO verwaltet werden.
Dies hat den Vorteil, dass diese dann nicht im Docker Run bzw. in .env stehen müssen.

Der Django SECRET_KEY sowie die REDIS-Verbindungsdaten können ebenfalls aus OpenBAO kommen und müssen dann nicht mehr im Docker Run bzw. in der .env stehen. 


###### SSH-Schlüssel
Die SSH-Schlüssel werden unter eindeutigen Pfaden gespeichert:

```
secret/privycloud/ssh/server01
```

Das SSH-Secret enthält folgende Felder:

| Feld          | Bedeutung                     |
| ------------- |-------------------------------|
| `private_key` | SSH-Private-Key               |
| `username`    | SSH-Benutzername(z.B. deploy) |
| `hostname`    | Zielhost(nur Doku)            |
| `port`        | SSH-Port                      |


###### DB-Verbindungsdaten(PostgreSQL) 
Die DB-Verbindungsdaten(PostgreSQL) werden unter diesem Pfaden gespeichert:

```
secret/privycloud/database/postgres
```

Das DB-Secret enthält folgende Felder:

| Feld          | Bedeutung                    |
|---------------|------------------------------|
| `DB_HOST`     | IP DB-Server                 |
| `DB_NAME`     | DB-Name (z.B. privycloud_db) |
| `DB_PASSWORD` | Passwort                     |
| `DB_PORT`     | Port                         |
| `DB_USER`     | User                         |


###### Django SECRET_KEY
Der Django SECRET_KEY wird unter diesem Pfaden gespeichert:

```
secret/privycloud/application/django
```

Das Django-Secret enthält folgende Felder:

| Feld         | Bedeutung         |
|--------------|-------------------|
| `SECRET_KEY` | django secret key |


###### REDIS Verbindungsdaten
Die REDIS Verbindungsdaten werden unter diesem Pfaden gespeichert:

```
secret/privycloud/application/redis
```

Das Redis-Secret enthält folgende Felder:

| Feld         | Bedeutung           |
|--------------|---------------------|
| `REDIS_SERVER_DB` | redis db (z.B. 0)   |
| `REDIS_SERVER_IP`     | redis ip  |
| `REDIS_SERVER_PORT`     | redis port (z.B. 6379)         |

#### Zugangsdaten und Sicherheit
  
Die Authentifizierung erfolgt über AppRole mit, RoleID, SecretID, TLS-Zertifikatsprüfung anhand einer privaten CA.

Die RoleID wird über die Umgebungsvariable `OPENBAO_ROLE_ID` bereitgestellt.  

Die SecretID wird nicht in der `.env`-Datei gespeichert.  

  
###### Systemd-Betrieb  
  
Die SecretID liegt unter:  

```
/etc/privycloud/openbao_secret_id
```

Sie wird über `LoadCredential` an Gunicorn und Celery übergeben.  

  
###### Manueller Betrieb(runserver_plus)  
  
Die SecretID wird direkt aus derselben geschützten Datei gelesen.  

Dateiberechtigungen:  

```
Eigentümer: root
Gruppe:     user
Rechte:     640
```

Das CA-/Sub-CA -Zertifikatsbundle für TLS liegt unter:  

```
/etc/privycloud/pki/openbao-ca-chain.pem
```

Die TLS-Zertifikatsprüfung ist immer aktiviert.


### PostgreSQL-DB(optional)
Bei Verwendung einer PostgreSQL-DB muss diese entsprechend vorbereitet werden:
> CREATE USER privycloud WITH PASSWORD 'EIN_SICHERES_PASSWORT';
  
> CREATE DATABASE privycloud_db OWNER privycloud;

> GRANT ALL PRIVILEGES ON DATABASE privycloud_db TO privycloud;

> GRANT CONNECT ON DATABASE privycloud_db TO privycloud;

> GRANT USAGE, CREATE ON SCHEMA public TO privycloud; 


## Ziel-Hosts Vorbereitung
> Auf jeden Host auf dem Privycloud Apps bereitstellen soll, sind bestimmte Vorbereitungen notwendig.
> 
> Wenn auch bzw. nur lokal bereitgestellt werden soll, sind diese Schritte analog auch für den lokalen Host durchzuführen.
> 
> Privycloud baut SSH Verbindungen zu den jeweiligen Ziel-Hosts auf. Es gibt keinen eigenen Agenten auf den Systemen.

### SSH-Authentifizierungsmethoden
> Aktuell werden 3 verschiedene SSH-Authentifizierungsmethoden unterstützt (ssh_config, openbao, ssh_keys_in_db). 
#### ssh_config
>Die SSH-Authentifizierungsmethode `ssh_config` nutzt ab v0.1.0  die in `~/.ssh/config` hinterlegten Keys.
> 
>Stelle bei Verwendung dieser Methode sicher, dass der deploy user ein gültiges private Key‑File ohne Passphrase hat, was die Berechtigungen 600 besitzt.
> 
> Bitte beachte, dass diese Methode aufgrund der unverschlüsselten Key-Datei auf dem Dateisystem ein Sicherheitsrisiko darstellt.

#### openbao
> Alternativ dazu kann ab Version v0.2.1 OpenBAO angebunden werden. Siehe [OpenBAO(optional)](#openbaooptional) und [SSH-Schlüssel](#ssh-schlüssel) 

#### ssh_keys_in_db
> Eine weitere Alternative wurde mit v0.2.4 implementiert. Mit der SSH-Authentifizierungsmethode: `ssh_keys_in_db` werden die SSH-Private-Keys als Fernet-verschlüsselte `SSHCredential`-Datensätze in der DB gespeichert. Ein Credential kann mehreren RemoteHosts zugeordnet werden. Mit Passphrase geschützte Keys werden unterstützt.
> 1. Einen Fernet-Schlüssel erzeugen: `python manage.py generate_ssh_encryption_key`.
>
> 2. Den ausgegebenen Schlüssel separat sichern und als `SSH_KEY_ENCRYPTION_KEY` Umgebungsvariable setzen. Der Schlüssel wird nicht in der Datenbank gespeichert.
> **Wichtig**: Ohne denselben `SSH_KEY_ENCRYPTION_KEY` können gespeicherte Credentials nicht entschlüsselt werden. Den Schlüssel daher unabhängig von Datenbank-Backups sichern.
>
> 3. Superuser können die Rotation im Web-UI unter **SSH-Credentials → Fernet-Key rotieren** ausführen. 
> Zuvor einen neuen Key mit `python manage.py generate_ssh_encryption_key` erzeugen und sicher verwahren. 
> Im Formular den bisherigen Key sowie den neuen Key zweimal eingeben. 
>Die Anwendung entschlüsselt zunächst alle Credentials und schreibt die neu verschlüsselten Werte anschließend innerhalb einer Datenbanktransaktion. 
>Kann ein Credential nicht entschlüsselt werden, wird die gesamte Transaktion abgebrochen.
>Nach erfolgreicher Rotation muss `SSH_KEY_ENCRYPTION_KEY` in der Laufzeitumgebung auf den neuen Wert gesetzt und es muss ein Neustart erfolgen. 
>Bis dahin können die laufenden Prozesse die rotierten Credentials nicht mehr verwenden. 
>Die Rotation daher in einem Wartungsfenster durchführen. Der neue Key wird weder in der Datenbank noch durch die Rotationsansicht gespeichert oder ausgegeben.


### Installationen
#### Docker installieren
```bash
sudo apt-get update
sudo apt-get install -y docker.io   # oder: docker-ce für die offizielle Docker‑Repo
```
#### SSH installieren
```bash
sudo apt install ssh
```
#### TOR installieren
```bash
sudo apt install tor
```

### SSH Einrichtung
#### Neuen Benutzer "deploy" erstellen
```bash
sudo adduser --disabled-password --gecos "" deploy
sudo passwd deploy
```

#### Benutzer zur Docker Gruppe hinzufügen
```bash
sudo usermod -aG docker deploy
```

#### Auf dem Master-Host
> Erzeuge den key **OHNE** Passphrase, wenn du SSH-Authentifizierungsmethode `ssh_config` oder `openbao` verwenden möchtest

> Erzeuge den key **MIT** Passphrase, wenn du SSH-Authentifizierungsmethode `ssh_keys_in_db` verwenden möchtest

Key Erzeugung
```bash
ssh-keygen -t ed25519 -C "celery-deploy-key" -f ~/.ssh/deploy_key
```
Du bekommst ~/.ssh/deploy_key (privat) und ~/.ssh/deploy_key.pub (öffentlich)

#### Rechte auf PrivateKey
```bash
chmod 600 ~/.ssh/deploy_key
```

#### Public Key von lokalem System auf den Zielserver kopieren
```bash
ssh-copy-id -i ~/.ssh/deploy_key.pub deploy@<ZIEL_IP>
```

#### ssh Konfiguration auf Zielserver
```bash
sudo nano /etc/ssh/sshd_config
-->Folgende Zeilen sicherstellen (oder hinzufügen):
PubkeyAuthentication yes
PasswordAuthentication no        # optional: Passwort‑Login komplett deaktivieren
PermitRootLogin no                # Root‑Login sperren
UsePAM yes
```

#### Neustart ssh Server auf Zielserver
```bash
sudo systemctl restart ssh.service
```

#### Ggf. Firewall freischalten auf Zielserver
```bash
sudo ufw allow OpenSSH
sudo ufw enable
```

#### Testlogin vom lokalen System
```bash
ssh -i ~/.ssh/deploy_key deploy@<ZIEL_IP>
```

Um systemd-Units nach einem *Boot* ohne User‑Login automatisch zu starten, muss der User **lingering** aktiviert haben:
```bash
sudo loginctl enable-linger deploy
```

#### Für SSH-Authentifizierungsmethode `ssh_keys_in_db` und `openbao` sollte der Private Key jetzt an einem sicheren Ort (z.B. Passwortmanager) gespeichert werden. Anschließen sollte der Privyte Key aus dem Dateisystem gelöscht werden.
#### Folgende Punkte sind nur notwendig bei SSH-Authentifizierungsmethode `ssh_config`.
Auf dem lokalen System: Sicherstellen, dass Python/Celery den Private Key lesen kann

```bash
sudo chown <app_user>:<app_user> ~/.ssh/deploy_key
sudo chmod 600 ~/.ssh/deploy_key
```
ssh Konfiguration auf lokalem System
```bash
nano ~/.ssh/config
```
```bash
Host <ZIEL_IP>
    HostName <ZIEL_IP>
    User deploy
    IdentityFile <PFAD_ZUM_KEY>
```


### Bereinigungsroutine für Datenrückstände
Im Folgenden eine Methode, um Datenrückstände von gelöschten Deployments auf den Ziel-Hosts automatisiert zyklisch zu entfernen. 

***!!! Prüfe und teste das unbedingt, bevor du es einsetzt !!! Es wird unter root ausgeführt und kann bei falscher Konfiguration bzw. Handhabung das komplette System zerstören. Zudem besteht bei falschen Berechtigungen ein Sicherheitsrisiko. Das Skript sollte nicht wie hier beschrieben im home Verzeichnis des deploy Users liegen!!! Im Zweifel entwickel bitte eine eigene/bessere Lösung !!!***  

<details>
<summary>Lösung anzeigen - Verwendung NICHT empfohlen !!</summary>

```bash
sudo nano /home/deploy/cleanup_data_corpses.sh
```

```bash
#!/usr/bin/env bash
# -----------------------------------------------------------------------
# cleanup_data_corpses.sh
#
# Zweck:  Alle Unterverzeichnisse, deren Name mit "delete_me_"
#         beginnt, im Zielverzeichnis entfernen.
#
# Verbesserungen:
#   • Log‑Datei‑Rotation (max. Größe + Anzahl Aufbewahrungs‑Versionen)
#   • Sauberer, sicherer Umgang mit Dateinamen (null‑terminated)
#   • Ausführungs‑ und Rechte‑Sicherheit
#   • Fehlermanagement + Protokollierung
# -----------------------------------------------------------------------

# ------------------------ Konfiguration -------------------------------
TARGET_DIR="/home/deploy"                     # ← Zielverzeichnis anpassen
PREFIX="delete_me_"                           # ← zu löschender Ordner‑Präfix
LOGDIR="/home/deploy"
LOGFILE="${LOGDIR}/cleanup_data_corpses.log"

# Log‑Rotation‑Parameter
LOG_MAX_SIZE=10485760      # 10MiB   → max. Dateigröße vor Rotation
LOG_MAX_FILES=5            # 5 Back‑Up‑Dateien

# Lock‑Datei (nur eine Instanz gleichzeitig)
LOCKFILE="/home/deploy/cleanup_data_corpses.lock"

# -----------------------------------------------------------------------
# Sicherheits‑Checks
# -----------------------------------------------------------------------
# 1. Nur root
if [[ "$(id -u)" -ne 0 ]]; then
    echo "ERROR: Script muss als root ausgeführt werden." >&2
    exit 1
fi

# 2. Zielverzeichnis muss existieren
if [[ ! -d "$TARGET_DIR" ]]; then
    echo "ERROR: Zielverzeichnis $TARGET_DIR existiert nicht." >&2
    exit 1
fi

# 3. Verzeichnisse für Log erzeugen (falls noch nicht vorhanden)
mkdir -p "$LOGDIR" 2>/dev/null
# Lock‑Datei selbst erzeugen (falls sie noch nicht existiert)
touch "$LOCKFILE"
chmod 640 "$LOCKFILE"
chown root:root "$LOCKFILE"

# 4. Log‑Datei initialisieren (falls noch nicht vorhanden)
if [[ ! -f "$LOGFILE" ]]; then
    touch "$LOGFILE"
    chmod 755 "$LOGFILE"
    chown root:root "$LOGFILE"
fi

# -----------------------------------------------------------------------
# Shell‑Einstellungen
# -----------------------------------------------------------------------
set -euo pipefail
IFS=$'\n\t'

# -----------------------------------------------------------------------
# Sperrdatei – verhindert gleichzeitige Ausführungen
# -----------------------------------------------------------------------
exec 200>"$LOCKFILE"
flock -n 200 || {
    echo "$(date '+%Y-%m-%d %H:%M:%S') [WARN] Eine andere Instanz läuft bereits – Abbruch." >>"$LOGFILE"
    exit 0
}

# -----------------------------------------------------------------------
# Log‑Rotation
# -----------------------------------------------------------------------
rotate_log() {
    # Wenn die Log‑Datei größer als LOG_MAX_SIZE ist → Rotation starten
    if [[ -f "$LOGFILE" ]] && [[ $(stat -c%s "$LOGFILE") -ge $LOG_MAX_SIZE ]]; then
        # Lösche die älteste Log‑Version (wenn vorhanden)
        if [[ -f "${LOGFILE}.${LOG_MAX_FILES}" ]]; then
            rm -f "${LOGFILE}.${LOG_MAX_FILES}"
        fi
        # Verschiebe die vorhandenen Dateien
        for ((i=LOG_MAX_FILES-1; i>=1; i--)); do
            if [[ -f "${LOGFILE}.${i}" ]]; then
                mv -f "${LOGFILE}.${i}" "${LOGFILE}.$((i+1))"
            fi
        done
        # Aktuelle Log‑Datei wird zur Version 1
        mv -f "$LOGFILE" "${LOGFILE}.1"
        # Neue, leere Log‑Datei erzeugen
        touch "$LOGFILE"
        chmod 755 "$LOGFILE"
        chown root:root "$LOGFILE"
    fi
}

# -----------------------------------------------------------------------
# Protokollierung
# -----------------------------------------------------------------------
log() {
    rotate_log                 # prüft/rotiert bei Bedarf
    echo "$(date '+%Y-%m-%d %H:%M:%S') $1" >>"$LOGFILE"
}

# -----------------------------------------------------------------------
# Hauptlogik
# -----------------------------------------------------------------------
log "Starte Lösch‑Aufgabe im Verzeichnis: $TARGET_DIR"

# Prüfe, ob überhaupt ein Ordner gefunden wird
if ! find "$TARGET_DIR" -type d -name "$PREFIX*" -print -quit | grep -q . ; then
    log "Keine Ordner mit Präfix '$PREFIX' gefunden."
    exit 0
fi

# Lösche alle gefundenen Ordner
find "$TARGET_DIR" -type d -name "$PREFIX*" -print0 | while IFS= read -r -d '' dir; do
    # Sicherheits‑Check: Pfad muss wirklich im Zielverzeichnis liegen
    case "$dir" in
        "$TARGET_DIR"/*) ;;
        *) 
            log "WARNUNG: Ordner außerhalb des Zielverzeichnisses gefunden: $dir – überspringe!"
            continue
            ;;
    esac

    log "Lösche Ordner: $dir"
    rm -rf -- "$dir"
    log "Erfolgreich gelöscht: $dir"
done

log "Lösch‑Aufgabe abgeschlossen."

# -----------------------------------------------------------------------
# Ende des Skripts
# -----------------------------------------------------------------------
# Lockfile wird automatisch freigegeben, wenn das Skript endet
```
```bash
sudo chmod 700 /home/deploy/cleanup_data_corpses.sh
sudo chown root:root /home/deploy/cleanup_data_corpses.sh
```
```bash
sudo crontab -e
```
```bash
*/5 * * * * /home/deploy/cleanup_data_corpses.sh
```
</details>




### Rootless-NGINX-Service(optional)
> Wird für automatisierte SSL Absicherung privater Clearnet-IP Adressen benötigt.
> 
> Hier ein idempotentes Host-Bootstrap-Skript, das Nginx erkennt bzw. installiert, das Rootless-Verzeichnis und den User-Service einrichtet und die Installation prüft. So muss die manuelle Einrichtung nicht auf jedem RemoteHost erneut von Hand durchgeführt werden.

<details>
<summary>privycloud-nginx-bootstrap.sh</summary>

```bash  
#!/usr/bin/env bash
#
# PrivyCloud Rootless Nginx bootstrap
#
# Supported baseline:
#   - Debian 12/13
#   - Ubuntu 22.04/24.04
#   - Linux Mint 21/22
#   - Other Debian/Ubuntu derivatives with apt, systemd and a compatible Nginx
#
# Run as root:
#   sudo bash privycloud-nginx-bootstrap.sh
#   sudo bash privycloud-nginx-bootstrap.sh --user deploy
#
# This script:
#   - installs the distro Nginx package if it is missing
#   - creates a private Nginx tree owned by the selected user
#   - installs a systemd user service
#   - enables lingering for that user
#   - enables and starts the rootless Nginx service
#
# It deliberately does NOT:
#   - configure or change the firewall
#   - stop/disable the system-wide nginx.service
#   - change Docker port publishing
#   - upload certificates or create per-provision virtual hosts

set -Eeuo pipefail
umask 027

DEPLOY_USER="deploy"
BASE_DIR=""
APT_UPDATE=1

log()  { printf '[privycloud-nginx] %s\n' "$*"; }
warn() { printf '[privycloud-nginx] WARNING: %s\n' "$*" >&2; }
die()  { printf '[privycloud-nginx] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'USAGE'
Usage:
  sudo bash privycloud-nginx-bootstrap.sh [options]

Options:
  --user NAME       Linux account that will own/run Nginx (default: deploy)
  --base-dir PATH   Nginx data directory (default: ~USER/privycloud-nginx)
  --skip-apt-update Skip apt-get update when Nginx needs installing
  -h, --help        Show this help

The script must be run as root. The selected user must already exist.
USAGE
}

while (($#)); do
    case "$1" in
        --user)
            (($# >= 2)) || die "--user requires a value"
            DEPLOY_USER="$2"
            shift 2
            ;;
        --base-dir)
            (($# >= 2)) || die "--base-dir requires a value"
            BASE_DIR="$2"
            shift 2
            ;;
        --skip-apt-update)
            APT_UPDATE=0
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            die "Unknown option: $1"
            ;;
    esac
done

[[ "${EUID}" -eq 0 ]] || die "Run this script as root, e.g. sudo bash $0"
[[ "$DEPLOY_USER" =~ ^[a-z_][a-z0-9_-]*[$]?$ ]] || die "Invalid Linux username: $DEPLOY_USER"

command -v systemctl >/dev/null 2>&1 || die "systemd/systemctl is required."
command -v loginctl  >/dev/null 2>&1 || die "loginctl is required."
command -v getent    >/dev/null 2>&1 || die "getent is required."
command -v runuser   >/dev/null 2>&1 || die "runuser is required."

getent passwd "$DEPLOY_USER" >/dev/null || die "Linux user '$DEPLOY_USER' does not exist. Create it before running this script."

USER_ENTRY="$(getent passwd "$DEPLOY_USER")"
USER_UID="$(cut -d: -f3 <<<"$USER_ENTRY")"
USER_GID="$(cut -d: -f4 <<<"$USER_ENTRY")"
USER_HOME="$(cut -d: -f6 <<<"$USER_ENTRY")"

[[ "$USER_UID" -gt 0 ]] || die "The selected account must not be root."
[[ -n "$USER_HOME" && "$USER_HOME" == /* ]] || die "Could not determine an absolute home directory for '$DEPLOY_USER'."

if [[ -z "$BASE_DIR" ]]; then
    BASE_DIR="${USER_HOME}/privycloud-nginx"
fi
[[ "$BASE_DIR" == /* ]] || die "--base-dir must be an absolute path."
[[ "$BASE_DIR" != "/" ]] || die "Refusing to use / as the Nginx base directory."
[[ "$BASE_DIR" =~ ^/[A-Za-z0-9_./-]+$ ]] || die "--base-dir may contain only letters, numbers, slash, dot, underscore and hyphen."

if [[ ! -r /etc/os-release ]]; then
    die "Cannot identify the operating system (/etc/os-release missing)."
fi
# shellcheck disable=SC1091
. /etc/os-release
OS_ID="${ID:-unknown}"
OS_LIKE="${ID_LIKE:-}"

case " ${OS_ID} ${OS_LIKE} " in
    *debian*|*ubuntu*) ;;
    *) warn "This is not a recognized Debian/Ubuntu-family system (ID=${OS_ID}, ID_LIKE=${OS_LIKE}). Continuing only if apt is available." ;;
esac

command -v apt-get >/dev/null 2>&1 || die "apt-get is required by this bootstrap script."

if ! command -v nginx >/dev/null 2>&1; then
    log "Nginx is not installed."
    if ((APT_UPDATE)); then
        log "Updating apt package indexes..."
        apt-get update
    fi
    log "Installing the distribution Nginx package..."
    DEBIAN_FRONTEND=noninteractive apt-get install -y nginx
fi

NGINX_BIN="$(command -v nginx)"
NGINX_BIN="$(readlink -f "$NGINX_BIN")"
[[ -x "$NGINX_BIN" ]] || die "Nginx binary is not executable: $NGINX_BIN"

NGINX_BUILD_INFO="$("$NGINX_BIN" -V 2>&1 || true)"
if ! grep -q -- '--with-http_ssl_module' <<<"$NGINX_BUILD_INFO"; then
    die "This Nginx build does not advertise --with-http_ssl_module. Install an Nginx package with SSL support."
fi

USER_UNIT_DIR="${USER_HOME}/.config/systemd/user"
UNIT_FILE="${USER_UNIT_DIR}/privycloud-nginx.service"

log "Selected account: ${DEPLOY_USER} (uid=${USER_UID})"
log "Nginx binary: ${NGINX_BIN}"
log "Nginx data directory: ${BASE_DIR}"

# Create directories without changing ownership or permissions outside BASE_DIR.
install -d -o "$DEPLOY_USER" -g "$USER_GID" -m 0700 "$BASE_DIR"
install -d -o "$DEPLOY_USER" -g "$USER_GID" -m 0700 \
    "$BASE_DIR/conf.d" \
    "$BASE_DIR/certs" \
    "$BASE_DIR/logs" \
    "$BASE_DIR/temp" \
    "$BASE_DIR/temp/client_body" \
    "$BASE_DIR/temp/proxy" \
    "$BASE_DIR/temp/fastcgi" \
    "$BASE_DIR/temp/uwsgi" \
    "$BASE_DIR/temp/scgi"

write_if_changed() {
    local target="$1"
    local owner="$2"
    local group="$3"
    local mode="$4"
    local temp_file
    temp_file="$(mktemp)"
    cat >"$temp_file"
    if [[ ! -f "$target" ]] || ! cmp -s "$temp_file" "$target"; then
        install -D -o "$owner" -g "$group" -m "$mode" "$temp_file" "$target"
        log "Updated: $target"
    else
        log "Unchanged: $target"
        chown "$owner:$group" "$target"
        chmod "$mode" "$target"
    fi
    rm -f "$temp_file"
}

write_if_changed "${BASE_DIR}/nginx.conf" "$DEPLOY_USER" "$USER_GID" 0600 <<'NGINX_CONF'
worker_processes auto;

pid logs/nginx.pid;
error_log logs/error.log warn;

events {
    worker_connections 1024;
}

http {
    server_tokens off;

    default_type  application/octet-stream;

    access_log logs/access.log;

    sendfile on;
    keepalive_timeout 65;

    client_body_temp_path temp/client_body;
    proxy_temp_path       temp/proxy;
    fastcgi_temp_path     temp/fastcgi;
    uwsgi_temp_path       temp/uwsgi;
    scgi_temp_path        temp/scgi;

    include conf.d/*.conf;
}
NGINX_CONF

install -d -o "$DEPLOY_USER" -g "$USER_GID" -m 0700 "$USER_UNIT_DIR"

# A user service runs as the logged-in user and does not use a system-wide
# "user" directive. The absolute binary and prefix paths avoid PATH ambiguity.
write_if_changed "$UNIT_FILE" "$DEPLOY_USER" "$USER_GID" 0644 <<UNIT_FILE_CONTENT
[Unit]
Description=PrivyCloud Rootless Nginx TLS Proxy
After=network.target

[Service]
Type=simple
ExecStartPre=${NGINX_BIN} -t -p ${BASE_DIR}/ -c nginx.conf
ExecStart=${NGINX_BIN} -p ${BASE_DIR}/ -c nginx.conf -g "daemon off;"
ExecReload=${NGINX_BIN} -p ${BASE_DIR}/ -c nginx.conf -s reload
ExecStop=${NGINX_BIN} -p ${BASE_DIR}/ -c nginx.conf -s quit
Restart=on-failure
RestartSec=3
TimeoutStopSec=15
UMask=0077

[Install]
WantedBy=default.target
UNIT_FILE_CONTENT

# Validate the complete configuration before attempting to start/reload.
log "Validating Nginx configuration..."
runuser -u "$DEPLOY_USER" -- "$NGINX_BIN" -t -p "${BASE_DIR}/" -c nginx.conf

log "Enabling lingering for ${DEPLOY_USER}..."
loginctl enable-linger "$DEPLOY_USER"

# Enabling linger starts/keeps the user's systemd manager. Wait briefly for its
# runtime directory and bus before issuing systemctl --user commands.
USER_RUNTIME_DIR="/run/user/${USER_UID}"
USER_BUS="${USER_RUNTIME_DIR}/bus"
for _ in $(seq 1 30); do
    if [[ -S "$USER_BUS" ]]; then
        break
    fi
    sleep 1
done
[[ -S "$USER_BUS" ]] || die "The systemd user bus did not become available at ${USER_BUS}. Check user@${USER_UID}.service and logind."

as_deploy_user() {
    runuser -u "$DEPLOY_USER" -- env \
        HOME="$USER_HOME" \
        USER="$DEPLOY_USER" \
        LOGNAME="$DEPLOY_USER" \
        XDG_RUNTIME_DIR="$USER_RUNTIME_DIR" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=${USER_BUS}" \
        systemctl --user "$@"
}

log "Reloading the systemd user manager..."
as_deploy_user daemon-reload

log "Enabling and starting the rootless Nginx service..."
as_deploy_user enable --now privycloud-nginx.service

log "Checking service status..."
as_deploy_user --no-pager --full status privycloud-nginx.service || {
    warn "Service status check failed. Recent journal output:"
    runuser -u "$DEPLOY_USER" -- env \
        HOME="$USER_HOME" \
        XDG_RUNTIME_DIR="$USER_RUNTIME_DIR" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=${USER_BUS}" \
        journalctl --user -u privycloud-nginx.service -n 50 --no-pager || true
    die "Rootless Nginx did not start successfully."
}

log "Bootstrap completed successfully."
cat <<SUMMARY

PrivyCloud rootless Nginx is installed and running.

  User:          ${DEPLOY_USER}
  Base dir:      ${BASE_DIR}
  Config:        ${BASE_DIR}/nginx.conf
  Virtual hosts: ${BASE_DIR}/conf.d/
  Certificates:  ${BASE_DIR}/certs/
  Service:       systemctl --user status privycloud-nginx

Run service commands as ${DEPLOY_USER}:
  systemctl --user status privycloud-nginx
  systemctl --user reload privycloud-nginx
  systemctl --user restart privycloud-nginx
  journalctl --user -u privycloud-nginx -f

The firewall has NOT been changed. Open the required TCP TLS port range
(e.g. 8443-8999) separately according to the host's firewall/network policy.

The system-wide nginx.service, if present, has NOT been stopped or disabled.
SUMMARY

```

</details>

> Kopiere das Skript "privycloud-nginx-bootstrap.sh" auf den RemoteHost und führe es dort aus.
>```bash
>chmod +x privycloud-nginx-bootstrap.sh
>sudo ./privycloud-nginx-bootstrap.sh
>```

> Standardmäßig wird der Benutzer deploy verwendet. Alternativ:
>```bash
>sudo ./privycloud-nginx-bootstrap.sh --user deploy
>```

> Nach erfolgreicher Installation prüfen
> 
> Als Benutzer deploy:
> ```bash
> systemctl --user status privycloud-nginx
>```

> Nginx-Konfiguration testen:
> ```bash
> /usr/sbin/nginx -t \
>  -p /home/deploy/privycloud-nginx/ \
>  -c nginx.conf
>```

> Logs anzeigen:
> ```bash
> journalctl --user -u privycloud-nginx -f
>```



## Betriebsmodus

### Entwickler

#### Repository klonen und einrichten
```bash
sudo apt install git
cd ~
git clone https://github.com/creadesk/PrivyCloud.git
Alternativ:
git clone https://codeberg.org/creadesk/PrivyCloud.git
cd PrivyCloud
mkdir logs
mkdir db
```

#### Virtuelle Umgebung erstellen und aktivieren
```bash
sudo apt install python-is-python3
sudo apt install python3.12-venv
python -m venv .venv
source .venv/bin/activate
```

#### Abhängigkeiten installieren
```bash
pip install -r requirements.txt
```

#### .env-Datei anlegen:

```bash
nano .env
```

```dotenv
# Django SECRET_KEY optional über OpenBAO, alternativ als env
SECRET_KEY='<lange_zufällige_zeichenkette>'
# Nur in Testsystemen auf True setzen
DEBUG=False
ALLOWED_HOSTS=127.0.0.1,localhost
STRING_TO_ADMIN_PAGE=<beliebige_individuelle_zeichenkette>/

# Schalte den IP‑Filter ein/aus
ADMIN_IP_LIMITER_ENABLED=True

# Definiere die zulässigen privaten Netzwerke
PRIVATE_IP_RANGES=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8
# > **Hinweis**: Wenn `PRIVATE_IP_RANGES` leer oder nicht gesetzt ist, wird die Middleware auf die RFC‑1918‑Standardwerte zurückfallen.

# Datenbank - sqlite
DB_ENGINE=django.db.backends.sqlite3
DB_NAME=db/db.sqlite3

# Datenbank - postgres
#DB_ENGINE=django.db.backends.postgresql
# postgres Verbindungsdaten optional über OpenBAO, alternativ als env
#DB_HOST=
#DB_PORT=
#DB_NAME=
#DB_USER=
#DB_PASSWORD=

# Redis
# redis-Verbindungsdaten optional über OpenBAO, alternativ als env
# achtung: aktuell keine Anmeldung unterstützt... Redis nur lokal und mit Firewall betreiben!
#REDIS_SERVER_IP=
#REDIS_SERVER_PORT=
#REDIS_SERVER_DB=

CAPTCHA_TEST_MODE=False

# SSH-Authentifizierungsmethode: openbao
OPENBAO_ENABLED=False
OPENBAO_ROLE_ID=<openbao_role_id>
OPENBAO_URL=https://<openbao_host>:<openbao_port>
OPENBAO_KV_MOUNT=<openbao_mount>
OPENBAO_KV_VERSION=2
OPENBAO_CA_CERT=/etc/privycloud/pki/<openbao_ssl_ca_and_sub_ca_bundle>.pem

# SSH-Authentifizierungsmethode: ssh_keys_in_db
SSH_KEY_ENCRYPTION_KEY=<fernet_key>
```

#### Datenbank migrieren
```bash
python manage.py makemigrations
python manage.py migrate
```

#### Superuser anlegen
```bash
python manage.py createsuperuser
```

#### Server+Celery starten
```bash
python manage.py runserver_plus --addrport 0.0.0.0:8000 --loglevel debug
```

#### Web-Zugriff
User: 
http://127.0.0.1:8000

Flower/Celery:
http://127.0.0.1:5555

**ACHTUNG**: Port 5555/Flower ist durch keinerlei Authentifizierung geschützt. 
Nur lokal betreiben und per Firewall schützen.


#### Unit Tests (Code Testing)
```bash
coverage erase
redis-cli -h <your_redis_host> FLUSHDB # rate-limiting zurücksetzen
coverage run --branch manage.py test # am Ende des Testlaufs muss ein "OK" stehen
coverage report --fail-under=96 # Testabdeckung muss mind. 96% sein
coverage html # htmlcov/index.html wird erzeugt --> kann im Web-Browser aufgerufen werden, um Details zu sehen 
```
#### E2E Tests (Frontend Testing)
```bash
redis-cli -h <your_redis_host> FLUSHDB # rate-limiting zurücksetzen
pytest tests/e2e -m e2e --headed --slowmo 2000 # playwright testet bestimmte Frontend-Aktivitäten
```




### Dienste(systemd)
> Für den Betrieb per systemd sind 2 Dienste erforderlich. Ein Dienst für Celery und ein Dienst für Gunicorn. ***ACHTUNG: Betreibe die Dienste niemals ohne zusätzliche Schutzmaßnahmen im Internet. Beachte, dass Flower einen völlig ungeschützten Port 5555 öffnet.*** 

#### Celery
```bash
sudo nano /etc/systemd/system/celery_privycld.service
```
Inhalt:
```systemd
[Unit]
Description=Celery Worker for PrivyCloud
After=network.target

[Service]
Type=simple
User=<app_user>
Group=<app_group>
Environment="DJANGO_SETTINGS_MODULE=core.settings"
WorkingDirectory=<pfad_zum_projekt>
ExecStart=<pfad_zum_projekt>/.venv/bin/celery -A core worker --beat --loglevel debug --concurrency 2 --without-gossip --without-mingle --logfile <pfad_zum_projekt>/logs/celery.log
Restart=always
RestartSec=5
LoadCredential=openbao_secret_id:/etc/privycloud/openbao_secret_id #nur, wenn OpenBAO verwendet werden soll

[Install]
WantedBy=multi-user.target
```
Dienst aktivieren und starten:
```bash
sudo systemctl enable celery_privycld.service
sudo systemctl daemon-reload
sudo systemctl restart celery_privycld.service
```
Prüfung logs:
```bash
sudo journalctl -xe -u celery_privycld.service
```

#### Gunicorn
```bash
sudo nano /etc/systemd/system/gunicorn_privycld.service
```
Inhalt:
```systemd
[Unit]
Description=gunicorn daemon for PrivyCloud
After=network.target celery_privycld.service

[Service]
User=<app_user>
Group=<app_group>
WorkingDirectory=<pfad_zum_projekt>
ExecStart=<pfad_zum_projekt>/.venv/bin/gunicorn --timeout 550 --workers 3 --bind 0.0.0.0:8000 core.wsgi:application
LoadCredential=openbao_secret_id:/etc/privycloud/openbao_secret_id #nur, wenn OpenBAO verwendet werden soll

[Install]
WantedBy=multi-user.target
```
Dienst aktivieren und starten:
```bash
sudo systemctl enable gunicorn_privycld.service
sudo systemctl daemon-reload
sudo systemctl restart gunicorn_privycld.service
```
Prüfung logs:
```bash
sudo journalctl -xe -u gunicorn_privycld.service
```

### Docker
### Voraussetzungen
Die relevanten Schritte aus Kapitel [Voraussetzungen](#voraussetzungen) und [Ziel-Hosts Vorbereitung](#ziel-hosts-vorbereitung) müssen entsprechend durchgeführt werden.

User in Docker Gruppe aufnehmen
```bash
sudo usermod -aG docker $USER
sudo reboot
```

Das Docker-Image kann entweder selbst aus dem Repository erstellt, oder von einer Container-Registry heruntergeladen werden.

### Image lokal erstellen 
```bash
sudo apt install -y docker.io
sudo apt install -y docker-buildx
sudo apt install -y git
git clone https://github.com/creadesk/PrivyCloud.git
Alternativ:
git clone https://codeberg.org/creadesk/PrivyCloud.git
cd PrivyCloud
DOCKER_BUILDKIT=1 docker build -t privycloud:latest .

```
### (Alternativ)Image herunterladen
```bash
mkdir PrivyCloud
cd PrivyCloud
docker pull ghcr.io/creadesk/privycloud:latest
Alternativ:
docker pull codeberg.org/creadesk/privycloud:latest
```
### Verzeichnisse anlegen
```bash
mkdir -p ./zdockerdata/media
mkdir -p ./zdockerdata/logs
mkdir -p ./zdockerdata/db
mkdir -p ./zdockerdata/temp/tls
```

### Beispielkonfigurationen
#### Modus: sqlite-DB + ssh_auth_method=`ssh_config`
Keine besonderen Voraussetzungen notwendig.
```bash
docker run -d \
  --name "privycloud" \
  --restart unless-stopped \
  -p 8000:8000 \
  -p 5555:5555 \
  -v "$(pwd)/zdockerdata/media:/app/media" \
  -v "$(pwd)/zdockerdata/logs:/app/logs" \
  -v "$(pwd)/zdockerdata/db:/app/db" \
  -v "$(pwd)/zdockerdata/temp/tls:/temp/tls" \
  -v ~/.ssh:/home/$(id -un)/.ssh:ro \
  -e HOST_UID=$(id -u) \
  -e HOST_GID=$(id -g) \
  -e HOST_UNAME=$(id -un) \
  -e HOST_GNAME=$(id -gn) \
  -e DJANGO_SUPERUSER_USERNAME=<geheim> \
  -e DJANGO_SUPERUSER_PASSWORD=<geheim> \
  -e SECRET_KEY=django-insecure-<geheime_lange_zeichenkette> \
  -e STRING_TO_ADMIN_PAGE=<individuelle_zeichenkette> \
  -e DEBUG=false \
  -e ALLOWED_HOSTS=127.0.0.1,localhost \
  -e ADMIN_IP_LIMITER_ENABLED=True \
  -e PRIVATE_IP_RANGES=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8 \
  -e DB_ENGINE=django.db.backends.sqlite3 \
  -e DB_NAME=db/db.sqlite3 \
  -e REDIS_SERVER_IP=<ip_redis_server> \
  -e REDIS_SERVER_PORT=<port_redis_server> \
  -e REDIS_SERVER_DB=<db_redis_server> \
  -e USER_RATELIMIT_PER_HOUR=200 \
  -e IP_RATELIMIT_PER_MINUTE=10 \
  <docker_image_name>
```
#### Modus: Postgres-DB + ssh_auth_method=`ssh_keys_in_db`
Voraussetzungen: 
- PostgreSQL-DB, siehe  [PostgreSQL-DB](#postgresql-dboptional)
```bash
docker run -d \
  --name "privycloud" \
  --restart unless-stopped \
  -p 8000:8000 \
  -p 5555:5555 \
  -v "$(pwd)/zdockerdata/media:/app/media" \
  -v "$(pwd)/zdockerdata/logs:/app/logs" \
  -v "$(pwd)/zdockerdata/db:/app/db" \
  -v "$(pwd)/zdockerdata/temp/tls:/temp/tls" \
  -e SSH_KEY_ENCRYPTION_KEY=<fernet_key>
  -e HOST_UID=$(id -u) \
  -e HOST_GID=$(id -g) \
  -e HOST_UNAME=$(id -un) \
  -e HOST_GNAME=$(id -gn) \
  -e DJANGO_SUPERUSER_USERNAME=<geheim> \
  -e DJANGO_SUPERUSER_PASSWORD=<geheim> \
  -e SECRET_KEY=django-insecure-<geheime_lange_zeichenkette> \
  -e STRING_TO_ADMIN_PAGE=<individuelle_zeichenkette> \
  -e DEBUG=false \
  -e ALLOWED_HOSTS=127.0.0.1,localhost \
  -e ADMIN_IP_LIMITER_ENABLED=True \
  -e PRIVATE_IP_RANGES=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8 \
  -e DB_ENGINE=django.db.backends.postgresql \
  -e DB_NAME=<postgres_db_name> \
  -e DB_HOST=<postgres_db_host> \
  -e DB_PORT=<postgres_db_port> \
  -e DB_USER=<postgres_db_user> \
  -e DB_PASSWORD=<postgres_db_password> \
  -e REDIS_SERVER_IP=<ip_redis_server> \
  -e REDIS_SERVER_PORT=<port_redis_server> \
  -e REDIS_SERVER_DB=<db_redis_server> \
  -e USER_RATELIMIT_PER_HOUR=200 \
  -e IP_RATELIMIT_PER_MINUTE=10 \
  <docker_image_name>
```

#### Modus: Postgres-DB + ssh_auth_method=`openbao`
Voraussetzungen: 
- [PostgreSQL-DB](#postgresql-dboptional)
- [OpenBAO](#openbaooptional)
```bash
docker run -d \
  --name "privycloud" \
  --restart unless-stopped \
  -p 8000:8000 \
  -p 5555:5555 \
  -v "$(pwd)/zdockerdata/media:/app/media" \
  -v "$(pwd)/zdockerdata/logs:/app/logs" \
  -v "$(pwd)/zdockerdata/db:/app/db" \
  -v "$(pwd)/zdockerdata/temp/tls:/temp/tls" \
  -v /etc/privycloud/openbao_secret_id:/etc/privycloud/openbao_secret_id:ro \
  -v /etc/privycloud/pki/openbao-ca-chain.pem:/etc/privycloud/pki/openbao-ca-chain.pem:ro \
  -e HOST_UID=$(id -u) \
  -e HOST_GID=$(id -g) \
  -e HOST_UNAME=$(id -un) \
  -e HOST_GNAME=$(id -gn) \
  -e DJANGO_SUPERUSER_USERNAME=<geheim> \
  -e DJANGO_SUPERUSER_PASSWORD=<geheim> \
  -e STRING_TO_ADMIN_PAGE=<individuelle_zeichenkette> \
  -e DEBUG=false \
  -e ALLOWED_HOSTS=127.0.0.1,localhost \
  -e ADMIN_IP_LIMITER_ENABLED=True \
  -e PRIVATE_IP_RANGES=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8 \
  -e DB_ENGINE=django.db.backends.postgresql \
  -e USER_RATELIMIT_PER_HOUR=200 \
  -e IP_RATELIMIT_PER_MINUTE=10 \
  -e OPENBAO_ENABLED=True \
  -e OPENBAO_URL=https://<openbao_host>:<openbao_port> \
  -e OPENBAO_ROLE_ID=<openbao_role_id> \
  -e OPENBAO_KV_MOUNT=<openbao_mount> \
  -e OPENBAO_KV_VERSION=2 \
  -e OPENBAO_CA_CERT=/etc/privycloud/pki/<openbao_ssl_ca_and_sub_ca_bundle>.pem \
  <docker_image_name>
```

