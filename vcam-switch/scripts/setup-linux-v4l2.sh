#!/usr/bin/env bash
# Installe et configure le module noyau v4l2loopback sur Linux pour vcam-switch
# Fonctionne sans lancer OBS (compatible Chrome/Google Meet, Zoom, Discord, Firefox).

set -euo pipefail

VIDEO_NR="${1:-10}"
CARD_LABEL="${2:-VCam Switch}"

echo "=== Configuration v4l2loopback pour vcam-switch ==="
echo "Périphérique cible : /dev/video${VIDEO_NR} (Nom : ${CARD_LABEL})"

if command -v apt-get >/dev/null 2>&1; then
    echo "[1/4] Installation des paquets Debian/Ubuntu..."
    sudo apt-get update
    sudo apt-get install -y v4l2loopback-dkms v4l2loopback-utils v4l-utils
elif command -v dnf >/dev/null 2>&1; then
    echo "[1/4] Installation des paquets Fedora..."
    sudo dnf install -y v4l2loopback v4l-utils
elif command -v pacman >/dev/null 2>&1; then
    echo "[1/4] Installation des paquets Arch Linux..."
    sudo pacman -S --needed --noconfirm v4l2loopback-dkms v4l-utils
else
    echo "Gestionnaire de paquets non reconnu. Installez manuellement v4l2loopback-dkms."
    exit 1
fi

echo "[2/4] Rechargement du module noyau avec exclusive_caps=1..."
if lsmod | grep -q '^v4l2loopback'; then
    sudo modprobe -r v4l2loopback || echo "Attention: impossible de décharger v4l2loopback (peut-être utilisé par une app)."
fi

sudo modprobe v4l2loopback \
    devices=1 \
    video_nr="${VIDEO_NR}" \
    card_label="${CARD_LABEL}" \
    exclusive_caps=1

echo "[3/4] Configuration persistante au démarrage..."
echo "v4l2loopback" | sudo tee /etc/modules-load.d/v4l2loopback.conf >/dev/null
printf 'options v4l2loopback devices=1 video_nr=%s card_label="%s" exclusive_caps=1\n' \
    "${VIDEO_NR}" "${CARD_LABEL}" | sudo tee /etc/modprobe.d/v4l2loopback.conf >/dev/null

if command -v update-initramfs >/dev/null 2>&1; then
    sudo update-initramfs -u || true
elif command -v dracut >/dev/null 2>&1; then
    sudo dracut -f || true
fi

echo "[4/4] Ajout de l'utilisateur courant (${USER}) au groupe video..."
sudo usermod -aG video "${USER}"

echo ""
echo "Terminé ! Périphériques vidéo détectés :"
v4l2-ctl --list-devices || ls -la /dev/video*
echo ""
echo "Conseil : lancez maintenant 'vcam doctor' pour tout vérifier."
echo "Note Secure Boot : si modprobe a échoué avec 'Required key not available', enrôlez la clé MOK DKMS ou désactivez Secure Boot."
