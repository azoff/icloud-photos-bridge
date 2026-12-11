# icloud-photos-bridge

Your iCloud Photos library on an Android phone, through a self-hosted
[Immich](https://immich.app). No Apple device needed day to day.

| | |
| --- | --- |
| **iCloud → phone** | [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader) downloads the library (the edited version of each photo where there is one) into a folder, and checks for new photos every 30 minutes. Immich shows that folder, read-only, as an external library: thumbnails and previews load on demand in the Immich app, full resolution when you open one. |
| **phone → iCloud** | *(next)* Photos you put in one folder on the phone are backed up to Immich by its app, then uploaded to iCloud Photos. |
| **Shared albums** | *(next)* Each iCloud shared album you're in shows up as an Immich album. |

[`docker-compose.example.yml`](docker-compose.example.yml) runs it all. Immich's
services follow Immich's own compose file for the pinned version. The services
only use published images (Immich's, icloudpd's, and this repo's once the
upload service lands), so a deployment needs no checkout: copy the services into
your own compose file and keep the secrets in its `.env`.

## Run it

1. Copy `docker-compose.example.yml` and `.env.example` (as `.env`), and fill it in. `PHOTOS_DIR` needs room for the
   library plus about 15% for Immich's thumbnails and video previews.
2. Create the folders, owned by `PUID`:
   `mkdir -p $PHOTOS_DIR/{icloud,immich,postgres,state/icloudpd}`
3. `docker compose up -d`
4. **Sign in to iCloud.** icloudpd's web UI is published on this machine only
   (`127.0.0.1:8080`, no password of its own). From another computer:
   `ssh -L 8080:127.0.0.1:8080 <host>`, then open http://localhost:8080 and
   enter the Apple ID password, then the 2FA code. The session lasts about
   two months; icloudpd asks again in the same web UI when it runs out.
5. **Set up Immich** at `http://<host>:2283` (or your TLS proxy): create the
   admin account, then *Administration → External Libraries → Create*, with
   import path `/mnt/icloud`.
6. In the Immich app: your server URL and that account.

## Notes

- `ICLOUD_SINCE` limits the download to photos taken on or after a date, to
  fit a small disk. Move it back once there's room: the next check downloads
  the older ones.
- Advanced Data Protection isn't supported here yet (icloudpd needs
  `--adp-web-access` for it).
- Nothing in iCloud is ever deleted or changed by the download.
