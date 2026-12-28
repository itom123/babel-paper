from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device.catalog import Catalog, Package
from device.recipes import Recipe, audit

SUM = "a" * 128
OTHER_SUM = "b" * 128
LOADER = f"""maintainer="Made Up"
pkgname=loader
pkgver=1.2.0
 pkgrel=3
upstream_author="made-up"
license="MIT"
depends="base>=1.0 remarkable-os>=3.29 !old<2.0"
_commit="c0ffee"
source="
https://example.org/$upstream_author/$_commit/loader.tar.gz
LICENSE::https://example.org/${{upstream_author}}/v$pkgver/COPYING
"
subpackages="
	loader-extra:extra
"

package() {{
	install -d "$pkgdir"/home/root/xovi
	install -d "$pkgdir"/home/root/xovi/scripts
	install -Dm755 "$srcdir"/xovi/start \\
		"$pkgdir"/home/root/xovi/start
	ln -s /home/root/xovi/scripts "$pkgdir"/home/root/xovi/link
}}

extra() {{
	pkgdesc="More"
	depends="$pkgname other"

	postdeinstall() {{
		rm -fr /home/root/xovi/not-installed
	}}

	package() {{
		install -Dm644 "$srcdir"/xovi/extra.so \\
			"$subpkgdir"/home/root/xovi/extra.so
	}}
}}
sha512sums='{SUM}
loader.tar.gz
{OTHER_SUM}  LICENSE'
"""
TREE = f"""pkgname=tree
pkgver=1
pkgrel=0
license="MIT"
status="unmaintained"
provides="launcher"
source="https://example.org/tree.zip"
package() {{
	install -d "$pkgdir"/home/root/xovi/apps
	cp -r "$srcdir"/tree "$pkgdir"/home/root/xovi/apps
	sed -i 's/yes/no/' "$pkgdir"/home/root/xovi/apps/tree/lib/one.lua
	install -Dm644 "$startdir"/tree.oxide "$pkgdir"/home/root/.local/share/tree.oxide
}}
sha512sums="
{SUM}  tree.zip
"
"""


def loader(**changes: object) -> dict:
    return {
        "version": "1.2.0-r3",
        "recipe": "loader",
        "license": "MIT",
        "status": "maintained",
        "depends": ["base>=1.0", "remarkable-os>=3.29", "!old<2.0"],
        "sources": [
            {"name": "loader.tar.gz", "url": "https://example.org/made-up/c0ffee/loader.tar.gz", "sha512": SUM}
        ],
        "install": [
            {"directory": "/home/root/xovi/scripts"},
            {"file": "/home/root/xovi/start", "source": "loader.tar.gz", "member": "xovi/start", "mode": "0755"},
            {"link": "/home/root/xovi/link", "target": "/home/root/xovi/scripts"},
        ],
        **changes,
    }


def extra(**changes: object) -> dict:
    item = {"file": "/home/root/xovi/extra.so", "source": "loader.tar.gz", "member": "xovi/extra.so", "mode": "0644"}
    return {**loader(), "part": "extra", "depends": ["loader", "other"], "install": [item], **changes}


def tree(**changes: object) -> dict:
    return {
        "version": "1-r0",
        "recipe": "tree",
        "license": "MIT",
        "status": "unmaintained",
        "depends": [],
        "provides": ["launcher"],
        "sources": [{"name": "tree.zip", "url": "https://example.org/tree.zip", "sha512": SUM}],
        "install": [{"tree": "/home/root/xovi/apps/tree", "source": "tree.zip", "member": "tree"}],
        "omitted": ["/home/root/.local/share/tree.oxide"],
        **changes,
    }


class Recipes(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.checkout = Path(folder.name)
        for name, text in {"loader": LOADER, "tree": TREE}.items():
            path = self.checkout / "packages" / name / "VELBUILD"
            path.parent.mkdir(parents=True)
            path.write_text(text, encoding="utf-8")

    def audit(self, refused: tuple[str, ...] = (), **changes: dict) -> list[str]:
        data = {"loader": loader(), "loader-extra": extra(), "tree": tree(), **changes}
        packages = {name: Package.load(name, item) for name, item in data.items()}
        return audit(Catalog("made-up/recipes", "0" * 40, 0, packages), dict.fromkeys(refused, ""), self.checkout)

    def test_recipe_gives_its_fields(self) -> None:
        recipe = Recipe.parse(LOADER.replace("\n", "\r\n"))
        self.assertEqual(recipe.version, "1.2.0-r3")
        self.assertEqual(recipe.field("depends", "extra"), "loader other")
        self.assertEqual(recipe.sources()["LICENSE"], ("https://example.org/made-up/v1.2.0/COPYING", OTHER_SUM))

    def test_correct_catalogue_has_no_differences(self) -> None:
        self.assertEqual(self.audit(refused=("tree", "loader-extra")), [])

    def test_each_difference_shows(self) -> None:
        cases = {
            "loader: version is 1.2.0-r3, not 1.2.0-r4": {"loader": loader(version="1.2.0-r4")},
            "loader: license is MIT, not GPL-3.0": {"loader": loader(license="GPL-3.0")},
            "tree: status is unmaintained, not maintained": {"tree": tree(status="maintained")},
            "tree: provides is launcher, not empty": {"tree": tree(provides=[])},
            "loader-extra: depends is loader other, not loader": {"loader-extra": extra(depends=["loader"])},
            "loader: the source loader.tar.gz is different": {
                "loader": loader(sources=[{"name": "loader.tar.gz", "url": "https://example.org/x", "sha512": SUM}])
            },
            "tree: the recipe also installs /home/root/.local/share/tree.oxide": {"tree": tree(omitted=[])},
            "tree: the recipe gone is missing": {"tree": tree(recipe="gone")},
            "loader-extra: the recipe part gone is missing": {"loader-extra": extra(part="gone")},
        }
        for expected, changes in cases.items():
            with self.subTest(expected):
                self.assertIn(expected, self.audit(**changes))

    def test_different_files_show(self) -> None:
        item = {"file": "/home/root/xovi/start", "source": "loader.tar.gz", "member": "xovi/start", "mode": "0644"}
        found = self.audit(loader=loader(install=[item]))
        self.assertIn("loader: /home/root/xovi/start has mode 755, not 0644", found)
        self.assertIn("loader: the recipe also installs /home/root/xovi/link", found)
        found = self.audit(tree=tree(install=[{"tree": "/home/root/xovi/other/tree", "source": "tree.zip"}]))
        self.assertIn("tree: the recipe does not install /home/root/xovi/other/tree", found)

    def test_refused_names_must_exist(self) -> None:
        self.assertEqual(self.audit(refused=("misspelled",)), ["misspelled: no recipe has this name"])

    def test_empty_folder_shows(self) -> None:
        packages = {"loader": Package.load("loader", loader())}
        found = audit(Catalog("made-up/recipes", "0" * 40, 0, packages), {}, self.checkout / "packages")
        self.assertEqual(len(found), 1)
        self.assertIn("has no recipes", found[0])


if __name__ == "__main__":
    unittest.main()
