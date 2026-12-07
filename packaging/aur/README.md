# AUR package

`PKGBUILD` and `.SRCINFO` for the [AUR](https://aur.archlinux.org/) package `memwhy`.
The package builds from the PyPI release, so publish to PyPI first.

To submit or update it (needs an AUR account with your SSH key added):

```bash
git clone ssh://aur@aur.archlinux.org/memwhy.git aur-memwhy
cp PKGBUILD aur-memwhy/ && cd aur-memwhy
updpkgsums                          # fills in the checksum of the PyPI tarball
makepkg --printsrcinfo > .SRCINFO
makepkg -si                         # build, test and install locally
git add PKGBUILD .SRCINFO && git commit -m "memwhy 0.1.0" && git push
```

For a new version: change `pkgver`, reset `pkgrel=1`, and repeat from `updpkgsums`.
