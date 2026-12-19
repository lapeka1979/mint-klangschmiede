#!/bin/sh
# Baut dist/mint-klangschmiede_<version>_all.deb
set -eu
cd "$(dirname "$0")/.."

VERSION="${1:-$(python3 -c 'import klangschmiede; print(klangschmiede.__version__)')}"
PKG=mint-klangschmiede
ROOT="build/${PKG}_${VERSION}_all"

rm -rf build
mkdir -p "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/lib/$PKG" \
         "$ROOT/usr/share/applications" "$ROOT/usr/share/icons/hicolor/scalable/apps" \
         "$ROOT/usr/share/doc/$PKG" dist

cp -r klangschmiede "$ROOT/usr/lib/$PKG/"
find "$ROOT" -name __pycache__ -prune -exec rm -rf {} +
install -m 755 bin/$PKG "$ROOT/usr/bin/$PKG"
install -m 644 data/$PKG.desktop "$ROOT/usr/share/applications/"
install -m 644 data/$PKG.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/"
install -m 644 README.md "$ROOT/usr/share/doc/$PKG/"

cat > "$ROOT/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Section: sound
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, ffmpeg, python3-numpy, python3-scipy, python3-venv, libgtk-4-media-gstreamer, gstreamer1.0-plugins-base
Recommends: gstreamer1.0-plugins-good
Maintainer: lapeka1979 <noreply@github.com>
Homepage: https://github.com/lapeka1979/mint-klangschmiede
Description: Mastering für Suno-Songs
 Verbessert MP3/M4A-Dateien aus Suno: Lautheit nach EBU R128 (LUFS),
 True-Peak-Limiter, Korrekturen für scharfe Höhen und matschige Mitten,
 Bass in Mono und optionaler Klangabgleich mit einem Referenzsong.
EOF

cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
command -v update-desktop-database >/dev/null && update-desktop-database -q || true
EOF
chmod 755 "$ROOT/DEBIAN/postinst"

dpkg-deb --root-owner-group --build "$ROOT" "dist/${PKG}_${VERSION}_all.deb"
echo "dist/${PKG}_${VERSION}_all.deb"
