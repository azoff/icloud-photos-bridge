# icloud-photos-bridge

Your iCloud Photos library on an Android phone, through a self-hosted
[Immich](https://immich.app). No Apple device needed day to day.

| | |
| --- | --- |
| **iCloud → phone** | [icloud-photos-sync](https://github.com/steilerDev/icloud-photos-sync) mirrors the library into a folder every 6 hours. Immich shows its `_All-Photos` folder, read-only, as an external library: thumbnails and previews load on demand in the Immich app, full resolution when you open one. |
| **phone → iCloud** | The Immich app backs up the phone's camera folder; `icloud-uploader` sends each new photo and video to iCloud Photos at full resolution, with [pyicloud](https://github.com/timlaing/pyicloud). When icloud-photos-sync brings iCloud's copy back, the uploader archives the phone copy in Immich, so each photo shows once. |
| **Shared albums** | *(next)* Each iCloud shared album you're in shows up as an Immich album. |

[`docker-compose.example.yml`](docker-compose.example.yml) runs it all. Immich's
services follow Immich's own compose file for the pinned version. The services
only use published images (Immich's, icloud-photos-sync's, and this repo's once the
upload service lands), so a deployment needs no checkout: copy the services into
your own compose file and keep the secrets in its `.env`.

## Run it

1. Copy `docker-compose.example.yml` and `.env.example` (as `.env`), and fill
   it in. `PHOTOS_DIR` needs room for the whole library plus about 15% for
   Immich's thumbnails and video previews: icloud-photos-sync has no date filter.
2. Create the folders, owned by `PUID`:
   `mkdir -p $PHOTOS_DIR/{library,immich,postgres,state/icloud-photos-sync}`,
   then put the Apple ID and password in `state/icloud-photos-sync/user` and
   `.../password` (mode 600; one line each, no trailing newline needed).
3. `docker compose up -d`
4. **Sign in to iCloud once.** The first sync asks for the 2FA code in
   icloud-photos-sync's web UI, published on this machine only
   (`127.0.0.1:8090`, no password of its own). From another computer:
   `ssh -L 8090:127.0.0.1:8090 <host>`, open http://localhost:8090, and enter
   the code your Apple devices show. The trust token it gets lasts ~30 days and
   is stored in `library/.icloud-photos-sync`; the same page asks again when it
   runs out. *Sync now* on that page skips the wait for the schedule.
5. **Set up Immich** at `http://<host>:2283` (or your TLS proxy): create the
   admin account, then *Administration → External Libraries → Create*, with
   import path `/mnt/icloud/_All-Photos` (album folders are links into it;
   importing them too would duplicate every photo).
6. In the Immich app: your server URL and that account, and turn on backup
   for the camera folder.
7. **Uploads to iCloud.** Create an Immich API key for that account and put
   it in `.env` as `IMMICH_API_KEY`, then sign the uploader in once:
   `mkdir -p $PHOTOS_DIR/state/icloud-uploader`, then
   `docker compose run --rm icloud-uploader login` and enter the 2FA code.
   `docker compose run --rm icloud-uploader status` shows counts.

## Notes

- Not enough disk yet? Give `library/` a fixed-size filesystem (a loop-mounted
  image works) and let the first sync stop when it fills; move it to a bigger
  disk later and the next sync carries on.
- Nothing in iCloud is ever deleted or changed by the sync (`--remote-delete`
  stays off). The uploader only adds; in Immich it only archives (never
  deletes) phone copies that iCloud's copy duplicates. `DEDUPE=false` turns
  that off.
- The uploader keeps its own trusted session by default. Set
  `SHARED_TRUST_TOKEN_FILE` (see the compose example) to sign in with
  icloud-photos-sync's trust token instead, so one 2FA renewal covers both.
- Other ways in, and why they aren't used: [docs/alternatives.md](docs/alternatives.md).
