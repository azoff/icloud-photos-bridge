# icloud-photos-bridge

Your iCloud Photos library on an Android phone, through a self-hosted
[Immich](https://immich.app). No Apple device needed day to day.

| | |
| --- | --- |
| **iCloud → phone** | `icloud-uploader` mirrors the library into a folder every hour (`DOWNLOAD_MINUTES`), on the same Apple session it uploads with, so Apple sees one sign-in instead of one per sync. Immich shows its `_All-Photos` folder (and `_Shared-Photos` for a shared library), read-only, as an external library: thumbnails and previews load on demand in the Immich app, full resolution when you open one. |
| **phone → iCloud** | The Immich app backs up the phone's camera folder; `icloud-uploader` sends each new photo and video to iCloud Photos at full resolution, with [pyicloud](https://github.com/timlaing/pyicloud). When the download brings iCloud's copy back, the uploader archives that copy in Immich, so each photo shows once (the app keeps showing the phone's own). |
| **Shared albums** | *(next)* Each iCloud shared album you're in shows up as an Immich album. |

[`docker-compose.example.yml`](docker-compose.example.yml) runs it all. Immich's
services follow Immich's own compose file for the pinned version. The services
only use published images (Immich's and this repo's), so a deployment needs no checkout: copy the services into
your own compose file and keep the secrets in its `.env`.

## Run it

1. Copy `docker-compose.example.yml` and `.env.example` (as `.env`), and fill
   it in. `PHOTOS_DIR` needs room for the whole library plus about 15% for
   Immich's thumbnails and video previews: the download has no date filter.
2. Create the folders, owned by `PUID`:
   `mkdir -p $PHOTOS_DIR/{library,immich,postgres,state}`; the Apple ID and
   password go in `.env` (`APPLE_ID_USER`, `APPLE_ID_PWD`).
3. `docker compose up -d`
4. **Sign in to iCloud once:** `mkdir -p $PHOTOS_DIR/state/icloud-uploader`,
   then `docker compose run --rm icloud-uploader login` and enter the code your
   Apple devices show. Run it again when the logs say Apple wants a new code.
5. **Set up Immich** at `http://<host>:2283` (or your TLS proxy): create the
   admin account, then *Administration → External Libraries → Create*, with
   import path `/mnt/icloud/_All-Photos` (and a second one for
   `/mnt/icloud/_Shared-Photos` if you use a shared library).
6. In the Immich app: your server URL and that account, and turn on backup
   for the camera folder.
7. **Uploads to iCloud.** Create an Immich API key for that account and put
   it in `.env` as `IMMICH_API_KEY`. New downloads trigger a library rescan.
   `docker compose run --rm icloud-uploader status` shows counts.

## Notes

- Not enough disk yet? Give `library/` a fixed-size filesystem (a loop-mounted
  image works) and let the first sync stop when it fills; move it to a bigger
  disk later and the next sync carries on.
- Coming from icloud-photos-sync? Point `DOWNLOAD_DIR` at its library: the
  file names match, so nothing is downloaded twice. Its album folders aren't
  kept up to date (Immich doesn't read them). `DOWNLOAD_DRY_RUN=true` shows
  what would change first.
- Nothing in iCloud is ever deleted or changed by the download. Photos gone
  from iCloud are removed locally, unless that's more than a handful at once,
  which looks like a bad listing: those are kept and logged as an error. The uploader only adds; in Immich it only archives (never
  deletes) iCloud's copies of phone backups. `DEDUPE=false` turns
  that off.
- Other ways in, and why they aren't used: [docs/alternatives.md](docs/alternatives.md).
