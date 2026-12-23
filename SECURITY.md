# Security

This release candidate is for testing, not a security-certified product. Open issues for ordinary bugs. If you have a vulnerability, do not post exploit files or personal data publicly; contact the repository maintainer privately when a contact channel is established.

Imports process untrusted ZIP, XML and JSON. Resource ceilings reject some problematic files, but are not a complete sandbox. Only open files from sources you trust. The extension requires filesystem access for import/export and local presets; no Internet access or network permission is requested. External AI executables and bundled printer profiles are excluded from the standalone candidate. The GitHub local-AI edition runs an explicitly selected local Python executable and uses local model files only; neither runtime nor weights are shipped. Never select an untrusted executable or checkpoint. Transformers safetensors is preferred; native .pt checkpoints may execute pickle data. No external runtime is started until the user invokes SAM 3.

Before sharing logs or sample .blend/3MF files, remove confidential metadata, private paths, network destinations, tokens, and customer artwork.
