# Document validation and access controls

The local provider accepts only content-addressed hexadecimal keys, uses atomic temporary-file replacement, verifies reads against the key checksum, and requires explicit authorization for deletion. Upload validation checks PDF extension, declared MIME type, PDF signature, readability with pypdf, encryption, malformed pages, 10 MiB size, and 50-page maximum.

Baseline documents are readable through the local demo scope. Uploads require the existing development administrative token, loopback access, USER_UPLOADED classification, and ADMIN scope. Evaluation records are kept outside ordinary baseline listings. PDF responses use nosniff, a sandbox content security policy, private no-store caching, and no absolute filesystem paths. Basic PDF validation is not malware scanning.
