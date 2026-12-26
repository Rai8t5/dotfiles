# base + AUR helper (yay)
sudo pacman -Syu --needed git base-devel
git clone https://aur.archlinux.org/yay-bin.git /tmp/yay-bin
cd /tmp/yay-bin && makepkg -si --noconfirm

# clone your backup
git clone https://github.com/<YOUR_GITHUB_USERNAME>/dotfiles.git ~/dotfiles

# install only these apps
sudo pacman -S --needed firefox steam pcmanfm-qt libreoffice-fresh
yay -S --needed oneclient-bin

# restore themes + wallpapers + configs (LXQt/GTK/Openbox/Hypr/Waybar/rofi/kitty/fontconfig)
mkdir -p ~/.config ~/.local/share ~/.local/bin ~/Pictures
cp -a ~/dotfiles/home/.config/. ~/.config/
cp -a ~/dotfiles/home/.local/share/. ~/.local/share/
cp -a ~/dotfiles/home/.local/bin/. ~/.local/bin/
cp -a ~/dotfiles/home/Pictures/wallpapers ~/Pictures/
chmod +x ~/.local/bin/* 2>/dev/null || true

# restore Jarvis
cp -a ~/dotfiles/home/Jarvis ~/Jarvis
[ -d ~/dotfiles/home/.config/jarvis ] && cp -a ~/dotfiles/home/.config/jarvis ~/.config/

# restore SDDM theme + config (login screen)
sudo mkdir -p /etc/sddm.conf.d /usr/share/sddm/themes
sudo cp -a ~/dotfiles/system/etc/sddm.conf.d/. /etc/sddm.conf.d/
sudo cp -a ~/dotfiles/system/usr/share/sddm/themes/. /usr/share/sddm/themes/

# refresh font cache
fc-cache -f ~/.local/share/fonts
Notes: oneclient-bin comes from AUR (needs yay). Jarvis was copied without its .venv/models — recreate its venv and re-download models on the new machine as you did before. For Steam on fresh Arch, enable the multilib repo in /etc/pacman.conf first if pacman can't find it.
