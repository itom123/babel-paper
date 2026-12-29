# Babel Paper

Reading and research tools for the full-size reMarkable Paper Pro. Keep the stock operating system, Connect and the official Windows app. Work on copies. No automatic tablet installation.

**This is a development build, not a firmware image.** It is in use on firmware 3.29.1.0, and a person starts it after each restart of the tablet. No tablet build is certified. Check the [coordinator](COORDINATOR.md) before staging anything. [Open a case](https://github.com/itom123/babel-paper/issues/new/choose) with an invented example. Issues are public.

## Verify locally

Use Python 3.13 or later. From the repository root:

```console
python -m unittest discover -s tests -v
python -I automation/public_tree.py
```

The default suite does not need an account, a connected tablet or a real library. Native language-pack checks are opt-in. On Windows, `python -m ink.recognise` lists available recognisers. See [local ink and the search boundary](docs/INK.md).

## Components

- [Tablet](docs/DEVICE.md): offline model and software checks, extension plans, hashes, staging and recovery. `python -m device features` lists the available profiles.
- [Search on the tablet](docs/TABLET-SEARCH.md): the books and handwriting of one account in the built-in search.
- [Ways to the library](docs/ROUTES.md): Windows app, USB and Wi-Fi, without duplicates.
- [Typography](docs/CJK.md): five CJK regions, true bold and regular fonts, language-tag styles and a generated proof. No book is included.
- [Library](docs/LIBRARY.md): private, read-only OPDS navigation and acquisition. Off by default. No note feeds.
- [Notes](docs/NOTES.md): local snapshot intake, search, corrections and selective Markdown export. [Ink](docs/INK.md) describes the authorisation boundary.
- [Verification](docs/VERIFICATION.md): evidence and unresolved checks. Unverified ink matches are separate from transcriptions.

## 简体中文使用说明

- [使用说明：简体中文](docs/使用说明-简体中文.md)：怎么打开、怎么搜索、怎么取书，以及 PDF、笔记本和 EPUB 的规则。

## Maintenance

The [source registry](sources.json) separates upstream tracking from deployment. An update to a mirror changes neither the main branch nor a tablet. [Automation](docs/AUTOMATION.md) explains how to reproduce each check, what requires a person and how to recover a stalled case.

Use [AGENTS.md](AGENTS.md) for contribution rules. Do not include proprietary software, personal material, libraries, exported notes, device records or compiled packages. Referenced upstream projects retain their own licences. This independent project is not affiliated with reMarkable.
