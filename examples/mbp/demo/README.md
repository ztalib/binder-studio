# Saved campaign bundle

`mbp-demo.tar.gz` is an explicit, sanitized export of one real MBP/off7 campaign. `manifest.json` lists content hashes and provenance limitations. Use the validated importer rather than extracting into an active workspace:

```sh
python -m binder_studio.demo --workspace .studio-demo
```

[Walkthrough and expected results](../../../docs/mbp-demo.md). The importer creates a read-only guard before adding campaign state. No credentials, raw provider responses or external research checkout are needed.
