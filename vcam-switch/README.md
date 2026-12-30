# `vcam-switch` — Commutateur de Caméra Virtuelle CLI (Windows, Linux, macOS)

Un outil **en ligne de commande** avec un menu de secours sous Windows, écrit en Python, conçu pour **projeter une vidéo en boucle** (ou image, écran, pause) comme caméra virtuelle dans vos réunions (**Zoom, Google Meet, Microsoft Teams, Discord…**) et **basculer instantanément vers votre caméra réelle** via un raccourci global (`Ctrl+Alt+4`) ou une commande simple (`vcam toggle`).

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

### Windows — garder la main si le clavier ne répond plus

Après la mise à jour, arrêtez VCam hors réunion, puis exécutez `python -m pip install -e .` dans le dossier `vcam-switch` avec votre environnement Python activé. Cette commande installe aussi le menu Windows. Relancez ensuite VCam. Utilisez le dossier source de la branche `main`, car l'archive `vcam-switch.zip` à la racine est ancienne.

| Situation | Action |
| --- | --- |
| `Ctrl+Alt+4` ne répond plus | Essayez **Maj+F9**. Ce deuxième raccourci global reste actif en même temps que le premier. Les deux peuvent ouvrir la caméra réelle. |
| Plus aucun raccourci ne fonctionne | Faites un **clic droit sur la caméra bleue** près de l'horloge, éventuellement dans les icônes masquées. Choisissez **Caméra réelle**, **Contenu** ou **Pause**. Un clic gauche seul ne déclenche rien. |
| Le menu est absent | Utilisez `vcam cam`, `vcam content`, `vcam black` ou `vcam toggle` dans un autre terminal. Le tableau de bord au premier plan accepte aussi Espace. |
| Un raccourci est refusé | VCam retente automatiquement chaque réservation refusée toutes les deux secondes, y compris après un refus total. Les raccourcis déjà acquis restent en place. |
| Windows annonce un enregistrement, mais rien ne se passe | Choisissez **Réenregistrer les raccourcis** dans le menu ou exécutez `vcam rebind`. Cette action redemande toutes les combinaisons actuellement configurées, sans relancer la caméra. Vérifiez ensuite `vcam status` et testez la bascule. |

En mode Windows natif (`auto` ou `win32`), VCam utilise uniquement `RegisterHotKey`. Il ne lance pas un second écouteur global quand une autre application occupe une combinaison. Le mode explicite `pynput` reste disponible sans la reprise native. En mode OBS, le menu ne propose pas Pause, car aucune scène noire n'est garantie.

**Configuration facultative.** Modifiez ces entrées dans les sections existantes de `config.toml`, puis relancez VCam pour relire le fichier.

```toml
[general]
windows_tray = true

[hotkeys]
backend = "auto"
toggle = "ctrl+alt+4"
toggle_backup = "shift+f9"
```

Choisissez une combinaison inutilisée par vos autres logiciels. Utilisez `toggle_backup = ""` pour libérer Maj+F9 ou `windows_tray = false` pour masquer le menu. Désactiver `toggle` désactive aussi la bascule de secours. L'option `--no-hotkeys` laisse le menu et les commandes du terminal disponibles.

**Registre et limites.** `vcam doctor` consulte la valeur Windows `Scancode Map` en lecture seule. Pendant la diffusion, `vcam status` signale les changements observés et les actions potentiellement touchées. Une modification peut nécessiter un redémarrage de Windows pour prendre effet. Les autres outils de remappage peuvent agir sans modifier cette valeur. Aucune frappe n'est enregistrée dans un journal. Un enregistrement accepté par Windows ne prouve pas que la touche physique parviendra à VCam. La récupération du raccourci dépend de sa disponibilité. Le menu et les commandes locales restent indépendants du clavier global tant que le moteur et la session sont accessibles.

**Vérification hors réunion.** Lancez `vcam start --dummy -c black --bg` puis `vcam status`. Contrôlez les deux lignes de bascule et le menu. Utilisez **Pause** puis **Contenu** et vérifiez l'état affiché après chaque action. Terminez par `vcam stop`. Le mode `--dummy` simule la sortie, mais une demande de caméra réelle peut ouvrir la webcam. Pour tester un conflit sans ouvrir la webcam ni modifier le registre, installez `python -m pip install -e ".[dev]"` et lancez `python -m pytest tests/test_windows_controls.py` sur Windows.

Références Microsoft · [Réservation des raccourcis](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey) · [Réaffectation des touches](https://learn.microsoft.com/en-us/previous-versions/windows/hardware/hid/keyboard-and-mouse-class-drivers#scan-code-mapper-for-keyboards)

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
