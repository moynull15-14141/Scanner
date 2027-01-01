# SCANER Native Host

The browser extension never talks to SCANER directly. It sends a message to
this host, which holds the scoped token, calls the local API over loopback
only, and returns the answer. Webpage scripts cannot reach either.

## Install

Load the extension unpacked (Developer mode on), copy its 32-character id,
then from PowerShell:

    .\install-host.ps1 -ExtensionId <the 32-character id> -Browser Both

Add `-WhatIf` first to see every change it would make, or `-DataDir <path>` to
pin the host to one workspace when the machine has several.

The script writes the manifest and a `scaner-host.bat` launcher under
`%LOCALAPPDATA%\SCANER\native-host`, registers the manifest at HKCU only --

- Chrome: `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.scaner.host`
- Edge:   `HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.scaner.host`

-- and then reads all of it back, including running the host's own self-test
through the generated launcher. It prints `Host registered and verified.` only
when real routes were exercised; if SCANER has not issued a browser token it
says so and calls the verification pending, because a bridge that has never
reached the backend must not be reported as working.

Nothing needs administrator rights and nothing outside your user profile is
touched. Remove it with `.\uninstall-host.ps1 -Browser Both`, which deletes
only the `com.scaner.host` key -- other applications register hosts beside
ours -- and add `-RemoveFiles` to delete the generated files too.

## The two files beside this README

`com.scaner.host.json` and `scaner-host.bat` here are templates, and still
carry `REPLACE_WITH_...` placeholders. Do not edit and register them: the
installer generates real ones elsewhere, so that an install never writes this
machine's absolute paths, its extension id or a workspace path into the
repository.

## The token

It is not stored here and not in the browser. In SCANER, choose **Connect
browser extension**: SCANER mints a short-lived token scoped to autofill
discovery, preview and confirm, and writes it to `session.json` in the
workspace, owner-readable only. The host reads it from there. **Disconnect
browser extension** revokes it and deletes the file, in that order.
