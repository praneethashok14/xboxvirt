# Publishing xboxvirt

The PKGBUILD builds from the `v1.0.0` git tag on GitHub, so there is no checksum to
update. Publish to GitHub first, then to the AUR.

`xboxvirt` was free on the AUR on 2026-12-14.

## 1. GitHub

1. Create a **public** repo named `xboxvirt` under `praneethashok14` (leave it empty:
   no README, no license).
2. From the `xboxvirt` folder (git is already set up with your name and one commit):

   ```sh
   git log --format='%an <%ae>' -1     # should say Praneeth Ashok Kumar
   git remote add origin https://github.com/praneethashok14/xboxvirt.git
   git push -u origin main
   git push origin v1.0.0              # the AUR package needs this tag!
   ```

   On the Mac, `gh`/git are logged in as Rubini. Push with your own token, scoped
   to this repo only, the same way as nexus-widgets.
3. Optional: **Releases → Draft a new release**, pick `v1.0.0`, paste the 1.0.0
   section of `CHANGELOG.md`.
4. Check the **Actions** tab goes green. It runs the tests and builds the Arch package.

## 2. Test on Arch (CachyOS)

```sh
cd aur
makepkg -si                           # downloads the tag, runs the tests, builds and installs
namcap PKGBUILD *.pkg.tar.zst         # optional lint
makepkg --printsrcinfo > .SRCINFO     # regenerate if you changed PKGBUILD
```

Then:

```sh
xboxvirt check
xboxvirt
```

Scan the QR code, tap Play, and check in `evtest` or Steam → Settings → Controller.
Try rumble in a game (or Steam's controller test) and tilt steering in a racing game.

## 3. Publish to the AUR

You already have the AUR key at `~/.ssh/praneekutti/aur`.

```sh
cd "/Users/rubini/Documents/pranee kutti/aur_create"
git clone ssh://aur@aur.archlinux.org/xboxvirt.git
cp ../xboxvirt/aur/PKGBUILD ../xboxvirt/aur/.SRCINFO ../xboxvirt/aur/xboxvirt.install xboxvirt/
cd xboxvirt
git config user.name "Praneeth Ashok Kumar"
git config user.email praneethashok14@gmail.com
git add PKGBUILD .SRCINFO xboxvirt.install
git commit -m "Initial upload: xboxvirt 1.0.0"
git push
```

Note the third file: `xboxvirt.install` must be pushed too.

## Releasing an update

1. Bump the version in `pyproject.toml` and `xboxvirt/__init__.py`, add a `CHANGELOG.md` entry.
2. Commit, push, then `git tag -a vX.Y.Z -m "..." && git push origin vX.Y.Z`.
3. In `aur/PKGBUILD` set `pkgver=X.Y.Z` and `pkgrel=1`, update `.SRCINFO`
   (`makepkg --printsrcinfo > .SRCINFO`, or edit `pkgver` and the `#tag=` line by hand).
4. Copy the files into the AUR clone, commit, and push.

## Pushing a release that is already committed here

From the `xboxvirt` folder (replace X.Y.Z with the tag, e.g. 1.0.2):

```sh
git push origin main
git push origin vX.Y.Z
```

Then in the AUR clone:

```sh
cd "/Users/rubini/Documents/pranee kutti/aur_create/xboxvirt"
cp ../../xboxvirt/aur/PKGBUILD ../../xboxvirt/aur/.SRCINFO ../../xboxvirt/aur/xboxvirt.install .
git add PKGBUILD .SRCINFO xboxvirt.install
git commit -m "Update to X.Y.Z"
git push
```
