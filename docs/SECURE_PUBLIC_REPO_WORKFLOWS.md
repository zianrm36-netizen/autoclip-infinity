# Secure workflow data handling for the public repository

AUTOCLIP INFINITY remains a public source-code repository. Public visibility does not authorize publishing user media, Drive inventories, transcripts, campaign briefs, AI conversations, blueprints, or rendered clips.

## Device-local encryption

The Termux installer installs GnuPG. On first use, the project creates a device-local RSA-3072 encryption key under:

`~/.config/autoclip-infinity/gpg`

The key directory is restricted to the Termux app user. The private key never leaves the device. Only an ASCII-armored public key is sent to Actions. The updated Termux installer also stores its base64-encoded form in the repository Actions variable `AUTOCLIP_CLIENT_PUBLIC_KEY_B64`; this is public-key material, not a secret. The owner-only staging relay refuses to dispatch if the variable is missing or invalid.

The following workflow outputs are encrypted to that device public key before artifact upload:

- Read-only Google Drive INPUT inventory only.
- AI Producer Chat response and validated blueprint.
- Full pipeline result archive, including rendered MP4s and reports.

Public Actions artifacts therefore contain ciphertext only. The corresponding private key is required to decrypt them locally. Artifacts have a one-day retention period.

## Logs, caches, and runner storage

- Source names, media metadata, campaign brief text, transcripts, provider responses, and detailed engine diagnostics are suppressed from public workflow logs.
- Detailed pipeline diagnostics remain on the ephemeral runner and are included only inside the encrypted result archive.
- Raw Drive inventory, AI Producer response JSON, and pipeline result archives are removed after encryption and are never uploaded as public artifacts.
- User-specific pipeline stage caches are disabled. The only retained cache is the public Whisper model cache, which contains model files rather than user content.
- Drive preflight never enumerates OUTPUT. Full-pipeline dispatch uses `confirm_processing=true` with `confirm_drive_upload=false`; Drive OUTPUT writes remain disabled unless the separate `confirm_drive_upload=true` approval is supplied and QC/upload-eligibility gates pass.

## Important boundaries

This protects workflow data at rest in GitHub artifacts and prevents routine log disclosure. Repository source code and workflow definitions remain public. GitHub Actions still receives workflow-dispatch inputs and processes user data on an ephemeral runner; do not place passwords, access tokens, or unrelated secrets in campaign briefs or chat messages. A device key loss means encrypted artifacts cannot be recovered, so preserve the Termux app data or make a secure offline backup of the GPG keyring.
