#!/usr/bin/env bash
# Prepares this computer for the browser of fsh: Google Chrome from Google's own package, a screen without a monitor, and a user name of
# its own for the browser. For the owner of the computer only: no agent and no test runs it for real.
#
#   bash scripts/setup_browser.sh                          shows every step and changes nothing
#   sudo bash scripts/setup_browser.sh --do-it             does them; a second run does only what is missing
#   bash scripts/setup_browser.sh --take-back              shows the way back; with sudo and --do-it it goes it
set -euo pipefail

NAME=fsh-browser
KEY=EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 # Google's signing key for Linux packages: https://www.google.com/linuxrepositories/
KEYRING=/usr/share/keyrings/fsh-google-chrome.gpg
SOURCE=/etc/apt/sources.list.d/fsh-google-chrome.list
CHROME_DEFAULTS=/etc/default/google-chrome
RECORD=/var/lib/fsh-browser-setup/made # what this script made, one word per line: the way back removes nothing else

DO_IT=no
TAKE_BACK=no
for word in "$@"; do
    case "$word" in
        --do-it) DO_IT=yes ;;
        --take-back) TAKE_BACK=yes ;;
        *) sed -n '2,7s/^# \{0,1\}//p' "$0" >&2; exit 2 ;;
    esac
done

stop() { echo "Stopped: $1" >&2; exit 1; }
made() { [ -f "$RECORD" ] && grep -qx "$1" "$RECORD"; }
record() { mkdir -p "$(dirname "$RECORD")"; made "$1" || echo "$1" >>"$RECORD"; }
forget() { sed -i "/^$1\$/d" "$RECORD"; }
installed() { [ "$(dpkg-query -W -f '${db:Status-Status}' "$1" 2>/dev/null)" = installed ]; }

# A step is a function. What is shown is its own text, so it is what runs.
step() {
    echo
    echo "== $1"
    declare -f "$2" | sed '1,2d;$d'
    if [ "$DO_IT" = yes ]; then "$2"; fi
}

# --- the steps -------------------------------------------------------------------------------------------------

chrome_source() {
    record chrome
    folder=$(mktemp -d)
    curl --proto '=https' --tlsv1.2 --fail --silent --show-error --output "$folder/key" https://dl.google.com/linux/linux_signing_key.pub
    gpg --homedir "$folder" --batch --quiet --import "$folder/key" || true
    found=$(gpg --homedir "$folder" --batch --with-colons --list-keys "$KEY" | awk -F: '$1 == "pub" { next_is_it = 1 } $1 == "fpr" && next_is_it { print $10; next_is_it = 0 }')
    [ "$found" = "$KEY" ] || stop "the key from dl.google.com is not Google's signing key $KEY"
    gpg --homedir "$folder" --batch --export "$KEY" >"$KEYRING"
    chmod 0644 "$KEYRING"
    rm -r "$folder"
    echo "deb [arch=amd64 signed-by=$KEYRING] https://dl.google.com/linux/chrome/deb/ stable main" >"$SOURCE"
    [ -e "$CHROME_DEFAULTS" ] || touch "$CHROME_DEFAULTS" # then the package adds no second source of its own
}

chrome_package() {
    apt-get update
    apt-get install --yes google-chrome-stable
}

screen_xvfb() {
    record xvfb
    apt-get install --yes xvfb
}

picture_x11vnc() {
    record x11vnc
    apt-get install --yes x11vnc
}

user_name() {
    record user
    useradd --create-home --shell /bin/bash --comment "the browser of fsh" "$NAME" # no password: nobody logs in with this name
    chmod 0700 "$(getent passwd "$NAME" | cut -d: -f6)"
}

# --- the way back ----------------------------------------------------------------------------------------------

without_user_name() {
    userdel "$NAME" # without --remove: its folder stays
    forget user
}

without_chrome() {
    apt-get remove --yes google-chrome-stable
    rm -f "$SOURCE" "$KEYRING"
    forget chrome
}

without_xvfb() {
    apt-get remove --yes xvfb
    forget xvfb
}

without_x11vnc() {
    apt-get remove --yes x11vnc
    forget x11vnc
}

# --- can the agent get past the user name? -----------------------------------------------------------------------

warnings() {
    local agent="${SUDO_USER:-$(id -un)}" groups found=no
    local as=()
    if [ "$(id -u)" = 0 ] && [ "$agent" != root ]; then as=(runuser -u "$agent" --); fi
    groups=" $(id -nG "$agent") "
    echo
    echo "A user name of its own protects the login only when the agent's user cannot become root or \"$NAME\" without a password."
    echo "Looked at for the user \"$agent\"; if your agents run under another name, call this script from there:"
    if [ "$agent" = root ]; then
        echo "WARNING: this user is root, and root reads every folder."
        found=yes
    elif "${as[@]}" sudo -k -n true >/dev/null 2>&1 || "${as[@]}" sudo -k -n -u "$NAME" true >/dev/null 2>&1; then # -k: a password typed a moment ago does not count
        echo "WARNING: \"$agent\" may use sudo without a password. The user name is then no lock: ask for the password in the rules of sudo."
        found=yes
    fi
    for group in docker lxd; do
        if [[ "$groups" == *" $group "* ]]; then
            echo "WARNING: \"$agent\" is in the group $group, and whoever is in it can become root. The user name is then no lock: take the user out of the group."
            found=yes
        fi
    done
    if [ "$found" = no ]; then echo "None of the three was found: sudo without a password, the group docker, the group lxd. A sudo rule for single commands is not seen here: look at sudo -l."; fi
    echo "This script changes no rule of sudo and no group."
}

# --- the order -------------------------------------------------------------------------------------------------

if [ "$DO_IT" = yes ]; then
    [ "$(id -u)" = 0 ] || stop "the steps need administrator rights: sudo bash $0 $*"
    echo "Each step is shown, then done."
else
    echo "These are the steps. Nothing is changed."
fi

if [ "$TAKE_BACK" = yes ]; then
    if made user; then
        home=$(getent passwd "$NAME" | cut -d: -f6 || true)
        step "remove the user name $NAME" without_user_name
        echo "   Its folder $home stays: your login may be in it. Only you delete it: sudo rm -r $home"
    fi
    if made chrome; then step "remove Google Chrome, its source and its key" without_chrome; fi
    if made xvfb; then step "remove Xvfb" without_xvfb; fi
    if made x11vnc; then step "remove x11vnc" without_x11vnc; fi
    if [ ! -s "$RECORD" ]; then echo; echo "Nothing is left here that this script made."; fi
    exit 0
fi

command -v apt-get >/dev/null && [ "$(dpkg --print-architecture)" = amd64 ] || stop "this script knows Debian and Ubuntu on amd64 only. Install Google Chrome from https://www.google.com/chrome/ and Xvfb yourself."
for tool in curl gpg; do command -v "$tool" >/dev/null || stop "$tool is missing; install it first"; done

warnings
if installed google-chrome-stable; then
    echo; echo "== Google Chrome is installed: nothing to do"
else
    step "Google's package source over HTTPS, with its key checked against the fingerprint" chrome_source
    step "Google Chrome from dl.google.com" chrome_package
fi
if installed xvfb; then echo; echo "== Xvfb is installed: nothing to do"; else step "Xvfb, a screen without a monitor, from the servers of your system" screen_xvfb; fi
if installed x11vnc; then echo; echo "== x11vnc is installed: nothing to do"; else step "x11vnc, which shows the login window to you on 127.0.0.1, from the servers of your system" picture_x11vnc; fi
if id "$NAME" >/dev/null 2>&1; then echo; echo "== The user name $NAME is there: nothing to do"; else step "the user name $NAME, whose folder only it can open" user_name; fi

echo
if [ "$DO_IT" = yes ]; then echo "Done. Next: fsh browser doctor"; else echo "Nothing was changed. To do it: sudo bash $0 --do-it"; fi
