# `vcam-switch` — Commutateur de Caméra Virtuelle CLI (Windows, Linux, macOS)

Un outil **100 % terminal** (sans interface graphique), écrit en Python, conçu pour **projeter une vidéo en boucle** (ou image, écran, pause) comme caméra virtuelle dans vos réunions (**Zoom, Google Meet, Microsoft Teams, Discord…**) et **basculer instantanément vers votre caméra réelle** via un raccourci global (`Ctrl+Alt+4`) ou une commande simple (`vcam toggle`).

### Points forts
- **Économe en RAM (~60–140 Mo)** : fonctionne **sans lancer OBS Studio** en mode par défaut (contre 400–900 Mo avec OBS ouvert).
- **Mode Cold par défaut (confidentialité maximale)** : tant que votre vidéo tourne en boucle, la webcam physique reste **fermée (LED éteinte)**. Dès que vous appuyez sur `Ctrl+Alt+4`, la webcam se réveille en arrière-plan sans geler la réunion ; au retour sur la vidéo, la webcam est libérée aussitôt.
- **Vidéo & GIF en boucle fluides** : respect du FPS natif de la vidéo, rembobinage sans fuite mémoire, redimensionnement automatique (`fit` / `cover` / `stretch`) sur un canevas fixe (1280×720 @ 30 FPS par défaut).
- **Multiplateforme** :
  - **Windows 10/11** : pilote DirectShow **Unity Capture** (sans OBS) ou pilote **OBS Virtual Camera** *(sans ouvrir OBS)* + raccourcis natifs Win32 `RegisterHotKey` (zéro admin) + ouverture webcam rapide DirectShow (`CAP_DSHOW`).
  - **Linux (X11 & Wayland)** : module noyau **`v4l2loopback`** *(sans lancer votre AppImage OBS)* + raccourcis X11 / `evdev` / portail XDG / raccourci bureau vers `vcam toggle`.
  - **macOS 13+** : extension CMIO OBS 30+ *(OBS fermé)*.
- **Mode Hybride OBS (`--obs`)** : si vous lancez ponctuellement OBS (ou votre AppImage OBS avec WebSocket v5 activé), vous gardez exactement les mêmes commandes et raccourcis.

---

## 1. Installation rapide

### Prérequis Python (Windows & Linux)
Python **3.11+** (recommandé : 3.12). Depuis le dossier `vcam-switch/` :

```bash
# Option A (recommandée avec uv, ultra-rapide)
uv venv
# Linux / macOS :
source .venv/bin/activate
# Windows PowerShell :
.\.venv\Scripts\Activate.ps1

uv pip install -e .
```

Ou avec `pip` classique :
```bash
python -m venv .venv
# Activer .venv puis :
pip install -e .
```

> **Extras optionnels** (à installer seulement si nécessaire) :
> - Pilotage OBS WebSocket : `pip install -e ".[obs]"`
> - Capture d'écran : `pip install -e ".[screen]"` (et `".[win-screen]"` pour DXcam sur Windows)
> - Raccourcis Wayland directs (`evdev` / XDG Portal) : `pip install -e ".[wayland]"`
> - Notifications bureau riches : `pip install -e ".[notify]"`

---

## 2. Prérequis système (à faire UNE SEULE FOIS)

### Sur Windows 10 / 11
Dans un terminal **PowerShell Administrateur**, lancez le script fourni :
```powershell
# Vérifie si OBS Virtual Camera ou Unity Capture est déjà prêt :
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows-driver.ps1

# Pour installer Unity Capture (recommandé : léger, 100 % sans OBS) :
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows-driver.ps1 -InstallUnityCapture
```
> Si OBS Studio est déjà installé sur votre Windows, `vcam` détectera automatiquement son pilote DirectShow et **n'aura pas besoin qu'OBS soit lancé**.

### Sur Linux (Ubuntu, Debian, Fedora, Arch)
```bash
bash scripts/setup-linux-v4l2.sh
```
Ce script installe `v4l2loopback-dkms`, crée `/dev/video10` nommé **`VCam Switch`** avec `exclusive_caps=1` (indispensable pour Chrome/Google Meet/Zoom) et le rend persistant au démarrage. **Vous n'avez plus besoin de lancer l'AppImage OBS** en mode autonome.

### Vérifier que tout est prêt
```bash
vcam doctor
vcam devices
```

---

## 3. Configuration initiale (30 secondes)

```bash
vcam init
```
Cela crée votre `config.toml` (chemin vidéo en boucle par défaut, webcam réelle, mode Cold, raccourci `ctrl+alt+4`).

---

## 4. Commandes quotidiennes (simples et rapides)

### Démarrer avant une réunion
```bash
# Lancer avec votre vidéo en boucle (tableau de bord live dans le terminal)
vcam start -c ma_video.mp4

# Ou lancer en arrière-plan (démon) pour libérer le terminal
vcam start -c ma_video.mp4 --bg
```
Ensuite, dans **Zoom / Google Meet / Teams / Discord**, sélectionnez la caméra virtuelle (**`Unity Video Capture`**, **`OBS Virtual Camera`** ou **`VCam Switch`**).

### Basculer pendant la réunion
- **Raccourci global** : appuyez sur **`Ctrl+Alt+4`** depuis n'importe quelle fenêtre (Zoom, Chrome, Teams…).
- **Ou depuis n'importe quel terminal** :

| Commande | Effet |
| :--- | :--- |
| `vcam toggle` | **Bascule Contenu ↔ Caméra réelle** (mode Cold : coupe la LED au retour sur la vidéo) |
| `vcam cam` | Passe directement sur la **webcam réelle** |
| `vcam content` | Revient sur la vidéo en boucle configurée |
| `vcam content autre.mp4` | **Change la vidéo (ou image) à chaud** sans couper la réunion |
| `vcam black` | Affiche un écran **PAUSE** immédiat (et coupe la webcam) |
| `vcam flip` | Active/désactive le miroir horizontal sur la source active |
| `vcam status` | Affiche la source active, le FPS réel, l'état LED et la RAM |
| `vcam stop` | Arrête proprement la caméra virtuelle |

> **Touches rapides en mode premier plan (`vcam start`)** :
> `[Espace]` Basculer · `[1]` Webcam réelle · `[2]` Contenu · `[b]` Pause/Noir · `[f]` Miroir · `[q]` Quitter

### Note Linux Wayland (GNOME / KDE / Hyprland)
Sous Wayland, le moyen le plus fiable (zéro droit spécial) est d'associer le raccourci système **`Ctrl+Alt+4`** à la commande `vcam toggle` dans les paramètres clavier de votre bureau (ou d'installer `.[wayland]` et rejoindre le groupe `input` pour `evdev`).

### Utiliser ponctuellement votre AppImage OBS (`--obs`)
Si vous souhaitez un jour utiliser vos scènes OBS :
1. Dans OBS : *Outils → Paramètres du serveur WebSocket* → Activer (port `4455`).
2. Lancez : `vcam start --obs` (les commandes `vcam toggle`, `vcam cam`, `vcam content NomScene` et `Ctrl+Alt+4` piloteront alors directement vos scènes et la Virtual Camera d'OBS).

---

## 5. Astuces visioconférence
- **Effet miroir** : Google Meet, Zoom et Teams inversent uniquement *votre aperçu local* ; vos interlocuteurs voient votre vidéo à l'endroit. Ne cochez `flip` que si votre vidéo source est elle-même inversée.
- **Ordre de démarrage Linux** : avec `exclusive_caps=1`, lancez toujours `vcam start` *avant* d'ouvrir la sélection caméra dans Chrome/Zoom.
- **Mode Warm ponctuel** : si vous avez besoin d'une bascule < 35 ms (au prix de la LED allumée en continu), passez `--warm` à `vcam start`.
