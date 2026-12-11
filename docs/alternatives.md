# Other ways into iCloud Photos

Written down on 2026-12-11, when the first choice stopped working. Revisit
these if icloud-photos-sync's sign-in ever breaks too.

## icloudpd (first choice, replaced)

[icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader)
was the original downloader: mature, and it can limit the download by date
(`--skip-created-before`), which suits a small disk. On 2026-12-11 Apple began
answering its first sign-in step (`idmsa.apple.com/appleauth/auth/signin/init`)
with HTTP 503, for this account and others, from any network
([#1557](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1557)).
icloud-photos-sync's sign-in, which follows Apple's own web client more closely,
got through the same day from the same machine. If #1557 is fixed, icloudpd is
a drop-in alternative again.

## Reusing an iMessage engine's Apple session

A [rustpush](https://github.com/OpenBubbles/rustpush)-based engine (for example
[azoff/imessage-server](https://github.com/azoff/imessage-server)) is signed in
to Apple as a device, refreshes itself, and already talks to CloudKit, where
iCloud Photos lives. It would never need a web sign-in or a 2FA code again.

- **What it takes:** a photo-library client on rustpush's CloudKit support.
  rustpush implements Shared Albums (`sharedstreams`) but not the main library
  (CloudKit container `com.apple.photos.cloud`, zones `PrimarySync` and
  `SharedSync-*`), so the record queries and downloads would be new code.
- **Why not now:** every maintained photo tool speaks the *web* API
  (`ckdatabasews` with web-session cookies); none can use a device session, so
  this is custom code to write and maintain.
- **Shared Albums** are the cheap part: rustpush already lists, subscribes to,
  and syncs them both ways with a folder.

## Borrowing a browser session

A signed-in icloud.com tab carries the cookies the web API wants. With
Advanced Data Protection off, the `sharedlibrary.icloud.com` federated-query
endpoint lists the library and hands out plain download URLs for originals, so
a short script can pull photos with them.

- **Why not:** the session expires within hours (the PCS cookies sooner), so
  it's a one-off pull, not a sync. No maintained tool imports browser cookies:
  pyicloud and icloud-photos-sync both start from a password sign-in, and
  pyicloud's host discovery (`setup/ws/1/validate`) answered 421 for this
  account with only browser cookies.

## Other libraries looked at

| Library | Notes |
| --- | --- |
| [timlaing/pyicloud](https://github.com/timlaing/pyicloud) | Active Python fork; has a photo *upload* call (JPEG only, via Apple's web uploader). Same sign-in as icloudpd. Candidate for phone → iCloud. |
| [chenhg5/imole](https://github.com/chenhg5/imole) `internal/icloud` (Go) | CloudKit Photos in Go, but internal to an iPhone-backup tool and lookup-by-filename only. |
| icloudpd-swift, darwin-photos | macOS only. |
