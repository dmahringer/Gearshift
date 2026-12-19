# Maintainer: dmahringer
# Build & install from this folder:  makepkg -si   (update: git pull && makepkg -sif)
pkgname=gearshift
pkgver=0.7.0
pkgrel=1
pkgdesc="Logitech G device control for Linux: DPI, lighting, buttons, macros, per-app profiles"
arch=('any')
url='https://github.com/dmahringer/gearshift'
license=('GPL-3.0-or-later')
depends=('python' 'pyside6' 'python-jeepney')
makedepends=('python-build' 'python-installer' 'python-setuptools' 'python-wheel')
install=gearshift.install

build() {
  cd "$startdir"
  # an old wheel left in dist/ by an earlier build would be installed too and clash
  rm -rf "$srcdir/dist" "$startdir/build"
  /usr/bin/python -m build --wheel --no-isolation --outdir "$srcdir/dist"
}

package() {
  /usr/bin/python -m installer --destdir="$pkgdir" "$srcdir"/dist/gearshift-$pkgver-*.whl
  install -Dm644 "$startdir/data/70-gearshift.rules"      "$pkgdir/usr/lib/udev/rules.d/70-gearshift.rules"
  install -Dm644 "$startdir/data/gearshift-modules.conf"  "$pkgdir/usr/lib/modules-load.d/gearshift.conf"
  install -Dm644 "$startdir/data/gearshiftd.service"      "$pkgdir/usr/lib/systemd/user/gearshiftd.service"
  install -Dm644 "$startdir/data/gearshift.desktop"       "$pkgdir/usr/share/applications/gearshift.desktop"
  install -Dm644 "$startdir/gearshift/gui/gearshift.svg"  "$pkgdir/usr/share/icons/hicolor/scalable/apps/gearshift.svg"
  install -Dm644 "$startdir/gearshift/gui/gearshift.svg"  "$pkgdir/usr/share/pixmaps/gearshift.svg"
}
