# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning follows
[Semantic Versioning](https://semver.org/).

Six fixed categories: `Added` / `Changed` / `Fixed` / `Removed` / `Security` / `Docs`.
Day-to-day work goes under `[Unreleased]`; on release it becomes `[x.y.z] - date` and a fresh `[Unreleased]` opens.

[中文](CHANGELOG.md) | [English](CHANGELOG.en.md)

## [Unreleased]

### Docs

- Pre-release review: bilingual README and CHANGELOG checked, commands and links verified

<!-- append changes for the next release here -->

## [0.1.0] - 2026-12-03

First public release.

### Added

- Web channel: directory listing, downloads with HTTP Range, streaming ZIP of a whole directory
- Web channel: drag-and-drop streaming upload with per-file and overall progress; name collisions become `(n)`
- Web channel: `_inbox` drop box, delete and purge restricted to the local machine
- SMB channel: local account plus share-level authorisation, both NTFS and share permissions
- Control panel (tkinter): start/stop the web service, toggle the share, edit config, change credentials
- Control panel: one UAC prompt on credential change, then syncs Windows credentials, the `Z:` mapping and `连共享.bat`
- `setup.ps1`: account, share, inbound firewall rule and Private network profile in one run
- `fix_firewall.bat`: add the inbound 8080 rule alone

### Changed

- The web service and the control panel are now fully decoupled; the web UI has no settings entry at all

### Security

- The shared area is read-only online; writes can only enter `_inbox`
- All paths are validated through `resolve()` to prevent traversal
- Delete and purge endpoints verify the request originates from the local machine
