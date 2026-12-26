# paperless-wsd-bridge

Local WSD push-scan receiver for [Paperless-ngx](https://docs.paperless-ngx.com/).

This service registers scan profiles with a WSD-capable scanner, receives
panel-initiated scan events, retrieves scanned images, builds PDFs, and uploads
them to Paperless through the REST API.

## Project Status

This is an early, hardware-dependent project. It is tested with an Epson
ET-4850 and may need profile or SOAP-template adjustments for other scanners.
Open an issue with scanner model, profile, logs, and the failing WSD operation
if another device behaves differently.

## Features

- WSD panel scanning into Paperless-ngx.
- ConfigMap or directory-driven scan profiles.
- ADF multi-page scans with `ImagesToTransfer=0`.
- Auto source mode with ADF first and platen fallback.
- Manual duplex workflow:
  - `Paperless Duplex Fronts` stages the first pass.
  - `Paperless Duplex Backs` scans the second pass, reverses backs, interleaves
    pages, and uploads one PDF.
- Optional upload to Nextcloud via WebDAV instead of Paperless, per profile.
- Registers profiles again shortly after the scanner is switched on.
- Periodic retry of failed uploads kept in the ready spool.
- Durable spool directories for ready, failed, in-progress, uploaded, debug, and
  duplex staging files.

## Requirements

- A WSD-capable scanner reachable from the bridge.
- A callback URL that the scanner can reach on TCP port `6666`.
- A Paperless-ngx API URL and API token.
- Python 3.12 for local runs, or Docker/Kubernetes for containerized runs.

## Configuration

The container reads scan profiles from `WSD_PROFILES_DIR`, which defaults to
`/app/profiles`. Each profile is a YAML file. A minimal profile looks like this:

```yaml
id: paperless
name: Paperless
color: RGB24
image_format: jpeg
format: tiff-single-uncompressed
quality: 85
target_folder: /spool
spool:
  root: /spool
  in_progress_dir: in-progress
  ready_dir: ready
  uploaded_dir: uploaded
  failed_dir: failed
  debug_dir: debug
  keep_intermediates: false
  debug_retrieve_payloads: false
post_scan:
  enabled: true
  type: paperless_api
  url_env: PAPERLESS_API_URL
  token_env: PAPERLESS_API_TOKEN
  timeout_seconds: 120
  success_action: delete
  failure_action: move
  fields:
    tags: []
send_email: false
use_pdf: true
use_default_ticket: false
validate_scan_ticket: false
create_scan_job_mode: minimal
paper_size: A4
resolution: 300
input_src: Auto
```

Required runtime settings:

| Variable | Purpose |
| --- | --- |
| `WSD_SCANNER_TARGET` | Scanner WSD endpoint, for example `http://scanner.example.local:80/WSD/DEVICE`. |
| `WSD_CALLBACK_URL` | Full callback URL advertised to the scanner, for example `http://bridge.example.local:6666/wsd`. |
| `PAPERLESS_API_URL` | Paperless base URL, without `/api/documents/post_document/`. |
| `PAPERLESS_API_TOKEN` | Paperless API token used for upload. |
| `WSD_PROFILES_DIR` | Directory containing profile YAML files. Defaults to `/app/profiles`. |

Optional settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `WSD_SCANNER_EP_REF` | unset | Known scanner endpoint reference. Leave unset unless discovery needs help. |
| `WSD_LISTEN_HOST` | `0.0.0.0` | Callback server bind address. |
| `WSD_LISTEN_PORT` | `6666` | Callback server bind port. |
| `WSD_SUBSCRIPTION_TTL_SECONDS` | `900` | WSD event subscription TTL. |
| `WSD_RENEW_INTERVAL_SECONDS` | `600` | Subscription renewal interval. |
| `WSD_RETRY_MIN_SECONDS` | `10` | Initial reconnect delay. |
| `WSD_RETRY_MAX_SECONDS` | `300` | Maximum reconnect delay. |
| `WSD_PRESENCE_INTERVAL_SECONDS` | `30` | Interval for checking whether the scanner is switched on. Profiles are registered again when it is back. `0` disables it. |
| `WSD_POST_SCAN_RETRY_SECONDS` | `300` | Interval for retrying uploads left in the ready spool. `0` disables it. |

### Automatic duplex

Set `input_src: ADFDuplex` to scan both sides in one pass. Some scanners, for
example the Epson ET-3950, deliver every back side upside down. Correct this in
the profile:

```yaml
input_src: ADFDuplex
rotate_backs: 180
```

`rotate_backs` rotates every second page before it is saved, without additional
quality loss. Allowed values are `0` (default, no rotation) and `180`; the bridge
refuses to start with any other value. The option has no effect with other input
sources or with manual duplex.

### Nextcloud upload

Use the `nextcloud_webdav` post-scan type to upload to a Nextcloud folder:

```yaml
post_scan:
  enabled: true
  type: nextcloud_webdav
  url_env: NEXTCLOUD_WEBDAV_URL
  user_env: NEXTCLOUD_USER
  password_env: NEXTCLOUD_APP_PASSWORD
  timeout_seconds: 120
  success_action: delete
  failure_action: keep
```

`NEXTCLOUD_WEBDAV_URL` is the target folder, for example
`https://cloud.example.com/remote.php/dav/files/scanner/Scans`. The folder must
exist. Use an app password of a dedicated user. Existing files are never
overwritten. With `failure_action: keep`, failed uploads are retried
periodically; with `move` they go to the failed spool and are not retried.
After HTTP 401, uploads pause until the service is restarted, so that wrong
credentials do not trigger Nextcloud's brute-force protection.

### Startup status

At startup the bridge logs once which build is running and how it is
configured: version, Python and platform, the scanner address with its current
state, the profiles with their upload target, the Nextcloud server, user and
folder, and the number of documents waiting for upload. Image and commit appear
only when the image build sets `APP_BASE_IMAGE` and `APP_REVISION`; the version
comes from `APP_VERSION`. Passwords and tokens are never logged.

## Docker

Build the image:

```sh
docker build -t paperless-wsd-bridge .
```

Run it with profiles and spool storage mounted from the host:

```sh
docker run --rm \
  -p 6666:6666 \
  -e WSD_SCANNER_TARGET=http://scanner.example.local:80/WSD/DEVICE \
  -e WSD_CALLBACK_URL=http://bridge.example.local:6666/wsd \
  -e PAPERLESS_API_URL=http://paperless.example.local:8000 \
  -e PAPERLESS_API_TOKEN=replace-me \
  -v "$PWD/profiles:/app/profiles:ro" \
  -v "$PWD/spool:/spool" \
  paperless-wsd-bridge
```

## Security Notes

- Treat the Paperless API token and the Nextcloud app password as secrets. Pass
  them as environment variables, never in profile files.
- The WSD callback server is intended for a trusted local network. Do not expose
  it to the public internet.
- If `debug_retrieve_payloads` is enabled, retrieved image payloads are written
  to the spool debug directory and may contain document contents.

## Troubleshooting

- The scanner must be able to connect back to `WSD_CALLBACK_URL`; this is often
  the first problem to check.
- If scans register but do not start, try setting `WSD_SCANNER_EP_REF`
  from the scanner's WSD metadata.
- If an ADF scan produces no pages in `Auto` mode, the bridge retries once with
  `Platen`.
- Failed uploads are moved to the failed spool when `failure_action: move` is
  configured. Ready artifacts are retried on service start and every
  `WSD_POST_SCAN_RETRY_SECONDS` when profile metadata is available.

## Development

Install dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

Run the checks:

```sh
python3 -m compileall src
pip install pytest
python -m pytest -q tests
```

## Image

Every push to `main` runs the tests and publishes a `linux/arm64` image via the
`Docker-Image veröffentlichen` workflow:

- `ghcr.io/california444/paperless-wsd-bridge:nextcloud` for the latest state,
- `ghcr.io/california444/paperless-wsd-bridge:nextcloud-<commit>` for a fixed
  state.

Changes reach `main` only through pull requests. Dependabot proposes updates for
Python packages, the base image, and GitHub Actions every Monday.

## License

GPL-3.0. See [LICENSE](LICENSE).
