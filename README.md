# VCam Switch pour Windows

1. [Téléchargez le dépôt complet](https://github.com/Roronoa-Donald/videoss/archive/refs/heads/main.zip) et extrayez-le dans un dossier accessible en écriture. L’ancienne archive interne `vcam-switch.zip` ne contient pas le lanceur.
2. Placez **un seul fichier MP4** à côté de `Lancer-VCam.ps1`. Son nom est libre. Les sous-dossiers sont ignorés.
3. Double-cliquez sur **`Lancer-VCam.cmd`**. Le premier lancement demande une connexion Internet. Si Python ou le pilote manque, le script propose l’installation par WinGet. Windows peut demander une autorisation pour installer OBS Studio.
4. Attendez la confirmation de diffusion, puis sélectionnez la caméra indiquée dans Meet, Teams, Zoom ou Discord. Vous pouvez fermer le terminal. Laissez la sortie caméra virtuelle d’OBS désactivée dans OBS pendant l’utilisation de VCam.

La vidéo tourne en boucle. La webcam physique reste fermée jusqu’à la bascule. Les raccourcis par défaut sont **Ctrl+Alt+4** et **Maj+F9**. Le clic droit sur l’icône bleue près de l’horloge permet de changer de source et d’arrêter la diffusion.

## Commandes PowerShell

Depuis la racine du dépôt, lancez la commande correspondant à l’action voulue.

| Action | Commande |
| --- | --- |
| Installer et diffuser | `.\Lancer-VCam.ps1` |
| Tester le MP4 en mémoire, sans webcam ni diffusion | `.\Lancer-VCam.ps1 -Test` |
| Vérifier la source, les images par seconde et les raccourcis | `.\Lancer-VCam.ps1 -Etat` |
| Arrêter le moteur VCam de la session | `.\Lancer-VCam.ps1 -Arreter` |

Le lanceur réutilise son environnement Python `.venv-vcam`. Il conserve les raccourcis personnalisés et laisse le fichier de configuration intact. Une session qui diffuse déjà le même MP4 reste active. Pour changer de vidéo, arrêtez VCam, remplacez le MP4 et relancez le script.

En cas de blocage de PowerShell, vérifiez la provenance de l’archive avant de l’ouvrir. Sur un poste administré, respectez la politique d’exécution de l’organisation. En l’absence de WinGet, installez [Python 64 bits, version 3.11 ou supérieure](https://www.python.org/downloads/windows/) et, si nécessaire, [OBS Studio](https://obsproject.com/). Si la caméra OBS est absente après installation, consultez [la procédure officielle de réparation](https://obsproject.com/kb/virtual-camera-troubleshooting).

[Documentation complète de VCam Switch](vcam-switch/README.md)
